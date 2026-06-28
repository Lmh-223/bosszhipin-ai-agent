"""FastAPI server for Boss直聘 job search agent (USB real device + emulator)."""
import json
import asyncio
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, BackgroundTasks
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.templating import Jinja2Templates

from agent import boss_agent, log_callback
from deepseek import analyze_resume

BASE_DIR = Path(__file__).parent
CONFIG_FILE = BASE_DIR / "config.json"
STATE_FILE = BASE_DIR / "state.json"
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

log_queue: asyncio.Queue = asyncio.Queue()


def ui_log(msg: str):
    try:
        log_queue.put_nowait(msg)
    except Exception:
        pass


log_callback = ui_log


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await boss_agent.close()


app = FastAPI(lifespan=lifespan, title="Boss直聘求职助手")


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html")


@app.get("/api/config")
async def get_config():
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


@app.post("/api/config")
async def save_config(data: dict):
    CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True}


@app.get("/api/state")
async def get_state():
    state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {
        **state,
        "running": boss_agent.running,
        "paused": boss_agent._paused,
        "device_connected": boss_agent.is_alive(),
        "device_type": boss_agent.device_type if boss_agent.device else None,
    }


@app.get("/api/devices")
async def list_devices():
    """List all available devices (USB + emulator)."""
    return {
        "usb": boss_agent.list_usb_devices(),
        "emulators": boss_agent.list_emulators(),
    }


@app.get("/api/logs")
async def stream_logs():
    async def event_generator():
        while True:
            try:
                msg = await asyncio.wait_for(log_queue.get(), timeout=30)
                yield f"data: {msg}\n\n"
            except asyncio.TimeoutError:
                yield "data: \n\n"
    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.post("/api/start")
async def start_task(background_tasks: BackgroundTasks):
    if boss_agent.running:
        return {"ok": False, "error": "任务已在运行中"}
    background_tasks.add_task(boss_agent.run_automation)
    return {"ok": True}


@app.post("/api/pause")
async def pause_task():
    boss_agent.pause()
    return {"ok": True}


@app.post("/api/resume")
async def resume_task():
    boss_agent.resume()
    return {"ok": True}


@app.post("/api/stop")
async def stop_task():
    boss_agent.stop()
    return {"ok": True}


@app.post("/api/connect")
async def connect_device(data: dict | None = None):
    """Connect to device. Supports USB auto-detect or manual serial/address."""
    if data is None:
        data = {}

    if boss_agent.device and boss_agent.is_alive():
        info = boss_agent.device.info
        return {"ok": True, "msg": f"设备已连接: {info.get('productName', '未知')}"}

    if boss_agent.device:
        ui_log("设备连接已断开，正在重连...")

    # Determine connection mode
    device_type = data.get("device_type") or json.loads(CONFIG_FILE.read_text(encoding="utf-8")).get("device_type", "usb")
    device_serial = data.get("device_serial", "")
    device_addr = data.get("device_addr", "127.0.0.1:5555")

    success = await asyncio.to_thread(
        boss_agent.connect_device, device_type, device_serial, device_addr
    )

    if success:
        return {"ok": True, "msg": f"设备已连接 ({device_type})"}
    else:
        return {"ok": False, "error": "设备连接失败，请检查 USB 连接或模拟器状态"}


@app.post("/api/disconnect")
async def disconnect_device():
    await boss_agent.close()
    return {"ok": True}


@app.post("/api/analyze-resume")
async def analyze_resume_api(data: dict):
    resume_text = data.get("resume_text", "")
    api_key = data.get("api_key", "")
    if not resume_text.strip():
        return {"ok": False, "error": "简历内容为空"}
    if not api_key.strip():
        return {"ok": False, "error": "API Key 为空"}
    result = analyze_resume(resume_text, api_key)
    return {"ok": True, "result": result}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=False)
