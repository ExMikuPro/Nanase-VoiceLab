# Nanase VoiceLab

在 Apple Silicon Mac 上用文字设计原创角色音色。选择 Shione 或 Haruka，输入台词，编辑声音指导，然后点击「生成语音」。日语、中文和英语共用同一个 Qwen3-TTS VoiceDesign 模型。每份候选都可以试听、下载和回溯生成描述。

## 启动和停止

在 Apple Silicon Mac 上安装 uv。如果要使用视频台本配音，还需要安装 ffmpeg。首次运行以下命令会创建 Python 3.12 环境、安装锁定的依赖并下载默认模型。工作站在后台启动，浏览器自动打开；再次运行会打开已有实例。

```sh
git clone https://github.com/mio-kobo/mio-voice.git
cd mio-voice
./scripts/run.sh
```

终端会打印实际地址。页面默认使用 [127.0.0.1:3000](http://127.0.0.1:3000)，端口被占用时尝试 3001。MLX-Audio API 默认使用 [127.0.0.1:8000](http://127.0.0.1:8000/openapi.json)。如需固定端口，可参照 `.env.example` 设置 `.env`。关闭浏览器后，服务继续运行。

```sh
./scripts/stop.sh
```

| 操作 | 命令或位置 |
|---|---|
| 安装或重建环境、校验模型 | `./scripts/setup.sh` |
| 检查 Python、Metal 计算和 HF 缓存写入 | `./scripts/check_env.py` |
| 重新生成中日文验收样本，并用 macOS 播放日语 WAV | `./scripts/smoke_test.py` |
| 打开服务但不弹出浏览器 | `VOICELAB_OPEN_BROWSER=0 ./scripts/run.sh` |
| 查看启动、模型加载或推理异常 | `logs/service.log` |
| 回收常驻模型内存 | 在试音记录右侧点击「卸载模型」，下一次请求会重新加载 |
| 重跑浏览器验收 | 服务运行时执行 `uv run --with playwright python tests/browser_acceptance.py`，使用已安装的 Google Chrome |

## 视频台本配音

在工作站首页点击「视频台本配音」，按需要调整旁白声音描述，再将视频项目的 `src/video/episodes/episode-01/script.json` 拖入。页面会直接开始生成，刷新后可以继续查看进度。使用文件选择器效果相同。

工作站通过台本的 `episode` 自动查找同集的 `audio-manifest.json`，按 cue ID 读取 `durationFrames`，并采用台本的语言和术语读音。视频项目默认位于工作站目录旁的 `mio-compiler-journey`，另一个位置可通过 `.env` 设置 `MIO_JOURNEY_ROOT`，重启生效。也可以一次拖入配对的两个 JSON。在本机只拖入原项目的音频清单也能反查台本。缺少时长的台词会在启动推理前提示具体 ID。

时间轴采用该项目 Episode 01 的 30 fps、场景前导与收尾、转场重叠、标点停顿和 `pauseAfter` 覆盖。逐句输出为 24 kHz 单声道 PCM WAV，每帧对应 800 个采样。长句使用 ffmpeg 的 atempo 保留音高加速，短句保留自然语速并补尾部静音。起声偏晚或加速超过 1.4 倍时会自动重试，最多比较三个候选。最终仍超过 1.4 倍的句子会在表中标记，便于优先试听。

完成后可以下载整集旁白 WAV，或下载 Remotion 素材 ZIP。使用与导入时相同的台本。ZIP 内的 `public/audio/<集名>/*.wav` 与 `src/video/episodes/<集名>/audio-manifest.json` 应配套使用，清单以 WAV 文件名引用新音轨。原项目的独立 sherpa ASR 脚本固定读取旧 MP3；Remotion 播放按清单读取。生成和下载均只在工作站的 `outputs/journey/<任务编号>/` 中写入。对相同台本、时长、模型和声音指导再次导入，会复用已完成的结果；中断后重新拖入，可从已经保存的句子继续。

### 中文女声试音

在工作站首页点击「中文女声试音」 可试听不同风格的普通话女声。列表前三项侧重日常交谈。所有候选朗读第一集片尾连续三条原文（s13-c1 至 s13-c3），使用相同的模型和响度目标，保留各自的自然语速。每张卡片可展开声音提示词；点击「选用」会把该候选的提示词、模型和初始随机种子用于下一次导入。刷新页面会保留选择，手动改写声音指导或更换模型可切换为自定义设置。VoiceDesign 跨台词采样时音色可能有变化。

候选定义在 `characters/mandarin-auditions.json`。服务运行时，从项目目录执行 `.venv/bin/python scripts/build_auditions.py` 可根据剧本原文重新构建试听列表。样本保存到 `outputs/auditions/`，没有改动的样本会复用。

### 自然中文女声对比

在视频台本配音页的「自然中文女声对比」中，十组音色分别朗读同一段四句中文对话，每组有三遍独立生成。按 03、01、04、08、02、05、06、07、09、10 排列。切换到同一遍可以横向比较音色，也可以连续比较同一组的三遍。点击「打乱顺序盲听」可隐藏名称和提示词，「揭晓音色」保留当次排列，再点击「选用此遍」即可用于下一次剧本生成。

完整五项提示、统一约束和原文位于 `characters/natural-mandarin.json`。服务运行时执行 `.venv/bin/python scripts/build_auditions.py --natural` 可重新构建。三遍分别使用种子 2801、2802、2803；每组的同一遍都使用相同种子。模型为 Qwen3-TTS VoiceDesign 8-bit，采样设置取该固定模型的默认值，所有样音应用相同的响度处理。

## 音色和候选

角色文件见 `characters/shione/voice_profile.json` 和 `characters/haruka/voice_profile.json`。两者都是可编辑的实验草案。修改 JSON 后刷新页面即可载入，网页上的临时修改只记录在对应试音中。模型和 revision 字段记录模板建立时使用的版本，实际生成以页面模型选择为准。

将台词填入「配音台本」，将音质、情绪、音高倾向、语速、发音风格填入「声音指导」。页面会把这些描述合并为模型支持的自然语言 `instruct`。选择 2 至 4 个候选时会逐个生成。语音和元数据成对保存在 `outputs/<角色>/` 中。展开试音记录可以看到实际送出的声音指导；JSON 另存语言、模型 revision、耗时和采样率。相同提示的多次采样可产生不同音色。

官方 Studio 的 TTS 页面没有提供 VoiceDesign 的 `instruct` 字段，且只对部分其他模型发送语言选项。本项目提供专用页面，保留 MLX-Audio 官方 HTTP 生成端点、请求格式与推理工作线程。模型使用自身采样配置。[官方 Studio 页面源代码](https://github.com/Neywa-Labs/mlx-audio/blob/e548b5e42760e99ad34e066da4c8b25f5612bdff/mlx_audio/ui/app/text-to-speech/page.tsx) · [MLX-Audio Qwen3-TTS 文档](https://github.com/Neywa-Labs/mlx-audio/blob/e548b5e42760e99ad34e066da4c8b25f5612bdff/mlx_audio/tts/models/qwen3_tts/README.md)

## 模型和缓存

| 用途 | Hugging Face 权重 | 固定 revision |
|---|---|---|
| 默认，已完成验收 | [VoiceDesign 1.7B 8-bit](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit) | `f90d617701d9f7f4ca499291e0b57f2b3c2fd2ee` |
| 内存受限时的备用模型，按需下载 | [VoiceDesign 1.7B 5-bit](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-5bit) | `6e936cfb98d95b707bd1f85351874a377230fe83` |

两种量化均源自 Qwen 的 1.7B VoiceDesign。首次安装或选用模型时，从 Hugging Face 下载缺失文件。每个进程首次载入某一版本前，按 `models.json` 核对文件大小、权重 SHA-256 和小文件 Git blob 摘要。完整缓存可离线使用。8-bit 共 14 个文件，逻辑大小 **3,080,140,867 B（2.87 GiB）**，其中两个 safetensors 权重合计 3,075,602,023 B。[原始模型卡](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign)

本机默认缓存位于用户目录。以下是 8-bit 快照相对于家目录的位置，实际数据由 Hugging Face 的 blobs 和 snapshots 共同管理。

```text
~/.cache/huggingface/hub/models--mlx-community--Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit/snapshots/f90d617701d9f7f4ca499291e0b57f2b3c2fd2ee
```

页面可以逐次切换模型。要改变默认值，将 `.env` 中的 `VOICELAB_MODEL` 改为 `5bit`，然后停止并重新启动服务。可在同一文件中设置 `HF_HUB_CACHE` 指向仓库外的目录。配置格式见 `.env.example`。安装脚本使用 uv、项目内的 `.venv` 和 `uv.lock`。服务按需手动启动，无需管理员权限或 API Key。

## Python 和 HTTP

从项目目录使用 `.venv/bin/python`。Python 生成模块使用已安装版本的 `mlx_audio.tts.utils.load_model` 和 `model.generate_voice_design(text=..., language=..., instruct=...)`。WAV 直接使用模型返回的采样率。模型在当前 Python 进程内复用，可通过 `unload_model()` 释放。多个客户端共享服务模型时使用 HTTP。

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

`generate_candidates(..., output="outputs/shione/take.wav", count=3)` 接受相同的文本、语言和描述，返回三个带编号的 WAV 路径。直接调用 Python 时由调用方指定文件名。网页自动为每份候选生成唯一文件名。

```sh
curl --noproxy '*' --fail-with-body http://127.0.0.1:8000/v1/audio/speech \
  -H 'Content-Type: application/json' \
  -d '{"model":"mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit","input":"おはよう！今日は何をしようか？","lang_code":"Japanese","instruct":"A friendly voice with natural Tokyo Japanese pronunciation.","response_format":"wav"}' \
  --output outputs/from_api.wav
```

## 本机验收报告 · 2026 年 12 月 1 日

Apple M4 Pro，14 核 CPU（10 个性能核、4 个能效核），24 GiB 统一内存。macOS 15.8.2（24H232），ARM64，Rosetta 标志为 0。项目卷约余 1.4 TiB，安装结束时缓存所在卷约余 82 GiB。系统入口 Python 为 3.9.6，工作站使用 uv 管理的原生 CPython 3.12.16。开始时未激活其他 venv 或 Conda 环境；在 uv 缓存中检测到其他环境。Homebrew 7.0.16-26-gcbb28f3、uv 0.13.7、Node.js 26.13.0 均为原有安装。MLX 官方标明原生 Python ≥ 3.10、macOS ≥ 14；此次安装的 MLX-Audio 要求 Python ≥ 3.11。[MLX 安装要求](https://ml-explore.github.io/mlx/build/html/install.html)

项目安装了 58 个 Python 包，完整版本记录见 `uv.lock`。主要版本如下。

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

为核对实际发音，使用临时测试环境中的 faster-whisper small 在 CPU 上离线回读两个样本，语言自动检测为日语和中文。日语转写为「おはよう!今日は何をしようか?」，中文为「你好,今天也要加油哦!」。台词内容吻合，口音细节和角色适配度留给听者判断。回读模型位于 Hugging Face 缓存，仅用于此次验收。原始回读结果见 `logs/asr.json`。

| 直接推理样本 | 合成并写盘 | 音频时长 | RTF | MLX 峰值分配 |
|---|---:|---:|---:|---:|
| 日语，载入后的首句 | 4.03 秒 | 2.48 秒 | 1.62 | 4.40 GiB |
| 中文，同一进程后续句 | 0.90 秒 | 2.08 秒 | 0.43 | 4.44 GiB |

RTF 按耗时除以音频时长计算，低于 1 表示生成快于播放。表中排除了模型加载与磁盘校验时间，进程峰值 RSS 为 1.31 GiB。MLX 分配和 macOS RSS 是不同口径，不能相加。页面记录的是本地 API 请求墙钟耗时，包含排队，以及首次请求可能发生的校验和加载。

当前 8-bit 的 A–F 验收均通过。运行时 Transformers 会打印 Qwen3-TTS 配置类型提示，随后 tokenizer、模型和推理均成功。5-bit 已固定版本并建立校验清单，此次没有下载或对它执行推理。

### 首次提交后的复验

2026 年 12 月 1 日在 Apple M4 Pro 上复验提交 `30e8a79`，使用默认 8-bit 模型。

| 验收项 | 实测结果 |
|---|---|
| 直接生成 | 日语 3.04 秒，中文 1.92 秒。两份 WAV 均为 24 kHz、单声道、16-bit PCM，通过非静音检查。日语样本经 macOS `afplay` 播放完成。 |
| Chrome 端到端 | Chrome 158.0.8127.89 分别在已有试音历史的工作站和从该提交独立启动的空历史实例上通过。每次均生成两份候选，播放其中一份至结束，下载的 WAV 与服务端文件的 SHA-256 一致。刷新后两条新记录仍在，页面脚本错误为零。 |

## 许可证与使用范围

Qwen 原始模型及上述 MLX 量化模型卡标注 Apache-2.0，MLX-Audio 使用 MIT。两者允许商业使用。再分发模型或其修改版时，按 Apache-2.0 附带许可证、保留适用声明与 NOTICE，并标明修改；分发 MLX-Audio 副本或实质部分时保留其版权和 MIT 许可声明。[Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS) · [Apache-2.0 正文](https://www.apache.org/licenses/LICENSE-2.0) · [MLX-Audio MIT 正文](https://github.com/Neywa-Labs/mlx-audio/blob/main/LICENSE)

本工作站以文字设计原创音色。商业发布时单独核实台词、角色以及涉及的第三方声音权利。使用真人录音进行克隆须获得对应授权。
