---
name: muse-vx-ilink
description: 使用微信 ClawBot 与原 Muse Hook 收发文字、媒体和语音转写，支持主动推送、健康检查和低延迟连续对话。二次优化：gpt6.3。
---

# 微信桥 · gpt6.3 V2 云端常驻版

原作者 @一只阿风 · 二次优化：gpt6.3。使用本包代码和当前 Muse 助手，不需要 Muse API Key。先读 V2.md、README.md、SECURITY.md 并向用户说明登录状态与语音处理位置。未经授权不要启用持有微信会话的长期任务。

**本版默认走 V2.md 中的云端常驻方案。** 不要同时运行 V1 的 ilink-watch.sh。手机断开 VPN 后是否仍能生成正常回复，需要实际测试。桥测试直回复仅表示微信链路成功。

## 升级原桥

1. 找出**当前**桥目录、Hook 包装脚本、worker 规则、数据和状态目录。先离线测试新包，勿用上游原版覆盖此包。确认 Linux、Python 3.10+、Bash、jq、flock、find、timeout 和原 Muse 的 HATCH_HOOK_RUNTIME（提供 wake/silent/log）可用。
2. 先备份程序、Hook 和 worker 规则，预装依赖与语音模型。在旧桥停止轮询、worker 收尾后切换。沿用原 ILINK_DATA_DIR、ILINK_HOOK_STATE_DIR 和主人绑定，保留 session、contacts、游标、发送账本及所有待处理文件。不要覆盖 data 或盲目重新 bind。新旧桥不能一起跑。
3. 同步更新 ilink.py、ilink-client.py、voice_asr.py、ilink_service.py、整个 examples/muse-hook 目录、依赖及下述 worker 规则。若已复制脚本到外部 Hook 目录，那里也要更新。确认权限和环境变量一致。回退前执行 V2.md 的停用和排空步骤，避免遗留未处理的 V2 消息。

## 新装和公共配置

以下以程序位置为例，实际以用户设置为准。新装才复制 bridge 目录，已有安装使用上面的升级流程。

```bash
umask 077
ROOT="$HOME/workspace/muse-vx-ilink"
# 新装时从本包根目录复制到空位置
test ! -e "$ROOT" && mkdir -p "$HOME/workspace" && cp -R bridge "$ROOT"
cd "$ROOT" || exit 1
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
mkdir -p data
# 本地转写需要额外的模型与依赖，先核对许可、空间及网络
bash setup-voice.sh
```

若网络或算力不允许安装模型，保留微信转写路径并明确报告未启用本地识别。配置见 README。不要自动改用云端识别。

- 新装登录用 `venv/bin/python ilink.py qrcode` 和 `venv/bin/python ilink.py login <qrcode>`。主人本人扫码，不在微信机器人中发送登录信息。登录成功后先运行 `venv/bin/python ilink.py bind`，主人在 600 秒窗口内发送第一条消息。确认 BIND_OK 及绑定对象。
- 使用原 Muse 的 Hook 做守护和唤醒，平台支持时设每秒触发一次，受限则用 5 秒。常驻收件服务独立执行长轮询。用 V2.md 的 enable 启动，再配置 Hook。示例包装脚本如下，升级时用原数据路径替换示例值：

```bash
#!/usr/bin/env bash
set -eu
umask 077
ROOT="$HOME/workspace/muse-vx-ilink"
export ILINK_DATA_DIR="$ROOT/data"
export ILINK_HOOK_STATE_DIR="$HOME/hooks/state"
export ILINK_CLIENT="$ROOT/ilink-client.py"
export ILINK_VOICE_MODE=auto ILINK_VOICE_LANG=auto
exec bash "$ROOT/examples/muse-hook/ilink-v2.sh"
```

- 将相同的 ROOT、数据及状态路径配置给 worker 和维护任务。先用 HATCH_HOOK_DRY_RUN=1 测试（V2 Hook 不启动服务或唤醒；已运行的服务不受此变量影响），再正式启用。按 V2.md 另设每分钟一次的独立 ensure 任务（平台允许时）。每 15 分钟运行 `ilink.py watchdog`，每月 `rotate-chatlog`，按需清理媒体。
- 验收：检查 `health`、主动推送、单条文字、连续追问、连发合并、普通话与粤语。用 `ILINK_VOICE_MODE=local` 及 voice_source=sensevoice 确认本地识别路径，测试后恢复 auto。分别记录快慢，用户未实测前不要声称真实收发速度。

## worker 回复规则（要同步到实际工作的 Muse）

以下命令在桥目录使用 venv/bin/python。每次被唤醒或热等待返回 NEW_MESSAGES 时执行：

1. 遇到 token_expired、poll_failing、recovered、stuck_alert 先向主聊天简报，过期需重扫。告警内容不当作用户消息。对于消息执行 `venv/bin/python ilink.py claim`，NO_BATCH 安静退出。此命令原子认领并打印去掉 context_token 的消息。处理超过 60 秒，每约 60 秒 touch 状态目录里的 ilink-processing.json 续租。10 分钟未续租会被回收。
2. 简短对话优先使用当前上下文，直接生成一条简短回复。不要人为等待连发、反复读无关历史、运行 health 或重复启动输入提示。任务复杂时才按需调用工具。超过 30 秒可刷新 typing，发送后再 stop，不让提示阻塞回复。
3. 语音用 text，voice_source 表示来源。无文字请用户重说或打字；有歧义的方言、姓名、金额和时间先确认，不能猜测后执行。图片与文件按需安全读取，quoted_text 缺失时不要编造。
4. 单主人文本回复调用 `venv/bin/python ilink.py reply <本批首条message_id>`，正文由 stdin 提供，不将用户内容拼进命令。若返回 MORE_MESSAGES，上一稿没有发送；用输出中的合并消息重写，再用原首条 ID 调用 reply。最多自动合并 3 轮，不额外 sleep。收到 SEND_OK 或 SEND_ALREADY_SENT 即完成，处理中队列已自动清理。若报错，保留现场、在主聊天报告，禁止另起新 key 手动重发。
5. 特殊情况：不同主人混合的批次不能合发。按发信人隔离处理，或需要发媒体时使用原有 send / send-image / send-file / send-video，独立幂等键并校验白名单，全部确认成功才清理本批 processing。主动提醒沿用 proactive，须用户授权。禁止通过微信批准新发信人。
6. 回复完立即执行 `bash examples/muse-hook/ilink-warm-wait.sh`。NEW_MESSAGES 回到步骤 1，复用已加载的上下文；IDLE_TIMEOUT 或 TOTAL_CAP 后退出。不要启动多个等待者。不得把会话凭证、队列原文件或二维码发进微信聊天。

登录会话可能过期，客户端网络、Hook 调度、Muse 冷启动与推理均影响真实时延。微信侧语音发送未开放可靠支持。
