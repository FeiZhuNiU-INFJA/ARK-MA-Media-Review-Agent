# 在 Coding Agent 里做第一次评审

> **你在 IDE 里下指令，Coding Agent 帮你调用方舟；评审在你自己的 MA session 中运行。第一次建 Agent，之后每份新作业开一个 session，追问沿用原 session。**

1. 用能读仓库、运行 Python、访问网络的 Coding Agent 打开项目。从根目录复制 `.env.example` 为 `.env`（已有就保留），在编辑器里填自己的 Key。不要把 Key 发到聊天里。
2. 这个客户端对接**火山方舟北京区**。项目需已开通 Managed Agents、有额度，并允许创建环境、构建、Skill、Agent、会话和上传文件，以及调用默认模型 `doubao-seed-2-1-pro-260915`。真实运行使用你项目的云资源。
3. 附上自己的作品和评审标准，告诉 Coding Agent：「读 video-review-base/接入-for-agents.md，在我的项目创建这个 Agent，按我提供的标准评审这份作品，等到本轮结束，把结论和 session ID 给我。」第一次要等环境构建。
4. 看到结果后说：「在刚才那个 session 里，指出第一项结论的具体依据。」要换作品，则说：「新开一个 session，评审我提供的视频，标准是……」。换一个 IDE 对话时，把上次的 session ID 给它即可。

| 配置 | 什么时候填 |
|---|---|
| `ARK_API_KEY` | 必填。Coding Agent 用它调用你自己的方舟项目。 |
| `MEDIAKIT_API_KEY` | 普通文本评审可留空。需要云端 MediaKit 能力时填好，再让 Coding Agent 用原 state 执行 setup，为新 session 挂载 Vault。 |
| `REVIEW_TOS_BUCKET`、`REVIEW_TOS_PREFIX` | 平台默认存储可接受时都留空。要求素材、量表及产物进自己的桶时，两项都填，例如前缀 `reviews/demo/`。先给方舟项目授权同账号、同地域的桶，无需填 TOS AK/SK。[授权和验收](../private_tos.md) |

验收第一轮：按回答中的原片秒段、画面位置或原文引用核对第一项结论。追问应在**同一会话 ID** 下返回新的回答。如果还在运行、没有本轮正文或只返回失败原因，就还没有拿到评审结果。
