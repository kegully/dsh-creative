# dsh-creative 0.1.2 — AI创意坊

AI创意坊的 DSH 组合包：把本项目的本地网页工作台、中文海报排版和视频程序封装在一起，通过 `ctx.mcpManager.register('creative', ...)` 注册名为 `creative` 的 stdio MCP 服务，并内置产品识别与宣传初稿桥接（`dsh-creative-bridge`），以及本机网页启动脚本、自动 Python 环境准备脚本和首次使用样例。

本仓库包含 DSH 组合包（仓库根目录）和自定义插件市场索引（`docs/index.json`）。

- 仓库：https://github.com/kegully/dsh-creative
- 自定义插件市场索引：https://kegully.github.io/dsh-creative/index.json

安装与启用方法见下文。

## 组合包内容

| 路径 | 作用 |
| --- | --- |
| `package.json` | 包名 `dsh-creative`、版本 `0.1.2`、入口 `./index.js`、补丁 `./cordis.patch.yml`、桥接子路径导出和显示元数据出口 |
| `cordis.patch.yml` | 插入本插件行（`dsh-creative`）和内置识别桥接行（`dsh-creative-bridge`） |
| `index.js` | 声明 `inject = ['mcpManager']`；启用时检查环境并生成安装指引，缺少 Python 虚拟环境时自动运行 `setup.cmd`，环境就绪后调用 `ctx.mcpManager.register`，停用时只注销本次注册 |
| `bridge/` | 内置的 DSH 识别桥接（`dsh-creative/bridge`）：使用 DSH 当前默认多模态模型识别产品图片并生成宣传初稿 |
| `setup.cmd` | 检查 Python 版本，在 `%USERPROFILE%\AI-Creative` 下创建或复用 `.venv`，安装并检查 `requirements.txt` 依赖 |
| `start_web.cmd` | 用虚拟环境解释器启动网页，固定监听 `127.0.0.1` |
| `requirements.txt` | Python 依赖：Pillow、fonttools、mcp、anyio、pydantic |
| `scripts/creative_server.py` | 四项 MCP 工具及参数校验、试排、提交确认和状态查询 |
| `scripts/server.py`、`scripts/workbench_service.py` | 网页与 MCP 共用的业务入口 |
| `scripts/poster_typography.py`、`scripts/video_generation.py` | 海报排版与视频提示词程序 |
| `scripts/paths.py` | 安装位置、数据目录和首次使用样例复制 |
| `index.html`、`assets/` | 网页前端、样式和字体（含字体许可文件） |
| `samples/` | 授权样例、`P04-001` 素材与使用相对路径的 `project-index.json` |
| `locale/zh.json`、`locale/en.json`、`icon.svg` | DSH 插件管理页的显示名称、描述和图标 |
| `.env.example` | 空的密钥配置样例，不含真实密钥 |

## 安装

以下步骤由用户在自己的 DSH 和用户目录中执行。Windows 下本组合包会在启用时尝试自动准备 Python 虚拟环境：自动准备会把 DSH 自带的 Python 运行时加入 PATH 作为后备，同时也会使用系统上的 Python 3.10+；自动准备失败时可按下面步骤手动运行 `setup.cmd`。

### 1. 安装并启用组合包

可以使用以下任一方式：

- **GitHub 仓库**：在 DSH 的“插件”页选择“添加插件”，输入：
  `https://github.com/kegully/dsh-creative`
- **自定义插件市场（推荐，固定到发布提交）**：在 DSH 插件页启用实验性的 Custom plugin indexes（自定义插件索引），将下面的索引地址添加到插件市场，再从 Discover（发现）中安装 **AI创意坊** `0.1.2`：
  `https://kegully.github.io/dsh-creative/index.json`

本地开发时也可以选择仓库根目录作为本地目录安装。仓库根目录就是 DSH 组合包，包含 `package.json`、`cordis.patch.yml` 和 `index.js`。

安装后**必须启用** `dsh-creative`，插件管理页显示的名称应为 **AI创意坊**。只安装不启用时不会注册 MCP 服务，也不会出现四个 `mcp__creative__*` 工具。如果 DSH 中已经存在名为 `creative` 的 MCP 服务，本插件会保留原服务并暂不注册；请先停用冲突的服务，再停用并重新启用本插件。

### 2. 准备 Python 环境

插件安装并启用后，会生成 `%USERPROFILE%\AI-Creative\安装指引.txt`。该文件包含当前安装包内 `setup.cmd` 的完整路径、环境检查结果和未注册原因。

Windows 下若 `%USERPROFILE%\AI-Creative\.venv` 不存在或依赖不完整，插件会在后台自动运行组合包内的 `setup.cmd`，并把输出写入 `%USERPROFILE%\AI-Creative\dsh-creative-setup.log`。自动准备完成后，插件会重新检查环境并注册 creative MCP 服务。可以用环境变量 `DSH_CREATIVE_AUTO_SETUP=0` 关闭自动准备。

如果自动准备失败，或希望手动执行，请直接运行安装指引中列出的 `setup.cmd`：

```bat
"<组合包目录>\setup.cmd"
```

脚本会：

1. 确认 `%USERPROFILE%` 可用，定位 `%USERPROFILE%\AI-Creative`。
2. 检查 Python 版本为 3.10 或更高；优先使用 `py -3`，否则使用 PATH 中的 `python`。
3. 如果 `%USERPROFILE%\AI-Creative\.venv` 不存在则创建；如果已存在则复用，**不删除任何已有环境**。
4. 使用该虚拟环境的解释器执行：

   ```bat
   "%USERPROFILE%\AI-Creative\.venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r "<组合包目录>\requirements.txt"
   ```

5. 用同一解释器导入检查 Pillow、fonttools、mcp、anyio、pydantic。

路径含空格时会保持引号。创建环境、安装依赖或导入检查失败时，脚本会打印退出码和原因，并保留已有虚拟环境。若某个旧的 `.venv` 已损坏，请先自行备份并在确认后手动移除，不要依赖脚本删除。

如果网络、代理或软件源导致 `pip install` 失败，先修复这些外部条件再重新运行 `setup.cmd`。需要手动确认时，可运行：

```bat
py -3 -m venv "%USERPROFILE%\AI-Creative\.venv"
"%USERPROFILE%\AI-Creative\.venv\Scripts\python.exe" -m pip install -r "<组合包目录>\requirements.txt"
```

### 3. 重新加载并验证

环境就绪后，插件会自动注册 `creative` MCP 服务。如果自动准备期间还没有出现工具，请等待准备完成；若仍未出现，请在 DSH 插件页先停用再启用 `dsh-creative`，或重启 DSH。`apply(ctx)` 会在每次启用时重新检查环境、重名和工具命名空间。

环境就绪并成功注册后，新会话或刷新工具列表应能看到四项 `mcp__creative__*` 工具：`mcp__creative__get_project`、`mcp__creative__render_poster`、`mcp__creative__submit_video`、`mcp__creative__get_video_status`。

`engines.dsh` 要求 `^0.3.0-rc.2`。在其它 DSH 版本安装时，由 DSH 按实际版本校验并提示不兼容；不要随意放宽范围，除非已在目标版本核对接口。

## 数据目录与首次使用

- 用户目录：`%USERPROFILE%\AI-Creative`
- 虚拟环境：`%USERPROFILE%\AI-Creative\.venv`
- 数据目录：`%USERPROFILE%\AI-Creative\data`
- 项目索引：`data\project-index.json`
- 试排作品：`data\outputs\posters\<项目编号>\`
- 视频成品：`data\outputs\videos`
- 视频提交记录：`data\.runtime\creative-server\submissions.json`
- 安装指引：`%USERPROFILE%\AI-Creative\安装指引.txt`
- 自动安装日志：`%USERPROFILE%\AI-Creative\dsh-creative-setup.log`
- 识别桥接发现文件：`data\.runtime\dsh-bridge.json`（运行时生成，含随机令牌，不要复制进组合包）

组合包的 `samples/` 包含 `P04-001` 的授权样例、三款风格素材、样例试排和历史视频，以及使用相对路径的 `project-index.json`。首次启动网页或 MCP 服务任一方时，`scripts/paths.py` 会把样例复制到数据目录，并写入标记文件 `data\.dsh-creative-first-use.json`。

复制使用独占创建：目标文件已存在时跳过，**不覆盖用户作品或用户已有索引**。标记写入后，后续启动不再执行样例复制，因此用户删除的样例不会被补回，也不会覆盖用户后来修改的作品。若只需要迁移数据，可复制整个数据目录；不要删除标记文件来强制重新复制。

`render_poster` 的试排稿和缩略图只写入 `data\outputs\posters\...`，不覆盖 `.runtime\posters` 的正式海报或当前项目文案。

未配置 `SILICONFLOW_API_KEY` 时，`get_project`、`render_poster`、样例的 `get_video_status`，以及网页读取样例、查看状态和本地排版仍可工作；真实海报生图和真实视频提交需要密钥和网络。需要时把组合包的 `.env.example` 复制为 `%USERPROFILE%\AI-Creative\data\.env`，只在本机填写真实的 `SILICONFLOW_API_KEY`，不要写入组合包、样例或提交记录。

## 四项 MCP 工具

| 工具 | 参数 | 行为 |
| --- | --- | --- |
| `get_project` | `project_id` | 读取已登记项目、素材清单和提交记录，不访问网络；返回 `start_web_script_path` 和 `start_web_script.auto_executed: false`，**不自动运行脚本** |
| `render_poster` | `project_id`、`style`、`title` | 用登记底图和标题生成试排海报与缩略图；`style` 只能是 `guofeng`、`youth`、`minimal`，`title` 去除空白后不能为空；不覆盖正式海报 |
| `submit_video` | `project_id`、`style`、`motion` | 仅在通过 MCP elicitation 明确选择 `confirm=true` 后提交真实 MiniMax-H3 任务；无法取得确认、拒绝或未确认时返回错误且不提交 |
| `get_video_status` | `project_id`、`request_id` | 按原 `request_id` 查询状态和已保存成品，不提交新任务；只接受属于该项目的已登记请求 |

服务端还校验项目编号在索引中存在、登记素材路径为项目内相对路径且不越出允许目录，底图哈希必须与索引一致，当前产品信息必须与项目登记一致。提交前会检查项目、风格、素材、活动任务和相同参数的冷却期。

## 启动网页

运行组合包内的 `start_web.cmd`，可传入可选端口：

```bat
"<组合包目录>\start_web.cmd"
"<组合包目录>\start_web.cmd" 8010
```

脚本固定使用 `--host 127.0.0.1`，只在本机回环地址监听，默认地址为 `http://127.0.0.1:8000/`。它使用 `%USERPROFILE%\AI-Creative\.venv\Scripts\python.exe` 和 `%USERPROFILE%\AI-Creative\data`，不会自动启动 MCP 服务，也不依赖 MCP 服务已启动。网页和 MCP 服务可以分别启动、分别停止，共用同一份排版程序、业务入口、数据目录和项目索引。

组合包已内置产品识别和宣传初稿桥接（`dsh-creative-bridge`），启用 `dsh-creative` 后会随组合包一起加载。桥接发现文件位于数据目录的 `.runtime\dsh-bridge.json`，与 `start_web.cmd` 默认使用的数据目录一致；也可用 `AI_CREATIVE_BRIDGE_DISCOVERY_FILE`（桥接端）和 `AI_CREATIVE_BRIDGE_FILE`（网页端）覆盖。桥接令牌只在运行时发现文件中，不得复制进组合包或样例。若此前单独安装并启用了 `ai-creative-workbench-bridge`（`project/dsh-bridge`），请先停用旧桥接，避免重复注册同一条路由。

## 停用、冲突与卸载

- **停用本插件**：在 DSH“插件”页停用 `dsh-creative`。停用只注销本插件注册的 `creative` 服务并撤回其工具，不删除虚拟环境、安装指引、样例或用户作品。若本插件因重名或环境未就绪从未注册，停用不会触碰原服务。
- **处理 `creative` 重名**：若另一个服务占用 `creative`，先停用本插件，再启用原先提供 `creative` 的服务。`creative` 同时只能由一个插件占用。
- **继续使用本包**：停用其他占用 `creative` 的服务后，先停用再启用本包，或重启 DSH；本包会重新检查环境并注册。
- **停止网页**：在运行 `start_web.cmd` 的窗口按 `Ctrl+C`。
- **卸载组合包**：从 DSH 插件管理页移除本包不会删除 `%USERPROFILE%\AI-Creative` 下的数据。若确认不再需要，再手动备份并删除该目录（内含虚拟环境、样例副本、`.env`、输出和提交记录）。

不要同时启用两个提供 `creative` 的工具来源，也不要通过手工编辑 profile 文件来绕过重名检查。

## 故障处理

- **安装指引显示环境未就绪**：查看 `%USERPROFILE%\AI-Creative\dsh-creative-setup.log` 和安装指引列出的原因。常见原因是缺少 Python 3.10+、网络/代理问题，或虚拟环境缺少 PIL/fontTools/mcp/anyio/pydantic。修复后重新启用本插件，或手动运行 `setup.cmd`；`apply(ctx)` 每次都会重新检查，不缓存上次结果。
- **`setup.cmd` 失败**：查看它打印的退出码和原因。路径含空格是支持的；若创建虚拟环境或 `pip install` 失败，检查 Python 版本、网络、代理和软件源。脚本不会删除已有 `.venv`；损坏的环境请在备份后手动处理。
- **重名或 `creative` 已被占用**：查看安装指引。先在“插件”页停用占用该名称的其他服务，再停用并重新启用本包或重启 DSH。本包不会自动停用其他服务，也不会注销不是本次注册的服务。
- **安装后看不到 `mcp__creative__*`**：确认插件行已启用且无版本不兼容；等待自动环境准备完成，或运行 `setup.cmd` 后重新启用插件；确认原 `creative` 服务已停用；查看 DSH Host 日志、安装指引和 `dsh-creative-setup.log`。必要时重启 DSH 后再检查新会话。
- **`submit_video` 返回 `VIDEO_CONFIRMATION_UNAVAILABLE`**：当前 DSH 的 MCP client 不提供 elicitation 回调，服务端按要求拒绝提交，不会产生费用。这不是注册接口故障；可在本地网页中由用户点击生成，或改用支持 MCP elicitation 的客户端。返回 `VIDEO_SUBMISSION_NOT_CONFIRMED` 表示确认被拒绝或未选择确认，同样不会提交。
- **没有密钥**：`get_project`、样例 `get_video_status`、`render_poster` 和本地排版不需要密钥。真实生图或视频提交返回缺少 `SILICONFLOW_API_KEY` 时，检查 `%USERPROFILE%\AI-Creative\data\.env` 是否存在、变量名是否正确；不要把密钥写入样例、聊天记录或组合包。
- **试排或网页排版失败**：确认测试用的虚拟环境可导入 Pillow 和 fontTools，且组合包内 `assets\fonts` 的字体与许可文件完整；重新运行 `setup.cmd` 并检查启动输出中的排版摘要。
- **网页打不开或端口被占用**：用 `start_web.cmd 8010` 换端口；确认访问地址是 `http://127.0.0.1:端口/`，不要用 `file://` 打开 `index.html`。脚本只绑定 `127.0.0.1`，不要改成对外监听。
- **网页与 MCP 的数据不一致**：确认两者使用同一个 `%USERPROFILE%\AI-Creative\data`。本包的 `start_web.cmd` 和插件注册默认都使用该目录；若手工设置 `AI_CREATIVE_DATA_DIR`，两边必须一致。
- **识别或宣传初稿不可用**：确认内置桥接行 `dsh-creative-bridge` 已启用，且旧的 `ai-creative-workbench-bridge` 没有同时启用；确认发现文件位于数据目录的 `.runtime\dsh-bridge.json`，或两端使用一致的 `AI_CREATIVE_BRIDGE_DISCOVERY_FILE` / `AI_CREATIVE_BRIDGE_FILE`。若 DSH 未运行、未登录或默认模型不支持图片输入，桥接会返回明确错误。这不影响样例读取、试排和视频状态查询。
- **日志**：MCP 服务日志只写入 stderr，可通过 `CREATIVE_SERVER_LOG_LEVEL` 调整级别、通过 `CREATIVE_SERVER_LOG_FILE` 写入文件；日志过滤器会遮蔽常见密钥形态。不要把日志中的桥接令牌或密钥复制到公开位置。

## 安全与排除项

- 组合包内没有真实 `.env`、API Key、访问令牌、DSH 识别桥接令牌或用户个人资料。`.env.example` 只有空的 `SILICONFLOW_API_KEY=`。
- `samples/` 不包含 `.runtime/dsh-bridge.json` 等运行时令牌文件，也不包含 DSH profile、会话或账户数据。
- README、清单、样例索引和脚本中不写入开发机专用绝对路径或用户名；路径统一使用 `%USERPROFILE%`、`<组合包目录>` 或相对路径。
