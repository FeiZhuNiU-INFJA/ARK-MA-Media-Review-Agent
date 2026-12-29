<picture>
  <source media="(max-width: 600px)" srcset="docs/assets/review-cover-mobile.webp">
  <img src="docs/assets/review-cover.webp" width="100%" alt="通用多媒体评审 Agent：给出逐项结论，标明视频秒段、图片位置、录音区间或文本原句。">
</picture>

**提交作品和评审标准，得到逐项结论和证据。** 直接在 Coding Agent 里提交、取结果、继续追问，无需飞书 Bot。

[快速开始 ↓](#在-coding-agent-里试一次)　·　[如何评审](video-review-base/README-for-humans.md)　·　[接入手册](video-review-base/接入-for-agents.md)

## 在 Coding Agent 里试一次

**01　准备 Key**<br>
打开仓库，从 [`.env.example`](.env.example) 复制一份 `.env`，填写 `ARK_API_KEY`。使用已开通 Managed Agents 且有模型权限的火山方舟北京区项目。这个 Demo 的其他配置都可留空。

**02　复制到对话框**

```text
按 video-review-base/接入-for-agents.md，在我的方舟项目里创建评审 Agent。
检查 examples/demo-notice.txt 有没有写明时间、地点和报名方式。
写了就引用原句，没写就标「缺失」。把结论和会话 ID 给我。
```

**03　对照结果**

> **[读书会通知](examples/demo-notice.txt) · 预期评审**
>
> 时间　「活动时间：周五下午三点」<br>
> 地点　「活动地点：图书馆二楼」<br>
> 报名　**缺失**，原文未说明。

继续问：「在刚才的会话里，只发活动地点那一行。」换作品时，用同一个 Agent 新开会话即可。

## 按需配置

| 需要什么 | 怎么配 |
| :--- | :--- |
| **云端字幕识别等 MediaKit 服务** | 填 `MEDIAKIT_API_KEY`，按[接入手册](video-review-base/接入-for-agents.md)补配。 |
| **素材和产物存进自己的桶** | 按[私有 TOS 说明](private_tos.md)授权并填写桶名、前缀。 |
| **从飞书提交作品** | [机器人接入](video-review-base/飞书接入-for-agents.md) · [单聊使用说明](video-review-base/飞书评审-for-humans.md) |

首次使用遇到权限或环境问题？查看[首次运行指南](video-review-base/独立Demo-for-humans.md)。
