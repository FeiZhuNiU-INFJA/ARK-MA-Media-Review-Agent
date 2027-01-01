<picture>
  <source media="(max-width: 600px)" srcset="docs/assets/review-cover-mobile.webp">
  <img src="docs/assets/review-cover.webp" width="100%" alt="通用多媒体评审 Agent：给出逐项结论，标明视频秒段、图片位置、录音区间或文本原句。">
</picture>

**提交作品和评审标准，得到逐项结论和证据。** 直接在 Coding Agent 里提交、取结果、继续追问，无需飞书 Bot。

<video controls playsinline width="100%" poster="docs/assets/case-reel-preview.webp" src="docs/assets/case-reel.mp4">
  <a href="docs/assets/case-reel.mp4">播放产品短片</a>
</video>

## 在 Coding Agent 里试一次

**01　准备 Key**<br>
打开仓库，从 [`.env.example`](.env.example) 复制一份 `.env`，填写 `ARK_API_KEY`。使用已开通 Managed Agents 且有模型权限的火山方舟北京区项目。这个 Demo 的其他配置都可留空。

**02　附上自己的文件和评审要求，复制到对话框**

```text
按 video-review-base/接入-for-agents.md，在我的方舟项目里创建评审 Agent。
用我附上的文件和标准做一次评审。逐项给出结论和原件依据，把会话 ID 给我。
```

**03　对照结果**

按回答里的秒段、画面位置或引文核对原件。继续问：「在刚才的会话里，指出第一项结论的具体依据。」

## 按需配置

| 需要什么 | 怎么配 |
| :--- | :--- |
| **云端字幕识别等 MediaKit 服务** | 填 `MEDIAKIT_API_KEY`，按[接入手册](video-review-base/接入-for-agents.md)补配。 |
| **素材和产物存进自己的桶** | 按[私有 TOS 说明](private_tos.md)授权并填写桶名、前缀。 |
| **从飞书提交作品** | [机器人接入](video-review-base/飞书接入-for-agents.md) · [单聊使用说明](video-review-base/飞书评审-for-humans.md) |

首次使用遇到权限或环境问题？查看[首次运行指南](video-review-base/独立Demo-for-humans.md)。
