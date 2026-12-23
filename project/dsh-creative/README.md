# dsh-creative 0.1.0 — AI创意坊

AI创意坊的 DSH 组合包：把本项目的本地网页工作台、中文海报排版和视频程序封装在一起，通过 `ctx.mcpManager.register('creative', ...)` 注册名为 `creative` 的 stdio MCP 服务，并提供本机网页启动脚本、环境安装脚本和首次使用样例。

本次交付只在本目录生成和检查组合包：

- **未安装**到 DSH profile，未修改 profile 的 `package.json` 或 `cordis.patch.yml`，未启用本插件。
- **未发布**到任何市场或代码仓库。
- **未提交任何收费视频任务**，未调用真实海报生图或视频生成接口。
- 原项目文件、原 `@local/creative-mcp` 组合包和现有 DSH 配置保持不变。

## 组合包内容

| 路径 | 作用 |
| --- | --- |
| `package.json` | 包名 `dsh-creative`、版本 `0.1.0`、入口 `./index.js`、补丁 `./cordis.patch.yml` 和显示元数据出口 |
| `cordis.patch.yml` | 插入本插件行，由 `index.js` 注册 MCP 服务 |
| `index.js` | 声明 `inject = ['mcpManager']`；启用时检查环境并生成安装指引，环境就绪时调用 `ctx.mcpManager.register`，停用时只注销本次注册 |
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

## 核对结果

核对时间：2026-12-21。

### DSH 版本与运行配置

- 运行中的 DSH 版本由 Host `Runtime.getVersion` 返回：`0.3.0-rc.2`。
- 本次运行 profile 名为 `desktop`。profile 的 `dsh.profile.bundles` 中有 `@deepseek-ai/dsh-base`、`@deepseek-ai/dsh-web-app`、`@deepseek-ai/dsh-desktop-host` 等基础组合，以及本项目已有的 `ai-creative-workbench-bridge` 和 `@local/creative-mcp`。
- profile 的 `cordis.patch.yml` 没有定义名为 `creative` 的 MCP 服务，也没有本组合包所需的额外配置。
- 当前 DSH 会话的工具列表中已经出现 `mcp__creative__get_project`、`mcp__creative__render_poster`、`mcp__creative__submit_video`、`mcp__creative__get_video_status`，来自现有的 `@local/creative-mcp`。
- 本组合包没有出现在当前 profile 中，本次没有启用它。

### 组合包加载方式

本包是 Host-only 组合包，不包含 Client 页面插件。`package.json` 通过 `dsh.bundle.patch: ./cordis.patch.yml` 声明组合包补丁；补丁向 Loader 插入一行名为 `dsh-creative` 的插件入口，DSH 加载该入口后执行 `index.js` 的 `apply(ctx)`。

安装时应使用 DSH 插件管理页的本地目录安装功能，或 `plugin_manager` 的 `install_bundle`（目标为组合包目录）。不要手工修改 profile 的 `package.json` 或 `cordis.patch.yml`。本次没有执行安装。

### mcpManager 接口

已读取运行中 Host 的 `mcpManager` 服务契约和安装包 `@deepseek-ai/dsh-mcp-manager@0.3.0-rc.2` 的 `src/index.ts`、`src/entry.ts`：

- `register(name: string, entry: McpServerRegistration): () => void`。
- `entry` 支持 `transport: 'stdio' | 'streamable-http'`、`command`、`args`、`env`、`cwd`、`url`、`headers`、`startupTimeoutMs`、`toolCallTimeoutMs`、`closeTimeoutMs`、`reconnect`、`toolLoading`；不能带 `enabled`，注册期间即为启用。
- 注册返回幂等的 disposer；调用插件停用或卸载时，注册被移除，服务及其工具被撤回。
- 名称在配置条目和注册条目之间共用；重名时 `register` 拒绝注册。注册条目不会出现在设置页的 `servers` 编辑列表中。
- `list()` 返回配置条目、注册条目和保留的运行时记录，但不包含独立 `@deepseek-ai/dsh-mcp-client` 行挂载的实例。

本包的注册参数是 `transport: 'stdio'`、包内 `scripts/creative_server.py`、`%USERPROFILE%\AI-Creative\.venv` 解释器、组合包目录工作目录、数据目录环境变量、30 秒启动预算和 180 秒工具调用预算，与上述接口兼容。注册调用放在 `ctx.effect` 绑定的生命周期中，停用时只调用本次注册返回的 disposer。

### creative 重名来源

当前占用 `creative` 的是已有的 `@local/creative-mcp` 配置型组合包：

- 它被当前 profile 的依赖和 `dsh.profile.bundles` 引用。
- 它的 `cordis.patch.yml` 插入一条 id 为 `creative-mcp` 的 `@deepseek-ai/dsh-mcp-client` 行，`serverName` 为 `creative`，transport 为 `stdio`。
- 它直接挂载独立的 MCP 客户端实例，不经过 `mcpManager`，所以 `mcpManager.list()` 不会列出它；当前会话能看到的四个 `mcp__creative__*` 工具就是它的运行结果。

本包启用时先检查 `mcpManager.list()` 中是否有 `creative`，再检查工具命名空间是否已有 `mcp__creative__get_project`。任一条件成立时，本包保留原服务并暂不注册，不调用、修改或注销原服务。`register` 自身抛出的重名或非法条目异常也会被捕获并写入安装指引。若原服务尚未完成工具注册而错过了工具命名空间检查，DSH 的 `serverName` 命名空间预留仍会阻止重复实例占用该名称。

### Python 环境、重名与不兼容项

- 本机系统 Python 版本为 `3.14.0`。
- 本次核对时，`%USERPROFILE%\AI-Creative\.venv\Scripts\python.exe` 已存在，版本为 `3.14.0`，pip 为 `25.2`，但虚拟环境中只有 pip，未安装 PIL、fontTools、mcp、anyio、pydantic，因此**环境未就绪**。按本包逻辑启用时会写入原因并暂不注册服务。
- 本次没有对真实用户目录运行 `setup.cmd`，没有向该环境安装依赖。
- **mcpManager 接口本身兼容**，没有发现需要修改接口或绕过实现的不兼容点。
- **唯一已知的 DSH 客户端能力限制**：安装的 `@deepseek-ai/dsh-mcp-client@0.3.0-rc.2` 在 `src/connection.ts` 中创建 MCP Client 时使用 `capabilities: {}`，没有提供 elicitation 回调。因此经 DSH 调用 `submit_video` 时，服务端会按设计失败关闭并返回 `VIDEO_CONFIRMATION_UNAVAILABLE`、`submission_started: false`，不会调用收费视频服务。MCP 的工具定义仍然存在。真实视频仍可由用户在网页中点击生成，或改用支持 MCP elicitation 的客户端。本次没有模拟确认成功，也没有改成自动确认。

## 安装

以下步骤需要由用户在自己的 DSH 和用户目录中执行；本组合包不会自动安装。

### 1. 准备 Python 环境

运行组合包内的 `setup.cmd`：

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

### 2. 释放 `creative` 名称

当前已有 `@local/creative-mcp` 占用 `creative`。在 DSH 的“插件”页停用 `@local/creative-mcp`（或它对应的 `creative-mcp` 行）；等价地，在 `plugin_manager` 可用时对 target `@local/creative-mcp` 执行 `set_bundle` 的 `enabled: false`。

本包不会自动停用或修改原服务。停用原服务后，先停用再重新启用本包，让 `apply(ctx)` 重新检查环境、重名和工具命名空间。

### 3. 安装并启用组合包

1. 在 DSH 的“插件”页选择本地目录安装，选中**组合包目录**；或让有插件管理工具权限的人对同一目录执行 `install_bundle`。
2. 启用 `dsh-creative`，插件管理页显示的名称应为 **AI创意坊**，版本为 `0.1.0`。
3. 启用后查看 `%USERPROFILE%\AI-Creative\安装指引.txt`。该文件包含版本、安装位置、`setup.cmd` 和 `start_web.cmd` 的完整路径，以及当前检查结果和未注册原因。
4. 如果安装指引写着环境未就绪，先运行第 1 步的 `setup.cmd`，然后重新启用本插件或重启 DSH；`apply(ctx)` 每次都会重新检查环境和工具命名空间。
5. 环境就绪并成功注册后，新会话或刷新工具列表应能看到四项 `mcp__creative__*` 工具。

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

网页中的产品识别和宣传初稿桥接不在本组合包内。若已启用 DSH 识别桥接，请确认桥接发现文件位于数据目录的 `.runtime\dsh-bridge.json`（或为启动进程设置 `AI_CREATIVE_BRIDGE_FILE`）。桥接令牌只在运行时发现文件中，不得复制进组合包或样例。

## 停用、恢复与卸载

- **停用本插件**：在 DSH“插件”页停用 `dsh-creative`。停用只注销本插件注册的 `creative` 服务并撤回其工具，不删除虚拟环境、安装指引、样例或用户作品。若本插件因重名或环境未就绪从未注册，停用不会触碰原服务。
- **恢复原 `@local/creative-mcp`**：先停用本插件，再启用 `@local/creative-mcp`。两者不能同时占用 `creative`；恢复后当前会话应重新出现原有的 `mcp__creative__*` 工具。
- **继续使用本包**：停用原 `@local/creative-mcp` 后，先停用再启用本包，或重启 DSH；本包会重新检查环境并注册。
- **停止网页**：在运行 `start_web.cmd` 的窗口按 `Ctrl+C`。
- **卸载组合包**：从 DSH 插件管理页移除本包不会删除 `%USERPROFILE%\AI-Creative` 下的数据。若确认不再需要，再手动备份并删除该目录（内含虚拟环境、样例副本、`.env`、输出和提交记录）。

不要同时启用两个提供 `creative` 的工具来源，也不要通过手工编辑 profile 文件来绕过重名检查。

## 故障处理

- **安装指引显示环境未就绪**：按指引列出的原因处理。常见原因是 `.venv` 不存在、Python 低于 3.10，或虚拟环境缺少 PIL/fontTools/mcp/anyio/pydantic。运行 `setup.cmd` 后重新启用本插件；`apply(ctx)` 每次都会重新检查，不缓存上次结果。
- **`setup.cmd` 失败**：查看它打印的退出码和原因。路径含空格是支持的；若创建虚拟环境或 `pip install` 失败，检查 Python 版本、网络、代理和软件源。脚本不会删除已有 `.venv`；损坏的环境请在备份后手动处理。
- **重名或 `creative` 已被占用**：查看安装指引。先在“插件”页停用原服务（当前是 `@local/creative-mcp`），再停用并重新启用本包或重启 DSH。本包不会自动停用原服务，也不会注销不是本次注册的服务。
- **安装后看不到 `mcp__creative__*`**：确认插件行已启用且无版本不兼容；确认环境就绪并已重新启用插件；确认原 `creative` 服务已停用；查看 DSH Host 日志和安装指引。必要时重启 DSH 后再检查新会话。
- **`submit_video` 返回 `VIDEO_CONFIRMATION_UNAVAILABLE`**：当前 DSH 的 MCP client 不提供 elicitation 回调，服务端按要求拒绝提交，不会产生费用。这不是注册接口故障；可在本地网页中由用户点击生成，或改用支持 MCP elicitation 的客户端。返回 `VIDEO_SUBMISSION_NOT_CONFIRMED` 表示确认被拒绝或未选择确认，同样不会提交。
- **没有密钥**：`get_project`、样例 `get_video_status`、`render_poster` 和本地排版不需要密钥。真实生图或视频提交返回缺少 `SILICONFLOW_API_KEY` 时，检查 `%USERPROFILE%\AI-Creative\data\.env` 是否存在、变量名是否正确；不要把密钥写入样例、聊天记录或组合包。
- **试排或网页排版失败**：确认测试用的虚拟环境可导入 Pillow 和 fontTools，且组合包内 `assets\fonts` 的字体与许可文件完整；重新运行 `setup.cmd` 并检查启动输出中的排版摘要。
- **网页打不开或端口被占用**：用 `start_web.cmd 8010` 换端口；确认访问地址是 `http://127.0.0.1:端口/`，不要用 `file://` 打开 `index.html`。脚本只绑定 `127.0.0.1`，不要改成对外监听。
- **网页与 MCP 的数据不一致**：确认两者使用同一个 `%USERPROFILE%\AI-Creative\data`。本包的 `start_web.cmd` 和插件注册默认都使用该目录；若手工设置 `AI_CREATIVE_DATA_DIR`，两边必须一致。
- **识别或宣传初稿不可用**：这是 DSH 识别桥接（本包之外）的职责。确认桥接插件已启用，并把发现文件放到数据目录的 `.runtime\dsh-bridge.json`，或设置 `AI_CREATIVE_BRIDGE_FILE`。这不影响样例读取、试排和视频状态查询。
- **日志**：MCP 服务日志只写入 stderr，可通过 `CREATIVE_SERVER_LOG_LEVEL` 调整级别、通过 `CREATIVE_SERVER_LOG_FILE` 写入文件；日志过滤器会遮蔽常见密钥形态。不要把日志中的桥接令牌或密钥复制到公开位置。

## 本次实际检查结果

### 已验证

- 通过 Host `Runtime.getVersion` 核对运行版本为 `0.3.0-rc.2`。
- 读取当前 profile 的 `package.json`、`cordis.patch.yml` 和工具列表，确认已有 `@local/creative-mcp` 占用 `creative`，且当前 profile 中没有本包。
- 读取 `@deepseek-ai/dsh-mcp-manager@0.3.0-rc.2` 的接口与 `src/index.ts`、`src/entry.ts`，核对 `register` 的签名、字段、生命周期和重名行为。
- 读取 `@deepseek-ai/dsh-mcp-client@0.3.0-rc.2` 的 `src/connection.ts`，确认客户端使用 `capabilities: {}`，不提供 elicitation。
- 核对真实用户目录中的虚拟环境：Python `3.14.0`、pip `25.2`，缺少本包要求的全部第三方依赖，因此当前环境未就绪；没有安装依赖。
- 使用 DSH 内置 Electron 的 Node 模式对 `index.js` 做语法检查，结果为通过。
- 使用模拟 `mcpManager` 和临时用户目录验证 `index.js`：
  - 无 `.venv`、Python 缺失、依赖缺失时：生成含版本、安装位置、`setup.cmd` 和 `start_web.cmd` 完整路径的 `安装指引.txt`，写入原因，不调用 `register`。
  - `mcpManager.list()` 已有 `creative`，或工具命名空间已有 `mcp__creative__get_project` 时：不调用 `register`，保留原服务。
  - 环境就绪时：以正确的 `command`、`args`、`cwd`、`env` 调用一次 `register('creative', ...)`；绑定 `ctx.effect` 清理后测试 disposer 被调用。
  - `register` 抛重名异常时：不绑定清理回调，指引写入失败原因，不触碰任何原服务。
  - 在同一临时用户目录先无环境、后补上虚拟环境再次调用 `apply`：第二次检查通过并完成注册，指引状态更新。
- 使用 Python 在隔离数据目录和含空格的路径中验证：
  - 首次使用复制 20 个样例文件；预先放置的用户 `project-index.json`、试排 PNG 和 `.env` 均未被覆盖，其余样例正常复制。
  - 删除两个样例文件后再次启动：文件没有被补回，用户文件保持原样，样例复制列表为空。
  - 四项 MCP 工具均已注册；`get_project('P04-001')` 返回正确的 `start_web_script_path`、`auto_executed: false` 和匹配的三款底图哈希。
  - `render_poster` 在无密钥条件下生成试排 PNG、缩略图和试排编号，作品位于 `data\outputs` 下；正式海报、海报状态和项目索引的哈希未变；空标题和非法风格分别返回 `INVALID_POSTER_TITLE`、`INVALID_POSTER_STYLE`。
  - 样例的 `get_video_status('P04-001', 'eqrtw1n11cz0')` 返回 `succeeded` 和已保存成品；空 `request_id` 返回 `INVALID_REQUEST_ID`。测试中已把真实提交和状态网络函数替换为失败保护，确认未调用收费接口。
  - `submit_video` 在 elicitation 不可用、用户拒绝、`confirm=false` 时均返回失败关闭，`submission_started` 为 `false`；测试中没有产生提交记录。
- 在隔离临时用户目录通过 `start_web.cmd` 启动网页（路径含空格）：固定监听 `127.0.0.1`；`/api/health`、首页、`/assets/js/app.js`、`/assets/css/styles.css`、`/api/posters`、`/api/video`、`/api/product-profile` 返回成功，`/project-index.json` 返回 404；健康检查显示排版可用、API Key 未配置；`netstat` 观察到的监听地址为 `127.0.0.1`。
- 以标准输入重定向方式启动 `scripts/creative_server.py` 的 stdio 入口，确认能成功导入并输出启动日志，首次使用数据准备成功。
- 在隔离临时用户目录验证 `setup.cmd` 的失败路径和复用路径：创建虚拟环境失败时打印退出码并保留已创建文件；再次运行时复用已有环境，检查到 Python `3.14.0` 后报告缺少 pip，未删除环境。没有执行真实依赖安装。

测试使用的系统 Python 为 `3.14.0`；隔离测试环境中的依赖版本为 Pillow `11.3.0`、fonttools `4.62.1`、mcp `1.27.0`、anyio `4.12.1`、pydantic `2.12.5`。

### 未测 / 未执行

- **未安装、未启用本组合包到 DSH profile**，因此没有验证 DSH 内真实的 `mcpManager` 挂载、服务状态、`mcp__creative__*` 工具重新出现和插件管理页显示效果。
- **未通过真实 DSH MCP 客户端建立 stdio 会话**；当前工具沙箱禁止创建命名管道，无法在本环境完成 MCP 协议交互测试。组合包脚本的函数调用、工具注册、参数校验和 stdio 入口启动已按上面的范围验证。
- **`submit_video` 的真实确认提交未测**：当前 DSH 客户端不支持 elicitation，且按要求没有提交收费任务。网页中的真实视频生成同样未执行。
- **真实海报生图未测**：没有密钥，也没有访问 SiliconFlow 生图接口。
- **`setup.cmd` 的完整成功安装未测**：没有在真实用户目录安装依赖；隔离环境中创建带 pip 的虚拟环境受当前沙箱限制，成功安装、升级和导入检查后的流程未实际执行。
- **低于 Python 3.10 的版本分支未测**；只验证了当前 Python 3.14 的版本检查通过和缺失依赖检测。
- **浏览器中的实际页面渲染未测**；已验证 HTTP 接口、静态资源和健康检查。
- **未做 DSH 插件详情页/图标的人工视觉核对**；已检查显示元数据、`icon.svg` 文件存在且格式有效。
- **未发布、未上传、未打包发布**。

## 安全与排除项

- 组合包内没有真实 `.env`、API Key、访问令牌、DSH 识别桥接令牌或用户个人资料。`.env.example` 只有空的 `SILICONFLOW_API_KEY=`。
- `samples/` 不包含 `.runtime/dsh-bridge.json` 等运行时令牌文件，也不包含 DSH profile、会话或账户数据。
- README、清单、样例索引和脚本中不写入开发机专用绝对路径或用户名；路径统一使用 `%USERPROFILE%`、`<组合包目录>` 或相对路径。
- 原项目的桥接配置、现有 `@local/creative-mcp`、profile 文件和用户真实数据均未被本包的生成和检查过程修改。
