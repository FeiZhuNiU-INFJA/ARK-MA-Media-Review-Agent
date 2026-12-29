# 通用视频评审 Agent

> 一个 MA 主 Agent，三个视频测试案例。业务方给图片、视频、音频或文本文件和评审标准，主 Agent 自行取证、组织独立盲评、处理争议并交付结论。见[评审方法与适用范围](video-review-base/README-for-humans.md)。

飞书入口：[单聊使用说明](video-review-base/飞书评审-for-humans.md) · [机器人配置、启动与验收](video-review-base/飞书接入-for-agents.md)。

测试部署（v7）默认挂载 `video-media-evidence` v3。视频主观项先独立看片交初评，再按争议补证。有序评分默认相差两档及以上才因档差复核；业务处置冲突或关键证据不足仍单独处理。使用本机部署 state 正常 `run` 即生效，无需 `--local-system`。主 Agent、两位初评和仲裁评审均使用 `doubao-seed-2-1-pro-260915`，上下文窗口为 1,048,576 tokens，Agent 在 786,432 tokens（75%）触发自动压缩。这个阈值是显式 token 数；更换模型时应重新计算。篮球和课堂测试不需要 Vault；短剧用例通过 Session 挂载 Vault 调用 MediaKit CLI。

| 案例与本地测试说明 | 场景输入 | 要核对什么 | 当前证据 |
|---|---|---|---|
| 01 视频作业评分 | 学生原片 + 教师原始量表 | 四维分数、原片秒段、复核依据 | 已有真实 MA 会话 |
| 02 短剧字幕质检 | 有声合成片 + 字幕规则 | 时间错位与文字错配能否分别查出 | 已有真实 MA 和 MediaKit 终态 |
| 03 课堂巡检 | 9 分 59.63 秒课堂实录 + 计数标准 | 按帧计人数、按连续区间计走动 | 已有本片 MA 结果；独立计数失败，待人工复核 |

**从仓库根目录开始。** 需要 Python 3、`requests` 和有权访问当前测试资源的 `ARK_API_KEY`。若沿用本仓库本地 `.env`，可以在自己的终端执行以下命令（文件需为可信 shell 变量定义）：

```bash
python3 -m pip install -r requirements.txt
set -a; . ./.env; set +a
python3 video-review-base/test_pilot.py
```

本地测试只验证请求结构，不消耗 MA 额度。按[接入说明](video-review-base/接入-for-agents.md)提供本地素材并执行 `run`才会创建云端会话。命令打印 `sesn-...` 后，用同一个 ID 查询：

```bash
python3 video-review-base/pilot.py result --session <实际会话ID>
```

`running` 时稍后重查；即使是 `idle`，也要看到主线程最终结论及可核对的证据，不能把空回复或失败说明当成通过。`verification/` 是人看的验收对照，不要上传给 Agent。

**目录导航**

- [video-review-base/](video-review-base/)：最新 [System Prompt](video-review-base/system.md)、[环境预装脚本](video-review-base/environment/build.sh)、独立客户端。实际部署的资源 ID 仅保存在本机。[架构说明（给人）](video-review-base/README-for-humans.md) · [接入操作（给 Agent）](video-review-base/接入-for-agents.md)。复用当前资源无需执行 `setup`。
- [skills/video-media-evidence/](skills/video-media-evidence/SKILL.md)：唯一常驻的媒体取证 Skill。场景规则放在案例中。
- `cases/`（本地目录，不进 Git）：每个案例的 `input/` 放可提交材料，`verification/` 放验收材料。
- `ARK_DOCS/`：已有官方文档子模块，只供查阅，不是运行依赖。密钥只放本机环境或 MA Vault。
