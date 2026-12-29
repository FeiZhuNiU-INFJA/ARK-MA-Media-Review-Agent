# 独立 MA 调用说明

> **Coding Agent 负责调用 CLI、记录 ID、回读本轮结果；云端 MA 负责实际评审。全程无需飞书、生产 state、案例私有目录或文档子模块。**

首次对话按下列顺序执行。从仓库根目录开始，确认用户使用火山方舟北京区；其他平台不能直接套用。不要打印环境变量、读取并展示密钥或覆盖已有 `.env`。

1. 准备 Python 3 环境并执行 `python3 -m pip install -r requirements.txt`。若需本地配置且还没有 `.env`，用 `cp -n .env.example .env` 建模板，让用户自行填值。每次 CLI 调用都会读取它，已有进程变量优先。常规 Demo 只需有权限的 `ARK_API_KEY`；需要云端 MediaKit 时才填它的 Key。
2. 简单说明存储选择：默认使用平台存储；如有私桶要求，先按[私有 TOS 说明](../private_tos.md)完成授权并填写 `REVIEW_TOS_BUCKET` 和 `REVIEW_TOS_PREFIX`。独立 CLI 的 `run` 会按这两项显式指定输入、量表和本会话产物的位置；私桶配置不完整或校验失败就停止，不回退。这里不挂载工作目录。
3. 执行 `python3 video-review-base/pilot.py setup`。首次创建独立资源；再次执行复用仓库根目录的 `.demo-state.json`，不要删除或提交它。查看输出的 builds：building 时稍候用同一 state 再执行 setup，succeeded 后继续；失败则查看本次构建错误，勿反复新建资源。默认用北京区 4x 云环境及 `doubao-seed-2-1-pro-260915`。
4. 执行下面的首轮。记录输出的真实 session ID；等待期间只查 result，不重复 run。若 run 已打印 ID 后报发送错误，先查该 ID 确认是否已收到首条请求，勿盲目重发。

```bash
python3 video-review-base/pilot.py run --text examples/demo-notice.txt --instruction '核对通知是否写明时间、地点和报名方式，逐项引用原文；没写的标缺失。'
```

5. 执行 `python3 video-review-base/pilot.py result --session <实际ID>`。running 或尚无本轮回复时稍后重查；结合 status、stop_reason 和本轮 latest_main_message 判断。idle + end_turn 且有实际结论才向用户交付；异常停止、缺材料或失败说明如实转述。给用户 ID 和正文，保留 ID 供后续追问。
6. 针对同一素材的下一问，等本轮结束后执行 `python3 video-review-base/pilot.py reply --session <同一ID> --message '请引用原句说明地点在哪里。'`，再重复第 5 步取新回答。reply 返回 ID 表示已提交，不是回答；新素材或独立作业才重新 run。

以下为自备媒体、量表或已有独立测试资源的用法。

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
