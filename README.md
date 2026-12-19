# muse-vx-ilink · V2 云端常驻、低延迟与语音版

**[简体中文](README.md) | [English](README.en.md)**

原作者：抖音 @一只阿风 · [上游 30110b9](https://github.com/Afeng-ovo/muse-vx-ilink/tree/30110b91bd73ded06bd5bb98a5e1d6651105484f)
**二次优化：gpt6.3** · 保留原 MIT 许可。

微信 ClawBot ↔ iLink 长轮询 ↔ Muse Hook ↔ 原来的 Muse 助手。需要微信已开通 ClawBot。

**V2 安装请先看 [V2.md](V2.md)**。新增独立常驻收件和断线恢复；绑定者单独发送「桥测试」可直接验证连接。原有聊天由 Muse 云端 worker 回复，仍依赖 Muse 的 Hook 调度。下文的历史测试数据只针对 V1。

## 没装过原版

把这句话发给你的 Muse：

```
帮我用muse-vx-ilink-jin-gpt把微信接入你，github仓库链接：https://github.com/Jin-ovo-arch/muse-vx-ilink-jin-gpt
```

剩下的 Muse 全包：装依赖、出二维码、绑定、起常驻监听、验证。你只做两件事：**扫码**，然后**给机器人发首条消息**完成绑定。前提：微信已开通 ClawBot（微信「我 → 设置 → 插件 → 微信 ClawBot」能看到入口）。

## 已经装过原版

在本仓库文件列表里点开 `muse-vx-ilink-jin-gpt.zip` 下载，把**整个压缩包**交给原来运行微信桥的 Muse，附上下面的话。只发原作者链接会装回旧版。

> 请用附件里的「gpt6.3」版升级现有微信桥。先读 V2.md、SECURITY.md 和 SKILL.md，按 V2.md 启用常驻服务，保留原 Hook 与 Muse 助手。备份原程序和配置，保留 data、主人绑定、游标和队列，先离线验证，旧桥停止收发后再切换。更新 worker 回复契约和热等待脚本，启用本地普通话、粤语识别。检查模型能否装入当前环境，不能安装就明确说明。不要把凭证发到聊天。请分别验证文字、连发、语音、定时提醒，记录实际耗时，失败时回退。

安装和回滚步骤见 [SKILL.md](SKILL.md)，权限、网络和模型来源见 [SECURITY.md](SECURITY.md)。

## 优化了收发延迟

- 原来的“正在输入”需要等待票据和网络请求。现在异步发起，最多 3 秒，不占 Hook 的输出或锁。可用 `ILINK_TYPING=0` 关闭。
- 热待机由每 5 秒检查改为默认 0.2 秒，心跳每 2 秒写一次。空闲 180 秒或累计 1800 秒后退出，保留原有环境变量。此处只检查本地文件，不增加微信轮询频率。
- 安装时尽量把 Hook 调度间隔设为 1 秒（平台允许时）。长轮询收到消息立即返回；互斥锁避免并发轮询。若平台最低 5 秒，沿用 5 秒。
- 新增 `claim` 和 `reply`。认领时隐藏上下文凭证，回复时自动检查同一发信人的后续消息、复用幂等键、成功后清理处理队列。简短问题无需为凑齐连发消息固定等待。原 `send`、`proactive` 保留。
- 普通回复的单次网络超时从 40 秒调到 12 秒，网络异常后重试前等待从 5 秒调到 0.35 秒，沿用相同 client_id。HTTP 错误和应用明确拒绝不自动重试。网络特别慢时更早报错。
- 补齐原版联系人读写和回滚辅助函数，修正虚拟环境软链接误判。联系人增量合并，避免并发输入提示覆盖新会话。

### 可复现的本机结果

| 模拟条件（各跑一次） | 上游 Hook | 优化版 |
|---|---:|---:|
| 立即返回模拟消息，输入提示耗时 2 秒，从启动到唤醒 | 2.191 秒 | 0.175 秒 |
| 热待机标记写入约 50 毫秒后投递，直到发现队列 | 4.982 秒 | 0.147 秒 |

两行是不同场景，不能相加。没有连接真实微信或 Muse。模型生成、平台调度和网络仍可能占主要时间。可在根目录运行：

```bash
python3 -m unittest discover -s tests -v
python3 tests/benchmark.py
# 对照测试可在命令末尾加原版 examples/muse-hook 的路径
```

`reply` 的 stderr 会给出 `before_send_ms`（getupdates 返回至开始发送，含转写、排队、Muse 处理）和 `send_ms`（发送调用，含重试和记账）。不含用户发送到 getupdates 返回、微信客户端收到回显的时间。登录凭证和聊天内容不要贴出来。

## 语音与方言

默认直接采用微信已有文字，不再为它下载音频。没有文字时尝试下载并本地识别。若微信把方言转错，可设置 `ILINK_VOICE_MODE=local` 强制优先本地识别；失败时仍保留微信文字。全程不调用第三方转写 API。

在安装后的桥目录、有原版 venv 时，先看 [模型许可证](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/blob/main/LICENSE)，再运行：

```bash
bash setup-voice.sh
```

- 仅安装时需要访问 Python 包源、Hugging Face 与其模型文件存储。模型约 229 MiB。默认位置是桥目录下的 `models/sensevoice/`。网络受限可在可访问的环境下载[同一模型](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/tree/main)中的 `model.int8.onnx` 和 `tokens.txt`，放到该目录再运行脚本校验。若自定义 `ILINK_VOICE_MODEL`，安装和运行时都要用同一绝对路径。
- Python 3.10+，已在 Linux x86_64 / Python 3.12 验证。pilk 可能需编译器和 Python 开发头文件。系统缺 clang 但有 gcc 时可用 `CC=gcc LDSHARED="gcc -shared" bash setup-voice.sh`。
- `ILINK_VOICE_MODE=auto` 默认；`local` 本地优先；`off` 禁用本地 ASR。只说粤语可配 `ILINK_VOICE_LANG=yue`，中粤混用建议保留 `auto`。这些变量须在 Hook 里导出。
- 重点支持普通话、粤语。其余地方话无准确率保证。本地接收微信 SILK 或单声道 16kHz、16 位 PCM WAV，最多 4 MiB、90 秒。每次推理超时 15 秒，一批消息共用 25 秒的转写预算。缺少模型或转写失败会保留可用音频和错误标记。语音回复仍以文字发送。
- 可在源码根目录使用 `ILINK_VOICE_MODEL="$PWD/bridge/models/sensevoice" bridge/venv/bin/python tests/check_voice.py /path/to/test_wavs` 复测。测试音频为上述模型仓库 test_wavs 下的 zh.wav 和 yue.wav。测试会编码成腾讯 SILK、模拟加密媒体下载并执行实际转写。两段约 5 秒音频在测试机分别耗时约 3.1 和 3.3 秒，包含冷启动。识别有同音字误差，重要事项需确认。
