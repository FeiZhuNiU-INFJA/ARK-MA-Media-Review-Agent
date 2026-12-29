![通用多媒体评审：视频、图片、音频、文本](docs/assets/review-cover.webp)

# 通用多媒体评审 Agent

**给一份作品和评审标准，得到逐项结论和证据。** 视频或录音标出时间段，图片指出画面位置，文本引用原句。

## 在 Coding Agent 里试一次

1. 用 Coding Agent 打开仓库，把 [`.env.example`](.env.example) 复制为 `.env`，填入 `ARK_API_KEY`。使用已开通 Managed Agents 且有模型调用权限的火山方舟北京区项目。这个示例只需这一个 Key，无需飞书 Bot。
2. 把下面这段话发给 Coding Agent：

```text
按 video-review-base/接入-for-agents.md，在我的方舟项目里创建评审 Agent。
检查 examples/demo-notice.txt 有没有写明时间、地点和报名方式。
写了就引用原句，没写就标「缺失」。请给我结果和会话 ID。
```

**预期结果：** [通知](examples/demo-notice.txt)写了「活动时间：周五下午三点」和「活动地点：图书馆二楼」；报名方式缺失。

**继续追问：**「在刚才的会话里，只发活动地点那一行。」换作品时可以说：「用同一个 Agent 新开会话，按这份教师量表评审我的投篮视频，每项给分并标出对应秒段。」

## 按需配置

- **云端 MediaKit**：用到字幕识别等服务时，再填 `MEDIAKIT_API_KEY`，按[接入手册](video-review-base/接入-for-agents.md)补配。
- **私有 TOS**：需要把素材和产物存入自己的桶时，按[私有存储说明](private_tos.md)授权并填写桶名、前缀。
- **飞书**：想在聊天里提交作品，见[机器人接入](video-review-base/飞书接入-for-agents.md)和[单聊使用说明](video-review-base/飞书评审-for-humans.md)。

[首次使用指南](video-review-base/独立Demo-for-humans.md) · [Coding Agent 操作手册](video-review-base/接入-for-agents.md) · [评审方法](video-review-base/README-for-humans.md)
