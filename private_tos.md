# 火山方舟 Managed Agents 如何接入私有 TOS

> **只想把报告、图片等最终产物存进自己的桶，配置 `config.tos` 即可。只有 Agent 还需要直接读写桶里的工作文件时，才需要挂载 TOS 目录。** 两种方式都不需要把 TOS 密钥交给 Agent。

以下示例使用火山方舟北京区的内置云沙箱。「控制端」指调用方舟 API 创建会话的程序。

| 你想做什么 | 谁来配置 | Agent 在哪里读写 |
|---|---|---|
| 把最终产物交付到自己的桶 | 接入人在 Environment 设置产物桶，或由控制端为单次 Session 指定产物桶 | 写入 `/mnt/session/outputs/`，平台登记到 Files |
| 让 Agent 读写桶里的工作文件 | 控制端在创建 Session 时挂载指定的 TOS 目录 | 读写 `/mnt/session/storage/`，文件与该前缀下的对象一一对应 |
| 让 Agent 读取已上传的附件 | 控制端把 Files 返回的 `file_id` 作为 Session 资源传入 | 从 `/mnt/session/uploads/` 只读访问。仅把文件放进桶不会自动生成附件 |

## 1. 准备桶和权限

选择与方舟项目同账号、同地域的私有桶，在项目中完成「用户对象存储（TOS）授权」。记下桶名和用于存放产物的前缀。下文用 `<bucket>` 代表你的桶，`project-files/` 是示例前缀，请换成自己的值。前缀不以 `/` 开头。

控制端用有权访问目标方舟项目的 `ARK_API_KEY` 调用 Managed Agents API。只保存最终产物时，控制端无需自己申请 TOS 凭据。如果控制端还要直接往桶里写文件或从桶里下载文件，则需要相应对象的 `tos:PutObject` 或 `tos:GetObject` 权限。

## 2. 指定最终产物存到哪里

按需要选择一种配置方式：

**同一环境下的新会话默认使用这个桶：** 在目标 Environment 的「产物存储」选择桶和前缀，或将下面的字段合入 Environment 请求的 `config`。产物前缀无需预创建。用 `GET /environments/{environment_id}` 回读 `config.tos`，确认桶名和前缀。

```json
{
  "tos": {"bucket": "<bucket>", "prefix": "project-files/"}
}
```

**只让本次会话使用这个桶：** 在 `POST /sessions` 请求里，把顶层 `environment_id` 替换为下面的 `environment` 字段。`id` 填原来的环境 ID，保留原请求中的 `agent`、附件等其他字段。这个设置只对新建的这一个会话生效，不修改原 Environment。

```json
{
  "environment": {
    "type": "environment_with_overrides",
    "id": "<environment-id>",
    "config": {
      "type": "cloud",
      "tos": {"bucket": "<bucket>", "prefix": "project-files/"}
    }
  }
}
```

保存创建响应中的会话 `id`。对于单次会话配置，可用 `GET /sessions/{id}` 确认 `environment.overridden_fields` 包含 `tos`，并核对桶名和前缀。这个回读只能证明配置已生效；要确认文件确实存进桶，请按第 4 节验收。**只存产物可以跳过第 3 节。**

## 3. 可选：挂载工作目录

选择桶里已有的目录，例如 `project-files/work/run-001/`。如果每次会话都要用新目录，控制端可以先在新前缀下写一个小文件，例如 `ready.txt`。这样目录已经存在，稍后也能用这个文件验证是否挂对了位置。

创建 Session 时，在 `resources` 数组中加入下面这一项，保留原有附件。`tos_key` 填上一步准备好的目录，以 `/` 结尾。

```json
{
  "type": "tos",
  "access": "read_write",
  "tos_bucket": "<bucket>",
  "tos_key": "project-files/work/run-001/"
}
```

Agent 写入 `/mnt/session/storage/notes.txt` 后，对应的桶对象是 `project-files/work/run-001/notes.txt`。要交付的报告仍应写到 `/mnt/session/outputs/`。

如果 Session 绑定已有独立沙箱（`sandbox.sandbox_id`），请在**创建沙箱实例时**用 `config_overrides.mounts` 指定桶、前缀、权限和 `mount_path`；此时 Agent 使用实例指定的路径，不能再给 Session 传 TOS 资源。自托管 Worker 也不支持上述 Session 挂载方式。

## 4. 验收：确认文件确实进了自己的桶

**验收最终产物。** 让 Agent 在新会话中执行：

```bash
printf 'private-tos-ok\n' > /mnt/session/outputs/output-check.txt
```

控制端用创建响应中的会话 ID 调用 `GET /files?scope_id=<session-id>&purpose=agent`。找到 `output-check.txt`，检查以下三项：

1. 文件状态为 `active`，`tos.bucket` 是自己的桶。
2. `tos.object_key` 位于 `project-files/outputs/{env-id}/{session-id}/` 下。下载时使用记录返回的完整对象名。
3. 下载后的内容是 `private-tos-ok`。有 `download_url` 就直接使用；没有时，可由具备该对象读取权限的用户按桶名和对象名下载。

**验收工作目录（仅挂载时）。** 如果第 3 节使用了 `ready.txt`，先让 Agent 确认能在 `/mnt/session/storage/` 读到它，再写入 `/mnt/session/storage/work-check.txt`。由桶管理员到 `project-files/work/run-001/` 核对新文件的内容。读不到原文件时先核对桶名、前缀和项目授权；能读不能写时再检查挂载的 `access`。

删除 Session 不会删除自有桶中的对象，保留多久由桶的生命周期规则决定。切换产物位置也不会迁移旧附件或释放原有配额。

平台文档：[产物存储](ARK_DOCS/MA/火山方舟_ManagedAgents_docs.md#L3043-L3060) · [会话挂载目录](ARK_DOCS/MA/火山方舟_ManagedAgents_docs.md#L9495-L9523) · [独立沙箱挂载](ARK_DOCS/MA/火山方舟_ManagedAgents_docs.md#L5075-L5091) · [查询会话产物](ARK_DOCS/MA/火山方舟_ManagedAgents_docs.md#L9583-L9602)
