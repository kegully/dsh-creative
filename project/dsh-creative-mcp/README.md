# Creative project tools

这是一个仅包含配置的 DSH bundle。它向当前 Desktop Profile 插入一个 `@deepseek-ai/dsh-mcp-client` 行，以 stdio 方式连接本地 AI 创意工作台的 `creative_server.py`。

## 连接信息

- 服务器名称：`creative`
- 传输方式：`stdio`
- Python：`C:\Users\kegul\AppData\Local\Programs\Python\Python314\python.exe`
- 服务器脚本：`D:\deepseek harness\projects\P04-creative\creative_server.py`
- 工作目录：`D:\deepseek harness\projects\P04-creative`
- 未单独安装 Node.js：DSH 使用自带运行时；本服务本身是 Python 程序。

实际连接配置位于本 bundle 的 `cordis.patch.yml`，由 DSH 的 MCP loader 加载。

## 提供的工具

在普通会话中，DSH 将工具注册为以下名称：

| 工具名 | 参数 | 作用 |
| --- | --- | --- |
| `mcp__creative__get_project` | `project_id` | 读取已登记项目的产品、素材与提交记录 |
| `mcp__creative__render_poster` | `project_id, style, title` | 使用已登记底图渲染带标题的试排海报，返回成品标识和缩略图 |
| `mcp__creative__submit_video` | `project_id, style, motion` | 在用户确认后提交真实视频任务 |
| `mcp__creative__get_video_status` | `project_id, request_id` | 按原 `request_id` 查询视频状态和成品 |

其中 `style` 只能是 `guofeng`、`youth` 或 `minimal`；`render_poster` 拒绝空标题。四个工具复用 `creative_server.py` 中的项目归属、已登记素材、产品一致性和重复提交保护。

## 重要限制：视频提交确认

`submit_video` 的任务提交确认使用 MCP elicitation。宿主客户端不声明 elicitation、拒绝确认或未返回 `confirm=true` 时，服务器会失败关闭，不会发起收费任务。当前安装的 DSH `mcp-client` 不提供 elicitation 回调，因此本 bundle 可以列出 `submit_video`，但通过当前 DSH 调用它会返回 `VIDEO_CONFIRMATION_UNAVAILABLE`。

真实视频仍可通过支持 MCP elicitation 的客户端，或在 AI 创意工作台网页中由用户点击生成按钮发起。若要让当前 DSH 也能提交，需要另行调整确认流程（本次集成没有改动原有业务程序或用户确认机制）。

## 安装与加载

本 bundle 通过 DSH 插件管理器作为本地目录安装，并加入当前 Desktop Profile 的 bundle 列表。配置只新增 `creative-mcp` 行，不修改 DSH 核心源码，也不改写其他已有插件或 `mcp-manager` 的 `servers` 配置。

本次安装结果为 `application: applied`。安装完成后，当前普通会话立即获得了四条 `mcp__creative__*` 工具定义；如果旧会话尚未刷新工具列表，启动新的普通会话即可看到。

## 本次检查

已通过 DSH 实际完成以下检查：

- 通过 DSH 调用的 `mcp__creative__get_project` 成功读取项目 `P04-001`，返回风格素材与已登记视频信息；三张底图的 `base_image.hash_matches` 均为 `true`。
- 通过 DSH 调用的 `mcp__creative__get_video_status` 成功返回既有任务 `eqrtw1n11cz0` 的 `succeeded` 状态和已保存成品标识。
- 未调用 `mcp__creative__render_poster`，未生成图片；未调用 `mcp__creative__submit_video`，未提交视频任务。

只读检查还发现：`get_project` 返回的三款 `poster_image` 当前文件哈希与 `project-index.json` 中记录的历史哈希不一致（`hash_matches: false`），底图哈希一致。这个现象来自当前项目数据与索引的既有差异，不是本次接入造成的；本次没有改动任何图片。
