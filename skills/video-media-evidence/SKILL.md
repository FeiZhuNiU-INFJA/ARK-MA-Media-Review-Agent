---
name: video-media-evidence
description: 为图片、视频、音频和文本评审采集可追溯的证据，支持本地探测、截图、切片与沙箱内直接使用火山 AI MediaKit CLI。
---

文本用 read 读取，按段落或行号引用原文；图片用 read 查看，标注区域。独立音频先用 ffprobe 核对音轨、时长和采样率；需测量静音或电平时可用 ffmpeg 的 silencedetect 或 volumedetect，记录阈值和对应时间。音量数据不能证明说了什么；没有实际听辨或转写证据时不评价对白内容。

输入视频通常位于 `/mnt/session/uploads/`。先用 `ffprobe` 确认时长和流。按所需证据选择工具，不预设业务场景、评分项数量或工作流。把共享证据放在 `/tmp`，可下载的结果放在 `/mnt/session/outputs/`。图片需要用 `read` 实际查看；抽取不同秒点用 ffmpeg，保存可复核的秒段。

评动作、运镜、转场、节奏，短片直接看整片；长片选覆盖动作起止和转场前后的片段。按需用 `ffmpeg -ss "$start" -i "$input" -t "$duration" -map 0:v:0 -map '0:a:0?' -c:v libx264 -c:a aac "$clip"` 切片，不额外降帧，记录原片起点。每位评审在自己的线程通过视频消息或 `read` 读取 MP4，先返回基于视频的初判。路径不是视频；工具回包的 `video` 块与一组 `image` 块须区分，video 块也不保证模型按源帧率感知。不要预制全片拼图或把“可自行抽任意帧”作为初评任务。未决问题确实影响评分时，静态看一个清晰瞬间，动态先重看片段、必要时才查局部连续帧。共用同一份补证，记录原片时间、原因和是否解决；不能辨认就待核。业务直接要求闪帧、定点数人或字幕首现则可直接逐帧测量；查音画同步须同时核对音轨时间。

接到“视频初评”时，本轮只读量表和视频并回传；看不清就列出问题和秒段，不在这一轮自行使用下列工具。另收到主 Agent 明确的补证任务，或任务本身就是客观检测时，再按需调用工具。

AI MediaKit 属于本 Skill 的工具，不需调用宿主。使用环境预装的 `mediakit-cli`、`--cloud` 和真实视频路径。Vault 提供 `MEDIAKIT_API_KEY`；禁止打印变量、运行 `env`、写入配置文件或执行 `init`。在同一条 bash 命令中设置 `MEDIAKIT_SURFACE=skill`、`MEDIAKIT_RUNTIME=unknown`。先查看业务命令的 `--schema`；按需求选用：

- `mediakit-cli audio detect-voice-activity --cloud --video-url <路径>`：人声起止时间，不提供对白内容。
- `mediakit-cli video video-ocr --cloud --video-url <路径>`：画面硬字幕及时间戳；不会识别音轨上的对白。
- `mediakit-cli video asr-subtitles --cloud --video-url <路径>`：识别语音文字和时间戳。要比对文字或逐句对齐时使用，不把音轨转写视为画面字幕。
- `mediakit-cli shared query-task --cloud --task-id <实际返回的ID> --poll-complete`：读取终态。提交后把任务 ID 记入本会话，超时继续查原任务；避免重复提交。保存不含授权链接的结果到观测 JSON，供其他线程复用。

用业务输入定义容差、豁免和通过条件；不清楚时说出假设或待确认项。相同观测不要重复抽取。工具报错时记录阶段和简短原因，不把失败解释为“没发现问题”，不使用旧样片回执冒充本次结果。
