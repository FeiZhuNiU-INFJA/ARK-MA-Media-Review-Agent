# 独立 MA 调用说明

从仓库根目录运行，Python 3 + requests。调用 MA 的客户端需要 `ARK_API_KEY`。`MEDIAKIT_API_KEY` 可选：未设置时跳过 MediaKit 凭证配置；以后可设置该变量并用同一 state 重跑 setup 补配。已记录的凭证会复用，不会因重跑而覆盖。运行时无需原始 Key。不要将 `.env` 作为上传文件。

1. 首次在测试工作空间执行 `python3 video-review-base/pilot.py setup --state /安全目录/state.json`。状态文件仅保存资源标识，保留并复用；所有远端资源均是独立试点资源。若使用已配置资源，直接复用相应 state 文件。查看环境构建历史，等待 `succeeded`。构建脚本只装工具，不处理任何凭据。
2. 教师量表：`python3 video-review-base/pilot.py run --state /安全目录/state.json --video 学生作品.mp4 --rules 评估要求.md`。无需工作台、SQLite、预先生成的任务单、参考成绩或宿主回调服务。
3. 需要云端 MediaKit 的检查：`python3 video-review-base/pilot.py run --state /安全目录/state.json --video cases/02-drama/input/video.mp4 --rules cases/02-drama/input/rules.md`。state 同时记录 Vault 和凭证 ID 时，新会话自动挂载 Vault；只有空 Vault 时不会挂载。
4. 简单规则可改为 `--instruction '你的业务评审要求'`；已上传的场景 Skill 可改为 `--scene-skill skill-ID@1`。场景 skill 需要事先由有权限的调用方上传；不要把普通 Markdown 上传文件当作已注册 Skill。
5. 记录返回的 `sesn-...`，执行 `python3 video-review-base/pilot.py result --session sesn-...` 读主线程最新消息和停止原因。初始 idle、等待子线程、工具失败、证据不足均不等于业务已通过。可用 MA 文件 API 按会话范围读取产物，必要时归档并校验。

`--image`（JPG/PNG/WebP）、`--video`（MP4）、`--audio`（MP3/WAV/M4A/OGG/OPUS/FLAC）、`--text`（TXT/MD）四选一。例如 `--text 讲稿.txt --rules 评分标准.md` 或 `--audio 录音.wav --instruction "检查静音段"`。量表只通过 `--rules` 指定，文件名不限。指定的素材在创建会话时通过 `resources` 挂载。首条 `user.message` 只有文本：评审要求、素材绝对路径，以及可选的量表路径，不附视频或图片。只审某段时可挂载对应 MP4，并在指令里注明原片起点。挂载成功不代表评审已经读取素材。`--local-system` 只替换系统指令，不会更新远端 Skill。

验收动态初评时，读取每个评审自己的 `GET /sessions/{sid}/threads/{tid}/events`，按 `tool_use_id` 将 `read(原片或片段.mp4)` 与 `agent.tool_result` 匹配，核对 `is_error=false`、`content` 含 `video`，再检查实际回传的分项、秒段与不可判项。若直接投递视频则检查该线程收到的消息内容块。不能用主线程的 `user.message`、MP4 挂载路径或评审自述替代上述回读。另查派评前是否生成整段拼图、各评审第一票前是否各自抽帧、补证是否写明影响维度和秒段。

正式环境建议锁定 CLI release、校验摘要和基础镜像；自定义构建脚本依赖可达的软件源。平台预构建需要支持快照的网络策略，这与 Vault 凭据替换的主机白名单是两类配置。不要为修复下载失败而放宽凭据可用主机。

**验证本地方法论：** 已有 state 会固定引用远端 Agent 版本，重跑 `setup` 不会更新它。在 `run` 命令加 `--local-system`，仅本次 Session 使用同目录 `system.md`，不发布版本。例如 `python3 video-review-base/pilot.py run --state video-review-base/pilot-state.json --local-system --image 作品.png --rules 评分标准.md`。图片支持 JPEG、PNG、WebP；视频用 `--video 作品.mp4`。调用方无需指定评审角色。验收时按实际线程回传核对两份独立初评；一个主线程写出两个名字不算。缺票、关键事实冲突未解决或仲裁没回来时，不能当作已完成评分。
