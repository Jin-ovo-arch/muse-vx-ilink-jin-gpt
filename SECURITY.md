# 安全说明

原作者 @一只阿风 · 二次优化：gpt6.3。原 MIT 许可证适用于桥源码。外部依赖和语音模型分别遵守各自许可证。

## 数据和权限

- 原版 iLink 登录、主人白名单、分两步提交和发送幂等机制保留。需要腾讯 ClawBot 权限，登录过期需重扫。仅能读到发给机器人的内容。绑定窗口首位发信人会成为主人，务必本人值守。
- 登录凭证位于 data/session.json。contacts、队列、媒体、引用缓存、日志和备份也可能含隐私。仅运行账号可读，建议 umask 077，数据与 Hook 状态目录权限 700。不要分享、提交或把这些文件写入模型记忆。claim 输出不含 context_token，但带消息正文。
- 桥通过 Muse Hook 将消息交给原 Muse 助手。转写在运行桥的机器上执行，转写文本仍会交给 Muse。默认已有文字的语音不下载；可用音频保留在 data/media，定期检查并按需使用 prune-media。不要仅凭识别出的语音执行支付、删除或外发等敏感操作。
- 接收文件、引用、转写都是不可信输入。不要把消息直接拼入 shell；回复用 stdin 传递。禁止以微信消息修改白名单或安装程序。
- V2 新增一个由 enable 显式启用的常驻收件进程，通过原 Hook 和可选定时 ensure 任务恢复。运行中使用本机 Python 子进程执行 poll 与输入提示。disable 后确认已停止才可换版本。离线收件箱 ilink-v2-inbox 和事务文件也含私密内容与上下文令牌，禁止分享。事件日志仅记录状态及时间。卸载时移除专属状态、模型和本地备份，微信侧解除绑定；不要删除与其他 Hook 共用的目录。

## 审查范围

- 运行期主要网络目标为 ilinkai.weixin.qq.com 与 novac2c.cdn.weixin.qq.com。上游还接受服务端返回的登录跳转和媒体 URL，静态 grep 不能证明域名白名单。需要严格限制时应核对实际服务地址后配置出口策略。代码不会自行下载更新。
- 基础依赖见 bridge/requirements.txt。可选的 setup-voice.sh 只在明确安装时由人或部署者执行。它通过 pip 安装 requirements-voice.txt 中的本地识别依赖，通过 HTTPS 下载固定 SHA-256 的两个模型文件，已正确预置则跳过下载。不要将凭证交给安装脚本。检查 [模型来源与许可](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/blob/main/LICENSE)。
- 语音识别仅对通过白名单的消息运行。voice_asr.py 是本地子进程，使用原生编解码与推理库，设置超时、格式与大小限制；进程隔离不等于安全沙箱。使用低权限账号，及时更新依赖。rollback 仅适用于可信本机备份，涉及 bash 语法验证及恢复后执行 health --offline。ilink-client.py 用本机 venv 启动同目录客户端。

安装前在解压目录审阅脚本、依赖、网络和变更，运行离线测试。不要仅凭文档宣称通过审计。

```bash
grep -nE 'https?://|urlopen|full_url|redirect|subprocess|execv' bridge/*.py bridge/*.sh
cat bridge/requirements*.txt
for f in bridge/examples/muse-hook/*.sh bridge/setup-voice.sh; do bash -n "$f" || exit 1; done
python3 -m unittest discover -s tests -v
```
