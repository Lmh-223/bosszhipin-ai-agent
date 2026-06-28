"""Android agent: uiautomator2 + DeepSeek decision loop. Supports USB real device & emulator."""
import json
import random
import asyncio
import time
import subprocess
import re
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree

import uiautomator2 as u2

from deepseek import generate_greeting

BASE_DIR = Path(__file__).parent
STATE_FILE = BASE_DIR / "state.json"
CONFIG_FILE = BASE_DIR / "config.json"

log_callback = None

def log(msg: str):
    if log_callback:
        log_callback(msg)
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")


# ── DeepSeek Decision Prompt ───────────────────────────────

DECISION_PROMPT = """你是一个在 Boss直聘 App 上自动求职的 Agent。

## 当前屏幕 UI 节点（已清洗，只保留有文字内容的节点）

{ui_json}

## 用户配置

- 搜索关键词: {keywords}
- 目标城市: {cities}
- 最低薪资: {salary_min}K
- 学历要求: {educations}
- 经验要求: {experiences}
- 用户简历摘要: {resume_summary}

## 当前状态

- 已打招呼数: {daily_count}/{daily_limit}
- 本轮已浏览岗位数: {job_count}

## 你的任务

分析当前屏幕，判断处于哪个页面，做出下一步决策。

## 页面类型与策略

**职位列表页**: 逐条判断岗位是否匹配用户条件。匹配的点击进入详情，不匹配的跳过。翻了几屏没有匹配的就下滑。
**职位详情页**: 阅读 JD，判断是否匹配。匹配则点击"立即沟通"，不匹配则返回。
**聊天对话框**: 根据 JD 和用户简历生成个性化打招呼内容，填入输入框并发送。发送后返回列表。
**弹窗/提示**: 关闭它（点击关闭、取消、X、我知道了等）。

## 必须返回严格的 JSON（不要 Markdown，不要解释）

可选动作:
- {"action":"click","id":"n3","reason":"该岗位Python开发，匹配条件"}
- {"action":"swipe_down","reason":"当前页面无匹配岗位"}
- {"action":"swipe_up","reason":"回顶部"}
- {"action":"chat","message":"你好，我有3年Python经验，熟悉Django和Flask..."}
- {"action":"back","reason":"岗位不匹配，返回列表"}
- {"action":"dismiss","reason":"弹窗遮挡"}
- {"action":"done","reason":"已浏览完所有岗位或达到上限"}

只返回 JSON，一行。"""


# ── Agent Class ────────────────────────────────────────────

class BossAgent:
    def __init__(self):
        self.device: u2.Device | None = None
        self._running = False
        self._paused = False
        self._stop_flag = False
        self._job_count = 0
        self._device_type = "usb"  # "usb" | "emulator"

    @property
    def running(self):
        return self._running

    @property
    def device_type(self):
        return self._device_type

    def is_alive(self) -> bool:
        if not self.device:
            return False
        try:
            self.device.info
            return True
        except Exception:
            return False

    # ── Device Detection ─────────────────────────────────────

    @staticmethod
    def list_usb_devices() -> list[dict]:
        """List USB-connected Android devices via ADB. Returns [{serial, model, state}, ...]."""
        try:
            result = subprocess.run(
                ["adb", "devices", "-l"],
                capture_output=True, text=True, timeout=10
            )
            devices = []
            for line in result.stdout.strip().split("\n")[1:]:
                if not line.strip():
                    continue
                parts = line.split()
                if len(parts) >= 2 and parts[1] == "device":
                    serial = parts[0]
                    model = ""
                    for p in parts[2:]:
                        if p.startswith("model:"):
                            model = p.split(":", 1)[1]
                            break
                    devices.append({"serial": serial, "model": model, "state": "device"})
            return devices
        except FileNotFoundError:
            log("  ADB 未安装，无法检测 USB 设备")
            return []
        except Exception as e:
            log(f"  检测 USB 设备失败: {e}")
            return []

    @staticmethod
    def list_emulators() -> list[dict]:
        """List running emulators via ADB. Returns [{serial, model, state}, ...]."""
        try:
            result = subprocess.run(
                ["adb", "devices", "-l"],
                capture_output=True, text=True, timeout=10
            )
            devices = []
            for line in result.stdout.strip().split("\n")[1:]:
                if not line.strip():
                    continue
                parts = line.split()
                if len(parts) >= 2 and parts[1] == "device":
                    serial = parts[0]
                    # Emulators: emulator-5554 or IP-based
                    if serial.startswith("emulator-") or re.match(r"\d+\.\d+\.\d+\.\d+:\d+", serial):
                        model = "emulator"
                        for p in parts[2:]:
                            if p.startswith("model:"):
                                model = p.split(":", 1)[1]
                                break
                        devices.append({"serial": serial, "model": model, "state": "device"})
            return devices
        except Exception:
            return []

    def connect_device(self, device_type: str = "usb", device_serial: str = "", device_addr: str = "127.0.0.1:5555") -> bool:
        """Connect to an Android device (USB or emulator). Returns True on success."""
        self._device_type = device_type

        if device_type == "usb":
            # USB real device
            if device_serial:
                serial = device_serial
                log(f"连接 USB 设备: {serial}")
            else:
                # Auto-detect first USB device
                usb_devices = self.list_usb_devices()
                if not usb_devices:
                    log("未检测到 USB 设备，请确认：\n"
                        "  1. 手机已通过 USB 连接到电脑\n"
                        "  2. 手机已开启「开发者选项」和「USB 调试」\n"
                        "  3. 手机上已授权此电脑的调试请求\n"
                        "  4. 运行 adb devices 确认设备列表")
                    return False
                serial = usb_devices[0]["serial"]
                log(f"自动检测到 USB 设备: {serial} (共 {len(usb_devices)} 台)")

            try:
                self.device = u2.connect(serial)
            except Exception as e:
                log(f"USB 设备连接失败: {e}")
                return False

        elif device_type == "emulator":
            log(f"连接模拟器: {device_addr}")
            try:
                self.device = u2.connect(device_addr)
            except Exception as e:
                log(f"模拟器连接失败: {e}")
                return False
        else:
            log(f"未知设备类型: {device_type}")
            return False

        # Verify connection
        try:
            info = self.device.info
            product = info.get("productName", "未知")
            width = info.get("displayWidth", "?")
            height = info.get("displayHeight", "?")
            sdk = info.get("sdkInt", "?")
            log(f"设备已连接: {product} | 分辨率 {width}x{height} | Android SDK {sdk}")
        except Exception as e:
            log(f"设备连接验证失败: {e}")
            self.device = None
            return False

        # Bring Boss app to front
        self.device.app_start("com.hpbr.bosszhipin")
        time.sleep(2)
        log("设备就绪，Boss直聘已启动")
        return True

    # ── UI Tree ────────────────────────────────────────────

    def _dump_clean_ui(self) -> list[dict]:
        """Dump UI hierarchy, keep only nodes with text, return sorted list."""
        xml_str = self.device.dump_hierarchy()
        root = ElementTree.fromstring(xml_str)
        nodes = []
        for el in root.iter("node"):
            text = (el.get("text", "") or "").strip()
            desc = (el.get("content-desc", "") or "").strip()
            content = text or desc
            if not content:
                continue
            cls = el.get("class", "").split(".")[-1]
            bounds = el.get("bounds", "")
            clickable = el.get("clickable") == "true"
            nodes.append({
                "id": f"n{len(nodes)}",
                "type": cls,
                "content": content,
                "bounds": bounds,
                "clickable": clickable,
            })
        return nodes

    def _ui_to_json(self, nodes: list[dict]) -> str:
        return json.dumps(nodes, ensure_ascii=False, indent=2)

    # ── Actions ────────────────────────────────────────────

    def _bounds_center(self, bounds: str) -> tuple:
        """Parse '[x1,y1][x2,y2]' → (cx, cy) with random offset."""
        parts = bounds.replace("[", " ").replace("]", " ").replace(",", " ").split()
        if len(parts) >= 4:
            x1, y1, x2, y2 = int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3])
            cx = (x1 + x2) // 2 + random.randint(-5, 5)
            cy = (y1 + y2) // 2 + random.randint(-5, 5)
            return cx, cy
        return 0, 0

    def _click_node(self, node: dict):
        cx, cy = self._bounds_center(node["bounds"])
        log(f"  点击 ({cx},{cy}): {node['content'][:40]}")
        self.device.click(cx, cy)

    def _swipe_down(self):
        w, h = self.device.window_size()
        x = w // 2 + random.randint(-20, 20)
        self.device.swipe(x, h * 0.75, x, h * 0.3, duration=0.3 + random.uniform(0, 0.2))
        log("  下滑翻页")

    def _swipe_up(self):
        w, h = self.device.window_size()
        x = w // 2 + random.randint(-20, 20)
        self.device.swipe(x, h * 0.3, x, h * 0.75, duration=0.3 + random.uniform(0, 0.2))
        log("  上滑")

    def _press_back(self):
        self.device.press("back")
        log("  按返回键")

    def _send_chat_message(self, message: str):
        """Type message into the chat input field and send it."""
        # Find the EditText in chat dialog
        try:
            # Try to find the input field
            el = self.device(className="android.widget.EditText")
            if el.exists:
                el.click()
                time.sleep(0.3)
                # Clear and type
                el.set_text(message)
                time.sleep(0.5)
                # Find send button
                for btn_text in ["发送", "Send", "send"]:
                    send_btn = self.device(text=btn_text)
                    if send_btn.exists:
                        send_btn.click()
                        log(f"  已发送打招呼: {message[:50]}...")
                        return True
                # Fallback: click the rightmost button near input
                log("  未找到发送按钮")
                return False
        except Exception as e:
            log(f"  聊天输入失败: {e}")
            return False

    # ── DeepSeek Decision ──────────────────────────────────

    def _ask_ai(self, nodes: list[dict], config: dict, state: dict) -> dict | None:
        """Send UI state to DeepSeek, get action JSON back."""
        api_key = config.get("deepseek_api_key", "")
        if not api_key:
            return None

        # Build resume summary
        resume_text = config.get("resume_text", "")
        resume_summary = resume_text[:200] if resume_text else "未提供"

        prompt = DECISION_PROMPT.format(
            ui_json=self._ui_to_json(nodes),
            keywords=", ".join(config.get("search", {}).get("keywords", [])),
            cities=", ".join(config.get("search", {}).get("cities", [])),
            salary_min=config.get("search", {}).get("salary_min", "不限"),
            educations=", ".join(config.get("search", {}).get("educations", ["不限"])),
            experiences=", ".join(config.get("search", {}).get("experiences", ["不限"])),
            resume_summary=resume_summary,
            daily_count=state.get("daily_count", 0),
            daily_limit=config.get("greeting", {}).get("daily_limit", 50),
            job_count=self._job_count,
        )

        try:
            import requests
            resp = requests.post(
                "https://api.deepseek.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": "deepseek-chat",
                    "messages": [
                        {"role": "system", "content": "你是一个自动求职 Agent。只返回 JSON。"},
                        {"role": "user", "content": prompt},
                    ],
                    "max_tokens": 400,
                    "temperature": 0.3,
                },
                timeout=30,
            )
            data = resp.json()
            if "choices" in data and len(data["choices"]) > 0:
                text = data["choices"][0]["message"]["content"].strip()
                # Strip markdown code blocks if any
                if text.startswith("```"):
                    text = text.split("```")[1]
                    if text.startswith("json"):
                        text = text[4:]
                    text = text.strip()
                return json.loads(text)
        except Exception as e:
            log(f"  AI 调用失败: {e}")
        return None

    # ── Popup Detection ────────────────────────────────────

    def _try_dismiss_popup(self, nodes: list[dict]) -> bool:
        """Try to close common popups by finding dismiss buttons."""
        dismiss_keywords = ["关闭", "取消", "我知道了", "确定", "以后再说", "跳过", "×", "X"]
        for node in nodes:
            content = node["content"]
            if any(kw in content for kw in dismiss_keywords) and node["clickable"]:
                log(f"  检测到弹窗，尝试关闭: {content[:40]}")
                self._click_node(node)
                time.sleep(1)
                return True
        return False

    # ── Main Loop ──────────────────────────────────────────

    def _run_loop_sync(self):
        self._running = True
        self._stop_flag = False
        self._job_count = 0

        config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        greeting_cfg = config.get("greeting", {})
        interval = greeting_cfg.get("interval_seconds", 5)
        daily_limit = greeting_cfg.get("daily_limit", 50)
        today = datetime.now().strftime("%Y-%m-%d")

        if state.get("last_run_date") != today:
            state["daily_count"] = 0
            state["last_run_date"] = today
            self._save_state(state)

        log(f"=== 开始任务（{'USB真机' if self._device_type == 'usb' else '模拟器'}模式）===")
        log(f"今日已发送: {state['daily_count']}/{daily_limit}")

        # Ensure Boss app is in foreground
        self.device.app_start("com.hpbr.bosszhipin")
        time.sleep(3)

        stale_count = 0  # track rounds without progress

        while not self._stop_flag:
            while self._paused and not self._stop_flag:
                time.sleep(1)

            if state["daily_count"] >= daily_limit:
                log(f"已达到今日上限 ({daily_limit})")
                break

            # 1. Dump and clean UI
            try:
                nodes = self._dump_clean_ui()
            except Exception as e:
                log(f"UI 读取失败: {e}")
                time.sleep(2)
                continue

            if not nodes:
                time.sleep(1)
                continue

            # 2. Try dismiss popup first
            if self._try_dismiss_popup(nodes):
                stale_count = 0
                time.sleep(1.5)
                continue

            # 3. Ask AI to decide
            action = self._ask_ai(nodes, config, state)

            if action is None:
                # No AI → use heuristics: look for job links, swipe to browse
                log("  AI 未配置，使用启发式策略探索页面...")
                if not self._heuristic_action(nodes):
                    stale_count += 1
                else:
                    stale_count = 0

            else:
                act_type = action.get("action", "")
                reason = action.get("reason", "")
                log(f"  AI: {act_type} | {reason}")

                try:
                    if act_type == "click":
                        target_id = action.get("id", "")
                        node = next((n for n in nodes if n["id"] == target_id), None)
                        if node:
                            self._click_node(node)
                            self._job_count += 1
                            stale_count = 0
                        else:
                            log(f"  未找到节点 {target_id}")
                            stale_count += 1

                    elif act_type == "swipe_down":
                        self._swipe_down()
                        stale_count = 0

                    elif act_type == "swipe_up":
                        self._swipe_up()
                        stale_count = 0

                    elif act_type == "chat":
                        message = action.get("message", "")
                        if message:
                            if self._send_chat_message(message):
                                state["daily_count"] += 1
                                self._save_state(state)
                            stale_count = 0
                        else:
                            # AI should generate the message here
                            job_context = self._get_job_context(nodes)
                            gm = generate_greeting(
                                job_context.get("title", ""),
                                job_context.get("company", ""),
                                job_context.get("jd", ""),
                                config.get("resume_text", ""),
                                config.get("deepseek_api_key", ""),
                            )
                            if gm:
                                if self._send_chat_message(gm):
                                    state["daily_count"] += 1
                                    self._save_state(state)
                            stale_count = 0

                    elif act_type == "back":
                        self._press_back()
                        stale_count = 0

                    elif act_type == "dismiss":
                        self._press_back()  # fallback dismiss
                        stale_count = 0

                    elif act_type == "done":
                        log(f"  AI 判断任务完成: {reason}")
                        break

                    else:
                        log(f"  未知动作: {act_type}")
                        stale_count += 1

                except Exception as e:
                    log(f"  执行失败: {e}")
                    stale_count += 1

            # 4. Check staleness
            if stale_count >= 3:
                log("  连续无进展，尝试返回 + 下滑")
                self._press_back()
                time.sleep(1)
                self._swipe_down()
                stale_count = 0

            # 5. Random delay between actions
            time.sleep(interval + random.uniform(0, interval * 0.5))

        log("=== 任务完成 ===")
        self._running = False

    async def run_automation(self):
        await asyncio.to_thread(self._run_loop_sync)

    # ── Heuristic fallback (no AI) ────────────────────────

    def _heuristic_action(self, nodes: list[dict]) -> bool:
        """Simple rules when AI is not available."""
        # 1. Find and click "立即沟通"
        for node in nodes:
            if "立即沟通" in node["content"] and node["clickable"]:
                self._click_node(node)
                return True
        # 2. Find job titles and click the first one
        for node in nodes:
            if any(kw in node["content"] for kw in ["工程师", "开发", "Python", "Java", "前端", "后端"]):
                if node["clickable"]:
                    self._click_node(node)
                    return True
        # 3. Swipe to browse
        self._swipe_down()
        return True

    def _get_job_context(self, nodes: list[dict]) -> dict:
        """Extract job title and company from current UI."""
        title = ""
        company = ""
        for n in nodes:
            c = n["content"]
            if not title and any(kw in c for kw in ["工程师", "开发", "经理", "专员", "设计", "运营"]):
                title = c
            if not company and ("公司" in c or "科技" in c or "有限" in c):
                company = c
        if not title and nodes:
            title = nodes[0]["content"] if len(nodes) > 0 else ""
        return {"title": title, "company": company, "jd": ""}

    # ── State ──────────────────────────────────────────────

    def _load_state(self) -> dict:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))

    def _save_state(self, state: dict):
        STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    # ── Lifecycle ──────────────────────────────────────────

    async def start_browser(self):
        """Connect to device using config settings."""
        config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        device_type = config.get("device_type", "usb")
        device_serial = config.get("device_serial", "")
        device_addr = config.get("device_addr", "127.0.0.1:5555")
        await asyncio.to_thread(self.connect_device, device_type, device_serial, device_addr)

    def pause(self):
        self._paused = True
        log("任务已暂停")

    def resume(self):
        self._paused = False
        log("任务已恢复")

    def stop(self):
        self._stop_flag = True
        self._running = False
        log("正在停止任务...")

    async def close(self):
        self._running = False
        if self.device:
            self.device = None
        log("已断开设备")


boss_agent = BossAgent()
