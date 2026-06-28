# 🤖 Boss直聘求职助手

> AI-powered job-seeking agent for Boss直聘 — automated job matching, personalized greetings, controlled via real Android devices.

[![Python](https://img.shields.io/badge/Python-3.12-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.13+-teal.svg)](https://fastapi.tiangolo.com/)
[![uiautomator2](https://img.shields.io/badge/uiautomator2-3.6-green.svg)](https://github.com/openatx/uiautomator2)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

---

## 📖 目录

- [工作原理](#-工作原理)
- [架构](#-架构)
- [为什么不用 Web 端](#-为什么不用-web-端)
- [环境准备](#-环境准备)
- [快速开始](#-快速开始)
- [配置文件说明](#-配置文件说明)
- [API 文档](#-api-文档)
- [防检测策略](#-防检测策略)
- [项目结构](#-项目结构)
- [路线图](#-路线图)
- [常见问题](#-常见问题)

---

## 🧠 工作原理

系统是一个 **感知 → 决策 → 执行 → 等待** 的自主循环。三台"机器"协作完成：

```
┌──────────────┐      ┌──────────────────┐      ┌──────────────┐
│  uiautomator2 │ ───► │   DeepSeek AI    │ ───► │ uiautomator2 │
│   (眼睛)      │      │   (大脑)          │      │   (手)        │
└──────────────┘      └──────────────────┘      └──────────────┘
  读屏幕 UI 树          分析 + 决策              执行点击/滑动
```

### 完整控制闭环

```
                      ┌─────────────────────┐
                      │  Boss直聘 App 屏幕    │
                      └──────────┬──────────┘
                                 │
                      ① dump_hierarchy()
                                 │
                                 ▼
                      ┌─────────────────────┐
                      │  UI 树 → 清洗 → JSON  │
                      │  只保留文字节点 ~14个   │
                      └──────────┬──────────┘
                                 │
                      ② 发给 DeepSeek
                         + 用户配置 + 简历摘要
                                 │
                                 ▼
                      ┌─────────────────────┐
                      │  AI 返回动作 JSON     │
                      │  {"action":"click",  │
                      │   "id":"n3"}         │
                      └──────────┬──────────┘
                                 │
                      ③ 执行动作
                         click / swipe / chat / back
                                 │
                      ④ 随机延迟 5~7.5s
                                 │
                    ◄────────────┘
                  循环直到达上限或任务完成
```

### AI 决策 7 种动作

| 动作 | 触发条件 | 效果 |
|------|---------|------|
| `click` | AI 判断某岗位匹配用户条件 | 点击岗位标题 / "立即沟通" / 发送按钮 |
| `swipe_down` | 当前屏幕无匹配岗位 | 下滑翻页 |
| `swipe_up` | — | 上滑回顶部 |
| `chat` | 进入聊天对话框 | 生成个性化打招呼并发送 |
| `back` | 岗位不匹配或操作完成 | 按返回键 |
| `dismiss` | 检测到弹窗/提示 | 关闭弹窗 |
| `done` | 达到上限 / 无更多岗位 | 结束任务 |

---

## 🏗 架构

```mermaid
flowchart TB
    subgraph Frontend["Web 前端"]
        HTML["index.html<br/>配置编辑 · 实时日志 · 任务控制"]
    end

    subgraph Backend["FastAPI 服务 main.py"]
        API["REST API"]
        SSE["SSE 日志流"]
        CFG["配置/状态管理"]
    end

    subgraph Agent["Agent 核心 agent.py"]
        LOOP["自主控制循环"]
        UI["UI 树采集 & 清洗"]
        ACT["动作执行"]
    end

    subgraph AI["DeepSeek API"]
        DECISION["决策 AI<br/>分析屏幕 → 动作 JSON"]
        GREETING["招呼生成 AI<br/>JD + 简历 → 个性化文字"]
    end

    subgraph Device["Android 设备"]
        APP["Boss直聘 App"]
        U2["uiautomator2"]
    end

    HTML -->|HTTP| API
    HTML -->|EventSource| SSE
    API --> LOOP
    LOOP --> UI --> U2 --> APP
    LOOP --> DECISION --> LOOP
    LOOP --> GREETING
    LOOP --> ACT --> U2 --> APP
```

---

## ❓ 为什么不用 Web 端

| 方案 | 状态 | 原因 |
|------|------|------|
| Selenium (Chrome) | ❌ 失败 | Boss直聘检测 `navigator.webdriver`，`driver.get()` 静默失败，页面空白 |
| Playwright (Chromium) | ❌ 失败 | 同样被安全策略拦截，无法导航到搜索页 |
| **uiautomator2 (Android)** | ✅ 可行 | 系统级触摸模拟，不注入 JS，不被检测 |

Boss直聘对 Web 端的反爬检测非常严格。移动端 uiautomator2 使用的是 Android 系统的 **AccessibilityService**，这是系统内置的无障碍服务，不向 App 暴露任何自动化痕迹。

### USB 真机 vs 模拟器

| 维度 | USB 真机 ✅ 推荐 | 模拟器 ⚠️ |
|------|-----------------|-----------|
| 检测风险 | 低 — 真实设备指纹 | 高 — 模拟器特征明显，易被封号 |
| 成本 | 需要一台闲置 Android 手机 | 免费 |
| 稳定性 | 高 | 一般 |
| 连接方式 | USB ADB | TCP ADB (5555) |

---

## 🛠 环境准备

### 1. Python 依赖

```bash
pip install -r requirements.txt
```

依赖项：

| 包 | 版本 | 用途 |
|---|------|------|
| `fastapi` | ≥0.115 | Web 服务框架 |
| `uvicorn` | ≥0.34 | ASGI 服务器 |
| `jinja2` | ≥3.1 | HTML 模板渲染 |
| `requests` | ≥2.34 | HTTP 请求（DeepSeek API） |
| `uiautomator2` | ≥3.6 | Android 手机控制 |

### 2. ADB 工具

```bash
# Debian / Ubuntu
sudo apt install adb

# macOS
brew install android-platform-tools

# Windows
# 下载 Android SDK Platform Tools
# https://developer.android.com/tools/releases/platform-tools
```

验证安装：
```bash
adb version
# Android Debug Bridge version 1.0.41
```

### 3. Android 设备

#### 方案 A：USB 真机（推荐）

1. 准备一台 Android 手机
2. 进入 **设置 → 关于手机 → 连续点击「版本号」7 次**，开启开发者选项
3. **设置 → 开发者选项 → 开启「USB 调试」**
4. 如有「USB 调试（安全设置）」，也一并开启
5. USB 连接电脑，手机上确认「允许 USB 调试」弹窗
6. 在手机上安装 [Boss直聘 APK](https://www.zhipin.com/) 并**手动登录**

验证连接：
```bash
adb devices -l
# 应输出类似：
# ABCDEF123456    device usb:1-1 product:... model:...
```

#### 方案 B：模拟器（备选）

```bash
# 以雷电模拟器为例
# 1. 下载安装：https://www.ldmnq.com/
# 2. 创建 Android 9+ 实例
# 3. 设置 → 其他设置 → 开启 ADB 调试
# 4. 连接测试：
python -c "import uiautomator2; d=uiautomator2.connect('127.0.0.1:5555'); print(d.info)"
```

### 4. DeepSeek API Key

前往 [platform.deepseek.com](https://platform.deepseek.com/) 注册并获取 API Key。

---

## 🚀 快速开始

### 1. 克隆项目

```bash
git clone https://github.com/YOUR_USERNAME/bosszhipin-ai-agent.git
cd bosszhipin-ai-agent
pip install -r requirements.txt
```

### 2. 填写配置

复制并编辑 `config.example.json` 为 `config.json`：

```json
{
  "device_type": "usb",
  "device_serial": "",
  "deepseek_api_key": "sk-your-api-key-here",
  "resume_text": "3年Python后端开发经验，熟悉Django、FastAPI、PostgreSQL...",
  "search": {
    "keywords": ["Python开发", "后端开发"],
    "cities": ["郑州"],
    "salary_min": "4",
    "educations": ["不限"],
    "experiences": ["1年以下", "应届生"]
  },
  "greeting": {
    "use_ai": true,
    "interval_seconds": 5,
    "daily_limit": 50
  }
}
```

### 3. 启动服务

```bash
python main.py
```

浏览器打开 **http://127.0.0.1:8000**

### 4. 操作流程

```
浏览器界面操作：
  ① 选择「USB 真机」模式
  ② 点「扫描设备」→ 确认设备列表
  ③ 点「连接设备」→ 等待提示「设备已连接」
  ④ 填入 API Key 和简历
  ⑤ 点「开始任务」
  ⑥ 实时观察右侧日志面板
  ⑦ 可随时「暂停」「停止」
```

---

## ⚙ 配置文件说明

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `device_type` | `"usb"` / `"emulator"` | 是 | USB 真机 或 模拟器 |
| `device_serial` | string | 否 | USB 设备序列号，留空自动检测第一台 |
| `device_addr` | string | 否 | 模拟器地址，默认 `127.0.0.1:5555` |
| `deepseek_api_key` | string | 是 | DeepSeek API Key |
| `resume_text` | string | 推荐 | 简历文本（AI 生成个性化招呼的依据） |
| `search.keywords` | string[] | 是 | 搜索关键词 |
| `search.cities` | string[] | 是 | 目标城市 |
| `search.salary_min` | string | 否 | 最低薪资 (K/月) |
| `search.educations` | string[] | 否 | 学历要求 |
| `search.experiences` | string[] | 否 | 经验要求 |
| `greeting.use_ai` | boolean | 否 | 是否使用 AI 生成招呼，默认 true |
| `greeting.templates` | string[] | 否 | 备用招呼模板（AI 不可用时） |
| `greeting.interval_seconds` | number | 否 | 动作间隔秒数，默认 5 |
| `greeting.daily_limit` | number | 否 | 每日上限，默认 50 |

---

## 📡 API 文档

服务启动后访问 `http://127.0.0.1:8000/docs` 查看完整 Swagger 文档。

| 端点 | 方法 | 说明 |
|------|------|------|
| `/api/config` | GET | 读取配置 |
| `/api/config` | POST | 保存配置 |
| `/api/state` | GET | 读取运行状态 |
| `/api/devices` | GET | 扫描可用设备（USB + 模拟器） |
| `/api/logs` | GET | SSE 实时日志流 |
| `/api/start` | POST | 启动自动化任务 |
| `/api/pause` | POST | 暂停任务 |
| `/api/resume` | POST | 恢复任务 |
| `/api/stop` | POST | 停止任务 |
| `/api/connect` | POST | 连接设备 |
| `/api/disconnect` | POST | 断开设备 |
| `/api/analyze-resume` | POST | AI 分析简历 |

---

## 🛡 防检测策略

| 措施 | 实现 | 原理 |
|------|------|------|
| **USB 真机优先** | 默认使用真实 Android 设备 | 真机行为特征更接近真实用户 |
| **坐标随机偏移** | `random.randint(-5, 5)` | 避免每次点击同一像素 |
| **动作间隔随机** | `interval + uniform(0, interval*0.5)` | 模拟人类操作节奏 |
| **弹窗自动关闭** | 检测关键词列表（关闭/取消/我知道了等） | 防止弹窗阻塞流程 |
| **无进展回退** | 连续 3 轮无进展 → 按返回 + 下滑 | 模拟真实用户困惑行为 |
| **每日上限** | `daily_limit` 硬限制 | 避免异常高频操作触发风控 |
| **系统级操作** | uiautomator2 使用 Android Accessibility | 不注入 JS，不修改 App 代码 |

---

## 📁 项目结构

```
bosszhipin-ai-agent/
├── main.py              # FastAPI 服务 — 路由、SSE、配置/状态 API
├── agent.py             # 核心 — uiautomator2 连接、UI 解析、AI 决策循环、动作执行
├── deepseek.py          # DeepSeek API — 招呼生成、简历分析
├── config.json          # 用户配置（gitignore，不入库）
├── state.json           # 运行时状态（gitignore，不入库）
├── templates/
│   └── index.html       # 单页面 Web 前端
├── requirements.txt     # Python 依赖
├── .gitignore
└── README.md            # 本文件
```

### 文件职责

| 文件 | 核心职责 | 行数 |
|------|---------|------|
| `agent.py` | UI 树采集清洗、AI 决策循环、动作执行、弹窗检测、启发式 fallback | ~600 |
| `main.py` | FastAPI 路由、SSE 日志流、设备管理 API、简历分析 API | ~160 |
| `deepseek.py` | 招呼生成、简历结构化提取 | ~110 |
| `templates/index.html` | 单页面前端，配置编辑、日志面板、任务控制按钮 | ~570 |

---

## 🗺 路线图

- [x] FastAPI 服务 + Web 前端
- [x] DeepSeek API 接入（决策 + 招呼生成）
- [x] Agent 核心循环框架
- [x] USB 真机 + 模拟器双模式
- [x] 防检测机制（坐标偏移、随机延迟、弹窗兜底）
- [x] 启发式 fallback（AI 不可用时）
- [x] SSE 实时日志流
- [ ] 真机完整流程测试
- [ ] 多设备并行支持
- [ ] Docker 一键部署
- [ ] 定时任务（每日自动执行）
- [ ] 统计面板（沟通转化率、岗位匹配度）

---

## ❓ 常见问题

<details>
<summary><b>Q: adb devices 能看到设备，但 uiautomator2 连不上？</b></summary>

```bash
# 检查手机上是否安装了 uiautomator2 的守护 APK
python -m uiautomator2 init
# 这会自动安装 atx-agent APK 到手机上
# 如果报权限错误，手动确认手机屏幕上的安装授权弹窗
```
</details>

<details>
<summary><b>Q: Boss直聘会封号吗？</b></summary>

本项目采取了多项防检测措施（USB 真机、坐标随机偏移、动作间隔随机等），但**任何自动化操作都有一定风险**。建议：

- 优先使用 **USB 真机**，不要用模拟器
- `daily_limit` 不要设太高（建议 ≤ 50/天）
- `interval_seconds` 不要低于 5 秒
- 不要 24 小时连续运行
</details>

<details>
<summary><b>Q: AI 决策质量不好怎么办？</b></summary>

决策质量取决于：
1. **Prompt 调优** — 修改 `agent.py` 中的 `DECISION_PROMPT` 模板
2. **UI 清洗质量** — `_dump_clean_ui()` 中的过滤逻辑
3. **DeepSeek 模型** — 建议使用 `deepseek-chat` 或 `deepseek-reasoner`

建议先跑几轮观察日志，根据实际 UI 树内容微调 Prompt。
</details>

<details>
<summary><b>Q: 支持哪些 Android 版本？</b></summary>

Android 5.0+ 理论支持。推荐 Android 9+。
</details>

---

## 📄 License

MIT License

---

## ⚠️ 免责声明

本项目仅供学习研究使用。使用者应自行承担因使用本项目产生的任何风险和责任，包括但不限于账号安全、求职结果等。请遵守 Boss直聘的用户协议和相关法律法规。

---

<p align="center">
  <sub>Made with ☕ and ❤️</sub>
</p>
