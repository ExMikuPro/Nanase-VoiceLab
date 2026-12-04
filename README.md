<div align="center">
  <img src="electron/build/icon.png" alt="Nanase VoiceLab" width="96" height="96" />
  <h1>Nanase VoiceLab</h1>
  <p>面向 Apple Silicon（MLX）与 NVIDIA CUDA 的本地语音工作站，集成 Qwen3-TTS 与 Breeze-TTS-2。</p>
  <p>
    <code>Python 3.12</code> ·
    <code>macOS arm64 / Windows x64 / Linux x64</code> ·
    <code>MLX-Audio / PyTorch CUDA</code> ·
    <a href="#许可证与使用范围">GPLv3</a>
  </p>
  <p>
    <a href="#快速开始">快速开始</a> ·
    <a href="#工作站功能">功能概览</a> ·
    <a href="#mcp-server-接入指南">MCP 接入</a> ·
    <a href="#模型与缓存">模型与缓存</a> ·
    <a href="#pythonhttp-与命令行脚本">API 与 CLI</a> ·
    <a href="#项目结构与开发">开发文档</a>
  </p>
</div>

Nanase VoiceLab 提供从音色设计、参考音频克隆到多角色配音与视频时间轴对齐的完整本地工作流：

* **自由试音（VoiceDesign）**：通过自然语言描述音色、情绪与语速，生成日语、中文和英语语音并归组对比候选。
* **声音克隆（Base）**：导入 3–15 秒参考音频与逐字稿，自动规范化为 24 kHz 单声道 WAV 后克隆目标音色。
* **多角色配音项目**：支持先试音确认声线版本、再由 Breeze-TTS-2 批量合成正式台词，并附带项目文件库管理。
* **视频台本配音（`/journey`）**：按 30 fps 帧清单对齐旁白时间轴，支持长句保音高变速与 Remotion 素材导出。
* **MCP Server 与兼容 API**：内置 `stdio` MCP 服务与 `/v1/audio/speech` HTTP 端点，单进程常驻模型，支持一键卸载释放内存。

## 快速开始

### macOS（Apple Silicon · MLX）

在 Apple Silicon Mac 上安装 `uv`。如需使用声音克隆格式转换或视频台本配音，还需安装 `ffmpeg`。首次启动会创建 Python 3.12 环境、安装锁定依赖并按需下载模型：

```sh
git clone https://github.com/mio-kobo/mio-voice.git
cd mio-voice
./scripts/run.sh
```

启动后浏览器会自动打开工作站（默认 [127.0.0.1:3000](http://127.0.0.1:3000)，占用时尝试 `3001`；语音 API 默认监听 [127.0.0.1:8000](http://127.0.0.1:8000/openapi.json)）。可通过 `.env` 固定端口或配置缓存目录，格式见 [.env.example](.env.example)。关闭浏览器后后台服务继续运行，停止服务执行：

```sh
./scripts/stop.sh
```

| 操作 | 命令或位置 |
|---|---|
| 安装或重建环境、校验模型 | `./scripts/setup.sh` |
| 检查 Python、Metal 计算和 HF 缓存写入 | `./scripts/check_env.py` |
| 重新生成中日文验收样本，并用 macOS 播放日语 WAV | `./scripts/smoke_test.py` |
| 启动服务但不弹出浏览器 | `VOICELAB_OPEN_BROWSER=0 ./scripts/run.sh` |
| 查看启动、模型加载或推理异常 | `logs/service.log` |
| 回收常驻模型内存 | 在试音记录右上角点击「卸载模型」，下次请求时自动重载 |
| 运行单元测试 | `uv run --locked python -m unittest discover -s tests` |
| 运行浏览器端到端验收 | 服务运行时执行 `uv run --with playwright python tests/browser_acceptance.py` |
| 打包轻量 macOS 桌面应用（`2.2 MB` 主体，首次启动自动补全环境） | `./scripts/build_app.sh`（生成 `dist/Nanase VoiceLab.app`） |

### Windows x64（NVIDIA CUDA）

* **桌面便携版**：双击运行 `Nanase-VoiceLab-0.1.0-windows-x64-portable.exe`，首次启动会自动安装 `uv` 和锁定的 Python 依赖，并启动本机 CUDA 服务。如需单独打包便携版，在 `electron` 目录运行 `npm ci`，再执行 `npm run dist:win -- portable`（输出至 `electron/dist/`）。
* **命令行启动**：安装 NVIDIA 驱动和 `uv` 后，在项目目录的 PowerShell 中运行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\windows-cuda.ps1
```

启动后在浏览器打开 [127.0.0.1:8000](http://127.0.0.1:8000)。按 `Ctrl+C` 停止服务，或通过 `-Port` 指定其他端口。模型权重与 Breeze 推理代码会在首次使用时自动下载并校验。

### Linux x86-64（NVIDIA CUDA）

安装 NVIDIA 驱动和 `uv` 后，在项目目录运行 `./scripts/run.sh`。通过 SSH 启动时，终端会打印网页工作站的地址；执行 `./scripts/stop.sh` 停止服务。桌面版可运行 `.AppImage`，也可解压 `.tar.gz` 后启动 `nanase-voicelab-desktop`。

> **CUDA 精度说明**：Windows 和 Linux 上的 CUDA 后端使用 BF16 官方权重，需要支持原生 BF16 的 NVIDIA 显卡。已有项目中的 `8bit` 和 `5bit` 设置仍可读取，CUDA 后端会自动映射至 BF16 VoiceDesign 合成。

### 桌面端打包与 GitHub Release

发布指向当前代码的 GitHub Release 时，[Desktop release 工作流](.github/workflows/desktop-release.yml)会在三个平台的原生 runner 上并行构建，全部成功后上传六个安装包：

| 平台 | 发布文件 |
|---|---|
| macOS Apple Silicon | `.dmg` 和 `.zip` |
| Windows x64 | 安装版和便携版 `.exe` |
| Linux x86-64 | `.AppImage` 和 `.tar.gz` |

发布前可在 Actions 中手动触发 **Desktop release**，并从该次运行的 Artifacts 下载构建包。版本号取自 [electron/package.json](electron/package.json)。工作流会校验内置的两套旁白参考素材，模型权重与 CUDA 依赖在应用首次使用时按需下载。

GitHub Release 必须允许发布后添加附件。默认为 macOS 临时签名，Windows 生成未签名的安装文件。三端共用 [圆角应用图标](electron/build/icon.png)；macOS DMG 的安装背景与磁盘图标位于 `electron/build/`，由 [electron/package.json](electron/package.json) 中的 `dmg` 字段指定。发布包携带示例配置和逐字稿。旁白原声由本机素材提供，只有对应参考文件齐全时才会显示固定音色。

## 工作站功能

### 1. 自由试音（VoiceDesign）

在左侧边栏进入「自由试音」，支持日语、中文和英语，共用同一套 Qwen3-TTS VoiceDesign 模型：

* **表单与快捷指导**：选择 `shione` 或 `haruka` 等预设模板（`characters/*/voice_profile.json`），输入台词并在「声音指导」中通过情绪、语速和声学质感标签微调，或展开「基础音色、音高和发音」精细调整。选择 2 至 4 个候选时会逐个生成并归组对比。
* **存为角色模板**：修改声音指导后，可点击「存为角色模板」将其保存为全局模板（写入 `characters/`）或保存到指定配音项目。
* **JSON 批量生成**：切到「JSON 输入」提交包含 `lines` 数组的脚本，同名角色会自动复用同一随机种子；可选 `duration_seconds`（0.1–300 秒）对齐目标时长。
* **试音记录与批量管理**：音频与元数据成对保存在 `outputs/<角色>/`，支持试听、下载 WAV、回溯实际 `instruct`，以及通过「批量管理」重命名、分组或删除。

### 2. 声音克隆（Base）

在左侧边栏点击「声音克隆」进入独立克隆面板，使用 Qwen3-TTS 1.7B Base：

* **参考音频**：拖入或选择本地音频文件（支持 WAV / MP3 / M4A 等常见格式，建议 3–15 秒清晰人声），选好后可直接在页面试听，后端会自动通过 `ffmpeg` 规范化为 24 kHz 单声道 WAV。
* **参考台词**：手动输入参考音频读出的内容，或直接将 `.txt` / `.md` / `.srt` 等文本文件拖入文本框。
* **生成与对比**：填写目标台词、选择目标语言和候选数量后生成，结果保存在 `outputs/clone/` 并自动进入下方「试音记录」。

### 3. 配音项目与文件库

在左侧边栏点击「新建项目」可创建独立项目，并支持自定义项目图标（Fluent UI System Icons）与配色：

* **先试音后配音**：提交包含 `auditions`（试音词与基础声线）和 `lines`（正式台词与逐句指导）的 JSON。新角色生成试音后停留在「待确认试音」，试听确认后再由 Breeze TTS 2 复用已确认声线生成正式台词（项目模式支持中文和英文）。
* **声线版本与编剧提示词**：在顶部折叠栏「已确认的角色声线」中可切换历史版本或从当前 JSON 重新试音；在「JSON 格式与示例」中可一键复制给编剧 AI 的结构提示词，或载入「小夏与小柚」对话示例。
* **配音组与文件库**：支持整组连播、正/倒序切换、打包下载 WAV 压缩包；切到「文件库」标签可按文件夹管理项目音频、文本和图片素材。

### 4. 视频台本配音（`/journey`）

在顶栏点击「视频台本配音」或「中文女声试音」，用于对齐固定帧率视频项目的旁白配音：

* **导入与对齐**：导入视频项目的 `script.json`（可同时或分次导入 `audio-manifest.json`），确认旁白音色后点击「开始配音」。工作站默认从工作站目录旁的 `mio-compiler-journey`（可通过 `.env` 的 `MIO_JOURNEY_ROOT` 指定）读取对应集的时长清单，按 30 fps、场景前导与收尾、转场重叠和 `pauseAfter` 对齐时间轴。长句通过 `ffmpeg` `atempo` 保留音高加速，短句末尾补静音，加速超过 1.4 倍会自动标记并比较候选。
* **参考音色与微调**：在「旁白声音 → 角色音色」可选用固定原声（「耐心老师」或「Sweet Girl」），或使用自定义/试音音色。生成后可在逐句时间轴中点击「改读音」（自动锁定原种子与原时间窗重配本句）或「改字幕」，并导出整轨 `narration.wav` 或 WAV / MP3（128 kbps）格式的 Remotion 素材 ZIP（写入 `outputs/journey/<任务编号>/`）。
* **中文女声试音与盲听对比**：页面顶部提供「自然中文女声对比」（10 组音色、每组 3 遍同种子盲听与对比，配置位于 `characters/natural-mandarin.json`）与「中文女声试音」（剧本原文试听，配置位于 `characters/mandarin-auditions.json`）。服务运行时可执行 `.venv/bin/python scripts/build_auditions.py` 或追加 `--natural` 重建样本。

## MCP Server 接入指南

先执行 `./scripts/run.sh` 启动 VoiceLab。Gemini CLI、Cursor 等客户端通过 stdio 启动 `app.mcp_server`，将工具调用转发给正在运行的本地 FastAPI 进程（避免在第二个进程中重复加载模型内存）。

### Gemini CLI

```sh
gemini mcp add --scope user --timeout 660000 nanase-voicelab uv -- \
  --directory /path/to/mio-voice run python -m app.mcp_server
gemini mcp list
```

`--` 后的参数传给 `uv`；超时设为 11 分钟以覆盖首次加载模型与单条生成耗时。

### 通用 `mcpServers` 配置

默认请求 `http://127.0.0.1:<API_PORT>`（`app/config.py` 默认 `8000`）；若端口不同，可在 `env` 中补充 `"NANASE_VOICELAB_URL"`：

```json
{
  "mcpServers": {
    "nanase-voicelab": {
      "command": "uv",
      "args": [
        "--directory", "/path/to/mio-voice",
        "run", "python", "-m", "app.mcp_server"
      ]
    }
  }
}
```

### 暴露的工具

* `get_lab_config`：读取可用模型、支持语言与角色模板（`profiles`）。
* `list_projects` / `get_project`：查看项目列表、已确认声线、版本及配音组进度。
* `generate_take`：在自由试音区生成单条 WAV（支持 `duration_seconds`），返回 `audio_url`、`output_path` 与实际时长。
* `submit_project_batch` / `approve_project_batch`：提交项目 `auditions` / `lines` JSON（默认轮询至 `review` 或 `done`），试听后确认声线继续生成正式台词。
* `unload_model`：释放常驻模型内存。

## 模型与缓存

### Apple Silicon（MLX）

| 用途 | Hugging Face 权重 | 固定 revision |
|---|---|---|
| 默认 VoiceDesign | [VoiceDesign 1.7B 8-bit](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit) | `f90d617701d9f7f4ca499291e0b57f2b3c2fd2ee` |
| 轻量备用 VoiceDesign | [VoiceDesign 1.7B 5-bit](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-5bit) | `6e936cfb98d95b707bd1f85351874a377230fe83` |
| 声音克隆 / 固定旁白 | `mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit` | `e7dd0585652209fa0d7783659aad4e8a324de11c` |
| 轻量备用声音克隆（CLI） | `mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit` | `50f45ef0047cde7e84c2ef04326acb8ada2436a7` |
| 项目多角色合成 | `mlx-community/Breeze-TTS-2-mlx-4bit` | `3a06d26b172ea4ae1da2f42d708383e9c79d5526` |
| 命令行回读校验（ASR） | `mlx-community/Qwen3-ASR-0.6B-8bit` | `89e96d92ba34aca20b3e29fb10cc284097d1219f` |

### Windows / Linux（NVIDIA CUDA · BF16）

| 用途 | Hugging Face 权重 | 固定 revision |
|---|---|---|
| VoiceDesign | `Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign` | `5ecdb67327fd37bb2e042aab12ff7391903235d3` |
| 声音克隆 / 固定旁白 | `Qwen/Qwen3-TTS-12Hz-1.7B-Base` | `fd4b254389122332181a7c3db7f27e918eec64e3` |
| 项目多角色合成 | `BreezeBlue/Breeze-TTS-2` | `3e28c5151381a722f1d8661b4118c298caa77aa4` |

首次载入 VoiceDesign 模型前会按 [models.json](models.json) 核对文件大小、权重 SHA-256 与 Git blob 摘要，完整缓存后可离线使用。8-bit VoiceDesign 共 14 个文件，逻辑大小 **3,080,140,867 B（2.87 GiB）**。默认缓存在 `~/.cache/huggingface/hub/`，可在 `.env` 中通过 `VOICELAB_MODEL=5bit` 切换默认模型或通过 `HF_HUB_CACHE` 指定外部缓存目录。

## Python、HTTP 与命令行脚本

### Python 与 HTTP 调用

```python
from app.audio_generator import generate_voice

path = generate_voice(
    text="おはよう！今日はいい天気だね。",
    language="Japanese",
    instruct="A clear, cheerful feminine voice with natural Tokyo Japanese pronunciation.",
    output="outputs/shione/test.wav",
)
print(path)
```

`generate_candidates(..., output="outputs/shione/take.wav", count=3)` 会批量生成带编号的 WAV。项目保留了兼容的推理端点，可直接通过 HTTP 调用：

```sh
curl --noproxy '*' --fail-with-body http://127.0.0.1:8000/v1/audio/speech \
  -H 'Content-Type: application/json' \
  -d '{"model":"mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit","input":"おはよう！今日は何をしようか？","lang_code":"Japanese","instruct":"A friendly voice with natural Tokyo Japanese pronunciation.","response_format":"wav"}' \
  --output outputs/from_api.wav
```

[官方 Studio 页面源代码](https://github.com/Neywa-Labs/mlx-audio/blob/e548b5e42760e99ad34e066da4c8b25f5612bdff/mlx_audio/ui/app/text-to-speech/page.tsx) · [MLX-Audio Qwen3-TTS 文档](https://github.com/Neywa-Labs/mlx-audio/blob/e548b5e42760e99ad34e066da4c8b25f5612bdff/mlx_audio/tts/models/qwen3_tts/README.md) · [Qwen3-TTS 原始模型卡](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign)

### 命令行参考音色克隆

将参考音频与校对后的逐字稿放入 `references/reference.wav` 与 `references/reference.txt`，目标台词写入 `inputs/target.txt`（`references/`、`inputs/`、`outputs/`、`logs/` 均不纳入 Git）：

```sh
source .venv/bin/activate
python scripts/transcribe_reference.py --audio references/reference.wav --language Chinese
python scripts/clone_reference.py --audio references/reference.wav --reference-text references/reference.txt --text-file inputs/target.txt
afplay outputs/voice_clone/local_clone.wav
```

批量读取目录 TXT 并输出对照报告与 ASR 回读检查：

```sh
python scripts/clone_reference.py --audio references/reference.wav --reference-text references/reference.txt --batch inputs/
python scripts/compare_audio.py --asr
```

如内存受限，可通过 `--model mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit` 切换轻量 Base 模型；缓存完整后设置 `HF_HUB_OFFLINE=1` 可完全离线运行。实验报告输出至 `outputs/voice_clone/experiment_report.md`。

## 项目结构与开发

```text
app/            FastAPI 后端、MLX/CUDA 推理适配、MCP Server 与静态前端（app/static/）
characters/     角色预设模板、试音配置及旁白参考音频
electron/       跨平台 Electron 桌面壳与多端打包配置
scripts/        服务启停、环境校验、参考克隆脚本与 macOS 原生启动器
tests/          单元测试与 Playwright 浏览器端到端验收
```

代码结构、设计规范及页面功能扩展指引见 [AGENTS.md](AGENTS.md)。

## 许可证与使用范围

* **本项目代码**：采用 **GNU GPLv3（GPL-3.0）** 开源协议发布，全文见 [LICENSE](LICENSE)。
* **上游模型与第三方组件**：Qwen 原始模型及上述 MLX 量化模型卡标注 **Apache-2.0**，MLX-Audio 与页面使用的 Fluent UI System Icons（见 [app/static/fluent-icons.LICENSE](app/static/fluent-icons.LICENSE)）均采用 **MIT** 协议。[Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) · [Apache-2.0 正文](https://www.apache.org/licenses/LICENSE-2.0) · [MLX-Audio MIT 正文](https://github.com/Neywa-Labs/mlx-audio/blob/main/LICENSE) · [MLX-Audio](https://github.com/Neywa-Labs/mlx-audio)
* **声音权利说明**：分发或公开使用时请遵守 GPLv3 协议条款，并单独核实台词、角色及第三方声音权利；使用真人录音进行声音克隆须获得对应授权。

## 附录：本机验收报告（2026 年 12 月 1 日）

<details>
<summary>点击展开完整硬件环境、依赖版本与 A–F 验收记录</summary>

Apple M4 Pro，14 核 CPU（10 个性能核、4 个能效核），24 GiB 统一内存。macOS 15.8.2（24H232），ARM64，Rosetta 标志为 0。系统入口 Python 为 3.9.6，工作站使用 uv 管理的原生 CPython 3.12.16。Homebrew 7.0.16-26-gcbb28f3、uv 0.13.7、Node.js 26.13.0。[MLX 安装要求](https://ml-explore.github.io/mlx/build/html/install.html)

项目安装了 58 个 Python 包，完整版本记录见 `uv.lock`，主要版本如下：

| 依赖 | 版本 | 依赖 | 版本 |
|---|---|---|---|
| mlx / mlx-metal | 0.32.5 | mlx-audio | 0.6.8 |
| transformers | 5.24.1 | huggingface-hub | 2.5.0 |
| soundfile | 0.14.0 | numpy | 2.5.5 |
| fastapi | 0.165.0 | uvicorn | 0.55.0 |
| requests | 2.34.2 | python-dotenv | 1.2.4 |

| 测试 | 实测结果 | 产物或证据 |
|---|---|---|
| A · 环境 | 原生 ARM64、MLX 与 MLX-Audio 导入、Metal GPU 实际计算和缓存写入均通过 | `logs/verify-setup.log` |
| B · 模型 | 8-bit 首次实测加载 12.47 秒，已完成独立 HF 官方缓存校验，14 个文件通过。载入后 MLX 活跃分配 2.93 GiB | `logs/hub-verify.log`、`logs/smoke.json` |
| C · 日语 | 指定的完整音色描述和台词生成 24 kHz、单声道、16-bit PCM WAV。2.48 秒，119,084 B，macOS afplay 播放完成 | `outputs/smoke_test.wav` |
| D · 中文 | 「你好，今天也要加油哦。」生成同格式 WAV，2.08 秒，99,884 B | `outputs/smoke_zh.wav` |
| E · API | 向官方 speech 端点 POST 后收到 HTTP 200、audio/wav，独立读回 24 kHz、2.48 秒音频 | `outputs/api_test.wav`、`logs/http-headers.txt` |
| F · 浏览器 | 在实际 Chrome 中填写台词和描述、切换模板、生成两个候选、点击播放器至结束、下载 WAV 并逐字节摘要比对。刷新后历史可见 | `logs/browser.json`、`logs/browser.png` |
| 额外验证 | 显式卸载后模型列表为空，再发英语请求可重新加载并生成 2.88 秒 WAV | `outputs/smoke_en.wav`、`logs/reload.json` |

使用 faster-whisper small 在 CPU 上离线回读验证：日语转写为「おはよう!今日は何をしようか?」，中文为「你好,今天也要加油哦!」，原始结果见 `logs/asr.json`。

| 直接推理样本 | 合成并写盘 | 音频时长 | RTF | MLX 峰值分配 |
|---|---:|---:|---:|---:|
| 日语，载入后的首句 | 4.03 秒 | 2.48 秒 | 1.62 | 4.40 GiB |
| 中文，同一进程后续句 | 0.90 秒 | 2.08 秒 | 0.43 | 4.44 GiB |

2026 年 12 月 1 日在 Apple M4 Pro 上复验提交 `30e8a79`：直接生成日语 3.04 秒、中文 1.92 秒（24 kHz 单声道 16-bit PCM）；Chrome 158.0.8127.89 端到端验收在已有历史与空历史实例上均通过，下载 WAV SHA-256 一致，脚本零报错。

</details>
