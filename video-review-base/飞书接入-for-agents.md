# 接入通用评审飞书 Bot

> 长连接服务使用专属飞书应用的 Bot 身份；上传与评审复用 `pilot.py run` 的逻辑和 `pilot-state.json` 指向的已发布版本，不需要重新部署 MA。

1. 在目标租户创建企业自建应用（也可通过 `lark-cli config init --new --brand feishu --name media-review-bot` 注册），名称建议「通用多媒体评审助手」，启用机器人。把该应用的 App ID、App Secret 注入运行进程的 `FEISHU_APP_ID`、`FEISHU_APP_SECRET`；不要把 Secret 发在聊天里。CLI 的命名 profile 不会自动设置这两个环境变量。
2. 配置应用身份权限 `im:message.p2p_msg:readonly`（单聊接收）、`im:message:send_as_bot`（回复）、`im:message:update`（更新卡片）、`im:message` 和 `im:resource`（消息资源下载及文件上传）。本实现用普通消息卡片更新，无需 CardKit 流式卡片权限。
3. 在运行主机配置 `ARK_API_KEY`，要求能读取当前 Agent 和环境、上传文件、创建会话和读取事件。运行时无需 MediaKit Key。state 同时记录 Vault 和凭证 ID 时，新会话自动挂载该 Vault；否则不挂载。安装并启动一个实例（从仓库根目录执行）：

   ```bash
   python3 -m venv .venv
   .venv/bin/python -m pip install -r video-review-base/requirements-bot.txt
   # 若使用本机可信的 .env，在启动前执行：set -a; . ./.env; set +a
   .venv/bin/python video-review-base/feishu_bot.py
   ```

4. 飞书开发者后台「事件与回调」选择长连接、订阅 `im.message.receive_v1`，发布版本，将测试用户加入可用范围。若控制台要求先建立连接，保持第 3 步进程运行再保存。正式使用需保持进程常驻；本机状态默认在 `~/.local/state/media-review`，已有部署可在本地 state 的 `bot_state_dir` 中保留原目录；`REVIEW_BOT_DIR` 可覆盖此设置。该目录只供此机器人单实例使用。
5. 要在打开单聊时自动欢迎，再订阅「用户进入与机器人的会话」`im.chat.access_event.bot_p2p_chat_entered_v1` 并发布；每个单聊只自动欢迎一次。未订阅时，主聊天发「你好」或「帮助」也会显示引导卡。
6. 用真实用户在同一单聊发 `新建任务：作业 A`、`新建任务：作业 B`，分别打开两条消息的话题回复、上传不同素材和要求。验收两个话题分别收到回执、进度卡、最终正文和长文附件。用卡片里的会话 ID 执行 `python3 video-review-base/pilot.py result --session <ID>` 对照主线程。只连上 WebSocket 还不能证明话题投递成功。

素材和量表仅在提交时下载至临时目录；SQLite 保存待评文件引用、消息去重 ID、运行中会话和卡片 ID。每 5 秒查询 MA（异常时延长至最多 60 秒）。已记录会话 ID 的任务在服务重启后继续更新。若在提交结果尚未记入本地时进程退出，机器人提示人工核对，不自动重新提交。只转交主线程文本；不会把沙箱里的其他文件自动发送给用户。

**私有 TOS 是飞书入口的固定上传路径。** 本机的 `video-review-base/pilot-state.json`（不进 Git）须包含实际部署标识，并设置 `review_tos.bucket` 为已授权桶、`review_tos.prefix` 为业务前缀。每次提交用 `ARK_API_KEY` 调 Files API，显式指定 `tos[bucket]` 和 `tos[prefix]`，素材与量表写入 `<业务前缀>/inputs/<本次提交 UUID>/`。回读 `active` 文件的桶和对象键符合预期后，才按 `file_id` 挂入会话。同时用 Session 级 `environment.config.tos` 指定产物桶，不修改线上 Environment。上传或校验失败不会退回默认存储。此路径依赖方舟项目对桶的授权，不需要 Bot 持有 TOS AK/SK。

本地回归：`.venv/bin/python -m unittest discover -s video-review-base -p 'test_*.py'`。

方舟 Files API 上传（`POST files`）的请求超时为 300 秒。查询文件状态、创建会话等其他方舟请求仍为 60 秒。

提交排障：在网关标准错误日志中找到 `stage=route command=continue`（实际字段间还有 `topic`；可搜索 `command=continue`），再按同一 `trace=` 查看全过程。`existing_job` 表示这条消息命中已有任务；`submit_queued` 表示发起新提交。`download` 区分素材和量表，`upload`、`file_ready`、`storage_check` 分别表示上传、等待方舟处理和私有存储校验；`session_created` 后有会话 ID，`session_send` 是向该会话发送评审要求。`state=start` 暂无对应结束表示尚未观察到该步骤返回，不代表一定失败。`state=failed` 给出异常类型，方舟非成功响应另记 HTTP 状态和服务错误码。日志变更需重启 Bot 网关才生效。

群聊沿用 `im.message.receive_v1`。应用须在群内，租户已发布的权限须覆盖群成员 @（`im:message.group_at_msg:readonly`）及无 @ 的群消息（`im:message.group_msg`）。群外层不处理普通文件。遇到 @ 时按 `parent_id`、其次 `root_id` 回读指定原消息，校验同群，附件下载使用原消息 ID；不扫描群历史猜测“上一条”。无现成话题时在 @ 消息下开话题，有话题则绑定原根消息。话题按群和话题标识路由，不限制发言人；运行中和结束后采用与单聊相同的状态回复。

**输入与完成判定：** 创建会话时按 `file_id` 挂载一份图片、视频、音频或文本素材和一份可选量表。实时收件和话题历史都按文件名识别量表（如 `教师量表.md` 或 `rules.txt`）；普通 TXT/MD 按待评正文处理。首条 `user.message` 只发文本，保留用户要求并给出素材绝对路径；有量表时也给出其路径并要求先读取。消息不再附图片或视频。`end_turn` 只表示本轮结束。Bot 根据主 Agent 正文末行的交付状态显示「评审完成」或「评审未完成」，缺少状态时只显示「Agent 已回复」。这是 Agent 的交付声明，不是独立评分验收。

消息表情使用应用身份的 `im:message.reactions:write_only`（或该接口接受的 `im:message`）。网关保存 Bot 自己添加的 reaction_id，仅撤回对应记录；清理失败时每分钟重试，重启后恢复。表情失败不阻断评审。

展示链路：网关订阅 MA 主线程 SSE `event_deltas=agent.message`，合并文本片段，每约 2 秒至多更新同一张卡一次；不转发 thinking、工具参数或子评审正文。断流会重连，仍以约 5 秒轮询的持久事件确认状态和最终报告。Bot 继续走普通卡片更新接口，无新增 CardKit 权限。完成时另发飞书原生 Markdown 图文（长文另附文件），按会话和交付项记录回执，恢复任务时跳过已发送项。
