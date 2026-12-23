# AI创意坊——多模态内容生成工作台

一个面向产品内容创作场景的本地 Web 工作台：上传产品图片，使用 **DSH 当前配置的 DeepSeek 多模态模型** 识别产品信息并生成宣传初稿，逐项核对后在六项产品信息全部确认时形成统一产品数据。当前版本为 **v0.6**：在 v0.5 的三款真实海报底图（`guofeng` 国风典雅、`youth` 年轻潮流、`minimal` 极简高级）与服务端中文文字排版基础上，新增**产品宣传短视频生成**。可从三张海报中任选一张，以其原始 `base_image` 为素材，在后端居中裁切适配为 9:16 视频首帧，自动生成可编辑提示词，并通过 SiliconFlow `MiniMaxAI/MiniMax-H3` 提交首帧生视频任务；后端维护队列/生成状态、轮询供应商、下载并保存成品到 `outputs/videos`，页面用 `<video>` 播放、下载或重新生成。真实视频任务只会在用户点击按钮后发起，不预置或伪造视频结果。

![三款真实生成并完成中文文字排版的海报：国风典雅、年轻潮流、极简高级](tests/artifacts/v05-posters-typography-1440.png)

> 上图是工作台中三款真实底图完成文字排版后的页面截图。当前保留的三张 `base_image` 来自真实 SiliconFlow Kolors 调用（`Kwai-Kolors/Kolors`，960×1280，`num_inference_steps=30`，`guidance_scale=9.0`），供应商响应均为 HTTP 200；三张 `poster_image` 由本机 Pillow + FreeType 排版生成，不调用外部网络。底图使用已确认的青花缠枝莲纹品茗杯信息和已保存的 790×790 产品图片作为参考图，图中右下角仍可见平台默认的“AI 生成”字样。当前底图、文字设置、哈希和页面证据见 [v0.5 海报真实验证记录](tests/artifacts/v05-poster-verification.json)。

![选择国风典雅海报原始底图后，右侧显示 9:16 首帧参考图与自动生成的视频提示词](tests/artifacts/v06-video-material-selected-1440.png)

> 上图是 v0.6 视频素材选择状态的定向验证截图：点击国风典雅卡片上的“选作视频素材”后，右侧“宣传视频”展示 720×1280 首帧参考图和可编辑提示词，下载按钮在尚未生成真实视频前保持禁用。真实工作台与 `outputs/videos` 中**没有**写入任何模拟成品；该状态仅由选择素材和保存提示词验证产生。隔离的本地模拟供应商测试使用 testsrc 合成测试视频，只存在于独立测试进程与临时目录，见下文说明。

## 当前能力一览

| 能力 | 状态 | 说明 |
| --- | --- | --- |
| 产品图片上传与预览 | 已实现 | JPG、PNG、WebP，最大 10 MB；支持拖拽、示例图、重新上传、移除；图片保存在本机 |
| DeepSeek 多模态图片识别 | 已实现 | 使用 DSH 当前默认模型回填六项产品信息；不另接第三方视觉模型 |
| 产品信息编辑与人工复核 | 已实现 | 六个字段均可编辑；“需确认”标记是可操作按钮，可确认当前值或直接修改 |
| 产品信息确认 | 已实现 | 六项均非空且均无“需确认”标记时可确认，形成已确认快照和统一产品数据 |
| 宣传初稿生成 | 已实现 | 识别后自动生成宣传标题、宣传语、目标受众、其他宣传补充信息四个字段 |
| 宣传内容编辑 | 已实现 | 四个宣传字段均可编辑，也可手动点击“重新生成宣传初稿”覆盖 |
| 数据分层保存 | 已实现 | 原始识别结果、当前产品资料、已确认产品信息、统一产品数据分别保存 |
| 自动保存与刷新恢复 | 已实现 | 字段修改后防抖保存；刷新页面后恢复图片、字段、需确认标记、确认结果、宣传内容、三款海报底图与文字成品 |
| 海报底图生成 | 已实现 | 后端直接调用 `Kwai-Kolors/Kolors`；使用已确认产品信息与保存的产品图片作为参考图；三款风格依次生成 |
| 海报状态、预览与重新生成 | 已实现 | 三张风格卡片优先展示 `poster_image` 成品，无成品时显示 `base_image`；支持刷新恢复、逐款重生成底图和失败提示；`<img>` 来自真实生成或本机排版结果 |
| 海报限流与生成记录 | 已实现 | 本机按 Key 滚动 60 秒最多 2 张、每天最多 400 张；达到每分钟上限时等待窗口释放；状态与请求参数留存本机 |
| 海报中文文字排版 | 已实现 | 服务端读取已确认产品信息与当前宣传标题、宣传语；用项目内置 OFL 字体分层排入标题、宣传语、产品名称与产品信息；自动换行、安全区避让、对比度与文字完整性检查；页面可查看字体、字号、颜色、位置设置 |
| 海报成品预览与下载 | 已实现 | `poster_image` 写入三张风格卡片并支持浏览器下载 PNG；下载文件与运行时成品哈希一致 |
| 视频生成 | 已实现 | 从海报原始 `base_image` 选材，后端居中裁切适配 9:16 首帧并自动生成提示词；使用 `MiniMaxAI/MiniMax-H3` 首帧生视频，默认 5 秒 / 480p / 9:16；后端轮询排队/生成状态，成功后自动下载保存到 `outputs/videos`；页面支持播放、暂停、全屏、下载与重新生成 |
| 视频任务管理 | 已实现 | 保存 `requestId`、任务状态、供应商状态与失败原因；生成中禁止重复提交与修改素材/提示词；服务重启后主动恢复轮询；失败时保留旧成品并显示原因；不提供模拟视频或假播放源 |
| 服务端安全限制 | 已实现 | 静态服务只公开首页与 `assets/`；桥接令牌、产品图片、海报、`.env` 与源码不经静态路径暴露 |
| 项目级 MCP 工具 | 已实现 | [creative_server.py](creative_server.py) 以 MCP stdio 暴露项目读取、带标题试排海报、按镜头要求提交视频、按 `request_id` 查询状态四个工具；校验已登记项目/素材、要求提交前确认并限制重复提交 |

## 数据模型与确认流程

`server.py` 在 `.runtime/product-profile.json` 中维护一个产品资料档案，图片字节保存在 `.runtime/product-image.bin`。档案由以下部分组成：

```json
{
  "version": 1,
  "revision": 8,
  "updatedAt": "ISO 时间",
  "image": {
    "id": "图片标识",
    "name": "4.1产品图片.jpg",
    "mediaType": "image/jpeg",
    "width": 790,
    "height": 790,
    "bytes": 42779,
    "url": "/api/product-profile/image?v=..."
  },
  "originalRecognition": {
    "fields": {
      "name": { "value": "", "needsReview": true },
      "category": { "value": "陶瓷杯", "needsReview": true }
    },
    "meta": { "provider": "deepseek-account", "model": "deepseek-flash" },
    "recognizedAt": "ISO 时间",
    "imageId": "图片标识"
  },
  "currentProduct": {
    "name": { "value": "", "needsReview": true },
    "category": { "value": "陶瓷杯", "needsReview": true }
  },
  "currentPromo": {
    "title": "白底蓝花，一杯清雅",
    "slogan": "……",
    "audience": "……",
    "extra": "……"
  },
  "promoDraft": {
    "fields": {
      "title": "白底蓝花，一杯清雅",
      "slogan": "……",
      "audience": "……",
      "extra": "……"
    },
    "meta": { "provider": "deepseek-account", "model": "deepseek-flash" },
    "generatedAt": "ISO 时间"
  },
  "promoOwnership": "empty | auto | user",
  "confirmedProduct": {
    "fields": {
      "name": { "value": "青花缠枝莲纹品茗杯", "needsReview": false }
    },
    "confirmedAt": "ISO 时间",
    "imageId": "图片标识"
  },
  "unified": {
    "version": 1,
    "product": { "name": "青花缠枝莲纹品茗杯" },
    "promo": { "title": "……", "slogan": "……", "audience": "……", "extra": "……" },
    "image": { "id": "图片标识", "name": "4.1产品图片.jpg" },
    "source": {
      "recognition": { "provider": "deepseek-account", "model": "deepseek-flash", "recognizedAt": "ISO 时间" },
      "confirmedAt": "ISO 时间"
    },
    "generatedAt": "ISO 时间"
  }
}
```

> 以上为结构节选。`originalRecognition` 和 `confirmedProduct` 都包含完整的六项产品字段，`unified.product` 为六个字符串值。

语义如下：

- **原始识别结果** `originalRecognition`：模型返回什么就保存什么，只在新识别或更换/移除图片时更新或清空，不随用户编辑改变。
- **当前产品资料** `currentProduct`：输入框实时对应的六项 `value` 与 `needsReview`。
- **已确认产品信息** `confirmedProduct`：仅当六项均非空、均 `needsReview: false` 且与当前产品资料一致时存在。
- **统一产品数据** `unified`：由服务端在确认时生成，包含已确认产品六项、当前四个宣传字段、当前图片摘要和来源元数据；保留供后续步骤与视频使用。海报底图直接读取已确认产品信息（`name`、`colors`、`appearance`）和保存的产品图片；文字排版读取已确认的 `name`、`category`、`colors` 与当前保存的宣传标题、宣传语。
- **产品修改**：确认后任何产品字段的修改会立即使本地确认失效，保存后服务端也会清除 `confirmedProduct` 与 `unified`。
- **宣传修改**：不会使产品确认失效；保存后服务端重建 `unified.promo`。已生成的 `poster_image` 不会自动重排，需要回到创意生成区点击“重新排版文字”才会计入新文案。
- **宣传初稿所有权** `promoOwnership`：`empty` 表示没有宣传内容，`auto` 表示内容来自最近一次自动/手动生成的初稿，`user` 表示用户手动编辑过。产品识别后若为 `empty` 或 `auto` 会自动生成并覆盖宣传初稿；若为 `user` 则保留手动内容并提示可手动重新生成。

### 海报状态、底图与文字成品

海报状态保存在 `.runtime/posters/state.json`；底图保存在 `.runtime/posters/<style>-base.png`，文字成品保存在 `.runtime/posters/<style>-poster.png`。状态同时记录当前底图和对应成品：

```json
{
  "version": 1,
  "updatedAt": "ISO 时间",
  "styles": {
    "guofeng": {
      "name": "国风典雅",
      "chip": "传统国风",
      "base_image": {
        "file": "guofeng-base.png",
        "relative_path": ".runtime/posters/guofeng-base.png",
        "url": "/api/posters/image?style=guofeng&kind=base&v=...",
        "media_type": "image/png",
        "width": 960,
        "height": 1280,
        "bytes": 1594729,
        "saved_at": "ISO 时间",
        "seed": 1534159983,
        "model": "Kwai-Kolors/Kolors"
      },
      "poster_image": {
        "file": "guofeng-poster.png",
        "relative_path": ".runtime/posters/guofeng-poster.png",
        "url": "/api/posters/image?style=guofeng&kind=poster&v=...",
        "media_type": "image/png",
        "width": 960,
        "height": 1280,
        "bytes": 1247266,
        "saved_at": "ISO 时间",
        "sha256": "bccf4ed1eb6f199377996f31a15a137161b1f951577d19c96539b9a4fa6eb517",
        "base_image": {
          "file": "guofeng-base.png",
          "relative_path": ".runtime/posters/guofeng-base.png",
          "saved_at": "ISO 时间",
          "sha256": "555e9ace60eec7fc4ae49781338ac5490f294d2743ceaee285a0c41c0033f7d8"
        },
        "renderer": "Pillow 11.3.0 + FreeType",
        "typography": {
          "engine": "Pillow 11.3.0 + FreeType",
          "fit_scale": 1.0,
          "min_contrast": 6.64,
          "all_contrast_passed": true,
          "all_text_supported": true
        }
      },
      "typeset": {
        "status": "ready",
        "error": null,
        "last_attempt": {
          "status": "success",
          "duration_ms": 1648,
          "base_image": { "……": "与当前 base_image 对应的文件、路径、保存时间与哈希" },
          "poster_image": { "……": "poster_image 文件、路径、时间与哈希" },
          "typography": {
            "style_key": "guofeng",
            "engine": "Pillow 11.3.0 + FreeType",
            "fit_scale": 1.0,
            "safe_zone": { "left": 80, "right": 880, "top": 0, "bottom": 404 },
            "bottom": 311,
            "checks": {
              "all_text_supported": true,
              "all_contrast_passed": true,
              "min_contrast": 6.64,
              "text_layers": [
                { "role": "title", "lines": 1, "text_complete": true, "min_contrast": 12.77 }
              ],
              "fonts_used": [
                { "family": "ZCOOL XiaoWei", "license": "SIL Open Font License 1.1" }
              ]
            },
            "elements": [
              {
                "kind": "text",
                "role": "title",
                "font_family": "ZCOOL XiaoWei",
                "font_size_px": 64,
                "color": "#F8EDDB",
                "position": "顶部居中",
                "lines": ["白底蓝花，一杯清雅"]
              }
            ]
          }
        }
      },
      "status": "ready",
      "error": null,
      "last_attempt": {
        "status": "success",
        "provider_status": 200,
        "request_parameters": { "model": "Kwai-Kolors/Kolors", "image_size": "960x1280", "num_inference_steps": 30, "guidance_scale": 9.0 },
        "provider_response": { "seed": 1534159983, "timings": { "inference": 5.014 }, "trace_id": "ti_..." },
        "saved_path": ".runtime/posters/guofeng-base.png"
      }
    }
  }
}
```

- `status` 为 `idle`、`ready` 或 `error`。`base_image` 是实际保存并可预览的原始底图；`poster_image` 是带中文文字的成品，若尚无成品时为 `null`。页面优先显示成品，没有成品时回退显示底图。
- `poster_image.base_image` 保存当前成品对应的底图文件、相对路径、保存时间与 SHA-256；通过该关系可以确认成品基于哪一张底图生成。成品自身也保存 `sha256`、字节数、尺寸和耗时。
- `typeset.status` 为 `idle`、`ready` 或 `error`。成功时 `typeset.last_attempt.typography` 保存完整排版结果：每层字体、字号、颜色、位置、行内容、坐标、安全区、自动缩放系数、对比度与文字完整性检查，以及字体许可信息；失败时保留旧 `poster_image`，写入错误码与原因。
- 底图重新生成成功后，服务端会清除该风格的旧 `poster_image`、`typeset` 状态并删除旧成品文件，避免文字成品与旧底图错配；底图生成失败时保留旧底图与旧成品。
- 底图 `last_attempt.request_parameters` 保存实际发送的提示词、负向提示词、模型、尺寸、步数、引导系数和参考图摘要；完整参考图 Base64 不写入状态或日志，只保存字节数等摘要。文字排版是纯本机操作，不发送网络请求，也不需要 `SILICONFLOW_API_KEY`。
- 单款底图生成失败时，`base_image` 不会被清空，状态记录为 `error` 并保留错误码、原因与供应商 HTTP 状态；页面同时列出失败风格，其他已成功的海报继续保留。
- 状态中不保存 API Key；接口只返回 `api_key_configured` 布尔值。`GET /api/posters` 会额外返回模型、步数、引导系数、本地限流统计以及 `generation.typography` 的字体与风格设置摘要。
- 三套提示词都以已确认的产品名称、主要颜色和核心外观特征作为产品事实，并要求以保存的产品图片为参考图；共同要求画面中没有可读文字、标题、logo 或排版设计，同时排除文字、变形、产品被替换等常见问题。

| 风格 key | 背景处理 | 产品占比与位置 | 装饰元素 | 光线方向 |
| --- | --- | --- | --- | --- |
| `guofeng` 国风典雅 | 宋代风格茶室：深色木格栅窗、淡墨山水屏风、米色宣纸墙、深胡桃木茶台 | 居中偏下，约 30% | 白梅与青瓷小瓶、半合折扇、暗红印章、少量散茶 | 左上方木窗暖色侧光，低对比，暖金与墨绿 |
| `youth` 年轻潮流 | 珊瑚橙与青蓝大色块摄影棚、棋盘格地台、透明亚克力台阶 | 偏右下，约 50% | 透明气泡、铬银小球、几何纸片、黄蓝纸屑 | 右下方硬朗彩色逆光，高饱和、高光明快 |
| `minimal` 极简高级 | 浅暖灰与米白无缝背景、极简圆拱阴影、低矮浅色石材圆台 | 居中偏下，约 36% | 无花枝、无字画、无折扇，仅一条极细金属线 | 右上方大面积柔光，干净浅灰投影，中性偏暖 |

> 当前引导参数为 `image_size=960x1280`、`num_inference_steps=30`、`guidance_scale=9.0`。请求只传一张参考图（通过 `images` 数组的 Base64 data URL），不传浏览器本地路径，也不携带已下线的 `batch_size` 字段。当前底图的真实完整提示词与请求参数见 [v0.5 海报真实验证记录](tests/artifacts/v05-poster-verification.json)；较早的 v0.4 记录仍保留在 `tests/artifacts/kolors-poster-verification.json`。

### 中文文字排版

文字排版在服务端由 `poster_typography.py` 完成，输入是某款风格的 `base_image`、已确认产品信息（`name`、`category`、`colors`）以及当前保存的宣传标题和宣传语。目标、受众与其他宣传补充信息当前不排入海报。文字内容按四层处理：

| 图层 | 内容来源 | 作用 |
| --- | --- | --- |
| 辅助文字·产品名称 | `confirmedProduct.name` | 顶部小标题，点明产品 |
| 标题 | 当前 `currentPromo.title` | 视觉主标题，单行或动态换行 |
| 宣传语 | 当前 `currentPromo.slogan` | 正文说明，动态换行并控制在安全区内 |
| 辅助文字·产品信息 | `category · colors` | 底部信息行，如“陶瓷杯 · 白色、蓝色” |

三款风格使用不同但固定的字体、字号、颜色、对齐与装饰设置，页面“查看字体 / 字号 / 颜色 / 位置设置”面板会从服务端读取并展示这些设置：

| 风格 | 对齐与位置 | 字体（产品名称 / 标题 / 宣传语 / 产品信息） | 字号（px） | 颜色 | 装饰与安全区 |
| --- | --- | --- | --- | --- | --- |
| `guofeng` 国风典雅 | 顶部居中 | 思源黑体 / 站酷小薇体 / 站酷小薇体 / 思源黑体 | 20 / 64 / 26 / 17 | `#E8C58F` / `#F8EDDB` / `#F0E2CB` / `#DBC5A3` | 顶部深色渐变蒙层、金色细线；左右安全边距 80px |
| `youth` 年轻潮流 | 顶部左对齐 | 思源黑体 / 思源黑体 / 思源黑体 / 思源黑体 | 20 / 64 / 27 / 17 | `#161A2D` / `#131629` / `#1F2138` / `#1F2138` | 青色短横线；左右安全边距 64px |
| `minimal` 极简高级 | 顶部左对齐 | 思源黑体 / 思源黑体 / 思源黑体 / 思源黑体 | 17 / 54 / 23 / 16 | `#5B5449` / `#22211D` / `#4F4A42` / `#5B5449` | 细灰装饰线；左右安全边距 72px |

排版与保存规则：

1. **安全区优先**：以上默认值针对 960×1280 底图；文字区固定在顶部安全区（底部默认 y=404），真实成品文字底部约为 y=311、353、357。当前三款底图的产品主体从更下方开始，因此文字不遮挡产品。
2. **不截断**：标题与宣传语按实际字形宽度换行（动态规划平衡行宽），避免行首/行尾标点；超长文案会在同一安全区内自动缩小字号，缩小后仍放不下则返回 `POSTER_TYPESET_OVERFLOW`，不会把文字裁掉。
3. **清晰度与对比度**：每层绘制前检查背景对比度，标题阈值 3.0，宣传语和辅助文字阈值 4.5；同时检查字体是否覆盖全部字符。当前三张真实成品的最小对比度分别为 6.64、9.22、4.62，全部通过。
4. **字体与许可**：字体来自项目 `assets/fonts/`：Noto Sans SC（思源黑体，可变字重）与 ZCOOL XiaoWei（站酷小薇体），均为 SIL Open Font License 1.1；随项目提供 `OFL-NotoSansSC.txt` 与 `OFL-ZCOOLXiaoWei.txt`。风格标题缺字时从站酷小薇体回退到思源黑体；仍缺字则报 `POSTER_TYPESET_TEXT_UNSUPPORTED`，不绘制缺字方块。
5. **base 与 poster 对应**：`poster_image.base_image` 记录底图文件、相对路径、保存时间与 SHA-256；排版只读取底图，不移动、不覆盖 base 文件。重新生成底图会清除旧文字成品，旧的 base/poster 对应关系不会继续展示。
6. **重排时机**：修改宣传标题或宣传语后需要点击“重新排版文字”；只修改文案不会自动重排。产品字段修改会使确认失效，需重新确认产品信息后才能继续排版。当前参数为三套风格预设，可在页面查看；尚未提供逐项手动调节字体、字号、颜色、位置的控件。

### 视频素材与任务状态

视频状态保存在 `.runtime/video/state.json`，首帧参考图保存在 `.runtime/video/references/`，真实成品保存在 `outputs/videos/`。状态结构节选：

```json
{
  "version": 1,
  "updatedAt": "ISO 时间",
  "selection": {
    "style": "guofeng",
    "style_name": "国风典雅",
    "base_image": {
      "file": "guofeng-base.png",
      "relative_path": ".runtime/posters/guofeng-base.png",
      "sha256": "555e9ace……",
      "saved_at": "ISO 时间"
    },
    "reference_image": {
      "file": "guofeng-555e9ace60ee-720x1280.png",
      "relative_path": ".runtime/video/references/guofeng-555e9ace60ee-720x1280.png",
      "url": "/api/video/reference?v=...",
      "width": 720,
      "height": 1280,
      "media_type": "image/png",
      "sha256": "……",
      "source_width": 960,
      "source_height": 1280,
      "source_ratio": "3:4",
      "target_ratio": "9:16",
      "adaptation": {
        "method": "center-crop",
        "description": "保持产品比例，按 9:16 画幅居中裁切并等比例缩放；不拉伸产品。"
      },
      "source_base_image": {
        "file": "guofeng-base.png",
        "relative_path": ".runtime/posters/guofeng-base.png",
        "saved_at": "ISO 时间",
        "sha256": "555e9ace……"
      }
    },
    "prompt": "以参考图为首帧，生成一条 5 秒竖版 9:16 产品展示视频。……",
    "prompt_source": "auto | user",
    "prompt_updated_at": "ISO 时间或 null",
    "product_digest": "六个已确认产品字段的规范化 SHA-256"
  },
  "job": {
    "status": "idle | queued | processing | succeeded | failed",
    "request_id": "供应商返回的 requestId",
    "provider_status": "InQueue | InProgress | Succeed | Failed",
    "provider_reason": "供应商失败原因",
    "error": null,
    "params": {
      "model": "MiniMaxAI/MiniMax-H3",
      "duration": 5,
      "resolution": "480p",
      "ratio": "9:16"
    },
    "poll": {
      "attempts": 1,
      "consecutive_errors": 0,
      "last_error": null
    }
  },
  "output": {
    "request_id": "供应商返回的 requestId",
    "file": "guofeng-20261220-…….mp4",
    "relative_path": "outputs/videos/guofeng-20261220-…….mp4",
    "url": "/api/video/file?v=...",
    "media_type": "video/mp4",
    "bytes": 0,
    "sha256": "……",
    "saved_at": "ISO 时间"
  }
}
```

- **素材选择**：只读取所选风格海报的原始 `base_image`，不会使用带文字的 `poster_image`。`selection.base_image` 记录文件、路径、保存时间和哈希；页面来源摘要显示“原始底图”。
- **首帧适配**：当前底图为 3:4 竖图，视频输出为 9:16。后端使用 Pillow 居中裁切并等比缩放为 720×1280 PNG；不拉伸产品，也不修改、覆盖或移动原 `base_image`。`reference_image.source_base_image` 记录参考图与底图的对应关系，`adaptation.method` 记录 `center-crop`。参考图以 `data:image/png;base64,...` 形式随视频提交传给供应商，供应商可读取，浏览器不会获得 API Key。
- **提示词**：选择素材时自动生成完整提示词，包含已确认的产品名称、类别、外观、颜色、文化特征与卖点，并沿用所选海报风格；固定要求 5 秒竖版 9:16、完整产品中景开始、缓慢向前推进、一次短暂局部特写、再拉回完整产品，保持器型、比例、颜色、纹样与材质一致，不新增文字、字幕、logo、价格或品牌。提示词可在面板中修改，修改后约 650 毫秒防抖保存；生成任务进行中只读。
- **新鲜度保护**：`product_digest` 基于六个已确认产品字段；`base_image.sha256` 与 `saved_at` 用于比对当前底图。产品资料变化、确认失效、底图被替换或首帧缺失时，`GET /api/video` 会额外返回 `selection.stale` 与 `selection.stale_reasons`，页面显示“需重新选择”；视频提交接口会再次校验并返回 `VIDEO_SELECTION_STALE`，不会用过期素材生成。
- **任务状态**：`queued` 对应供应商 `InQueue`（页面“排队中”），`processing` 对应 `InProgress`（“生成中”），`succeeded` 对应 `Succeed`（“生成成功”），`failed` 对应 `Failed` 或提交/下载异常（“生成失败”）。后端在本机轮询任务，服务重启或页面重新请求 `GET /api/video` 时会恢复进行中的任务；前端也会在存在活动任务时定时刷新状态。
- **下载与保存**：供应商成功后，后端使用返回的视频 URL 下载成品，并原子保存为 `outputs/videos/<style>-<时间>.mp4`（检测为 WebM 时使用 `.webm`）；立即下载，避免供应商临时 URL 过期。失败时保留之前的 `output`，因此页面仍可播放和下载旧视频。`DELETE /api/video` 只清空视频素材/任务记录与首帧参考图，不删除 `outputs/videos` 中的成品。
- **界面**：未选素材时显示占位；选中后显示参考首帧与提示词；有成品时优先显示 `<video controls playsinline>`，支持播放、暂停、全屏与浏览器下载；面板还提供“生成宣传视频/重新生成视频”。生成中禁止重复提交、修改提示词或更换素材。页面状态、响应与状态文件均不保存 API Key。

## 架构与数据流

```text
浏览器 index.html + assets/js/app.js
  │  上传图片：校验、预览、POST /api/product-profile/image
  │  编辑产品/宣传字段：防抖 PUT /api/product-profile
  │  点击“识别产品信息”：
  │    1) POST /api/recognize（图片 Base64 → 六项产品字段）
  │    2) 按需 POST /api/promo-draft（产品字段 → 四个宣传字段）
  │  点击“生成宣传初稿”：POST /api/promo-draft（手动覆盖）
  │  点击“生成海报底图”：按 guofeng → youth → minimal 依次 POST /api/posters/generate
  │  点击“生成文字海报 / 重新排版文字”：按 guofeng → youth → minimal 依次 POST /api/posters/typeset
  │  点击“选作视频素材”：POST /api/video/select（读取所选原始底图并生成 9:16 首帧与提示词）
  │  修改视频提示词：PUT /api/video/prompt；存在活动任务时 GET /api/video 轮询
  │  点击“生成宣传视频”：POST /api/video/generate（真实提交 SiliconFlow MiniMax-H3）
  ▼
server.py（Python 静态服务器 + 接口代理 + 本机持久化 + 本地限流 + 文字排版 + 视频任务轮询/下载）
  │  .runtime/dsh-bridge.json（baseUrl、随机令牌，不通过静态路径公开）
  │  .runtime/product-profile.json + product-image.bin
  │  .runtime/posters/state.json + <style>-base.png + <style>-poster.png
  │  .runtime/video/state.json + references/<style>-<basehash12>-720x1280.png
  │  outputs/videos/<style>-<时间>.mp4（供应商成功后自动下载保存）
  │  .runtime/siliconflow-rate.json（滚动 60 秒与每日成功张数）
  │  SILICONFLOW_API_KEY 从环境变量或项目 .env 读取，不写前端、不写日志
  │  assets/fonts/：Noto Sans SC、ZCOOL XiaoWei（均 SIL OFL 1.1）与许可文件
  │
  ├─ 识别/宣传：本机 DSH 桥接 → DSH Host 插件（dsh-bridge/）
  │    ctx.attachments.saveImage() 校验并保存识别用图片
  │    ctx.agentDefaultModel.currentSelection() 读取 DSH 当前默认模型
  │    ctx.llm.resolveModelInfo() / ctx.llm.stream() 调用当前模型
  │    → DSH 当前默认的 DeepSeek 多模态模型（本机当前 deepseek-account / deepseek-flash）
  │
  ├─ 海报底图：POST https://api.siliconflow.cn/v1/images/generations
       模型 Kwai-Kolors/Kolors；prompt/negative_prompt + 单张参考图 Base64 data URL
       image_size=960x1280、num_inference_steps=30、guidance_scale=9.0
       返回的图片 URL 由后端下载，校验后保存为 base_image
  │
  ├─ 文字排版：本机 Pillow + FreeType（不访问网络）
        poster_typography.render_poster(base_bytes, style, copy, product)
        使用 assets/fonts 中的 OFL 字体；四层文字；写出 poster_image 并记录检查结果
  │
  └─ 视频生成：POST https://api.siliconflow.cn/v1/video/submit
       模型 MiniMaxAI/MiniMax-H3；duration=5、resolution=480p、ratio=9:16
       images=[{ "url": "data:image/png;base64,...", "role": "first_frame" }]
       后端每 5 秒 POST /v1/video/status 查询 requestId
       供应商 Succeed 后立即下载视频 URL，原子保存到 outputs/videos
```

- 浏览器不保存或接触任何模型密钥。DSH 模型账号由 DSH 管理；`SILICONFLOW_API_KEY` 仅由 `server.py` 从环境变量或项目根目录 `.env` 读取，不通过静态资源、接口响应或日志暴露。
- 图片在选择/上传时即保存到本机工作台；只有点击“识别产品信息”时才随识别请求发送到 DSH 附件存储和当前模型提供方。生成海报底图时，参考图片会作为 Base64 data URL 发送给 SiliconFlow 的图片生成接口；请确认这一数据使用范围。文字排版只在本机读取 `base_image`、产品资料和宣传文案，不访问外网。
- 宣传初稿只发送产品文本字段，不发送图片；提示词明确要求不能把 `needsReview: true` 或空字段当确定事实，不编造品牌、历史、产地、工艺、认证或功效。
- 底图主按钮由前端按 `guofeng`、`youth`、`minimal` 顺序逐个发起请求，上一款响应并保存后才发下一款；`server.py` 的 `POSTER_GENERATION_LOCK` 也会串行处理并发请求。本地限流达到滚动 60 秒 2 张上限时会先等待窗口释放，第三个请求通常需要等约 1 分钟；每日成功张数达到 400 后返回 `SILICONFLOW_DAILY_LIMIT`。文字排版也按三款顺序逐个在本机渲染，但不占用 SiliconFlow 限流额度，也不需要 API Key。
- 文字排版请求前，前端会先保存当前产品资料与宣传文案，再锁定字段和按钮，随后逐个调用 `POST /api/posters/typeset`；每款渲染成功后立即写入 `poster_image`，某款失败时保留该风格旧成品并显示失败风格与具体原因。
- 桥接路由只接受本机回环地址与随机访问令牌；发现文件、产品资料、产品图片、海报状态、`.env`、源码与测试均不在静态服务白名单内。
- DSH 重启或更换端口后，插件会重写发现文件；`server.py` 每次请求重新读取，不需要重启工作台服务。
- 视频生成由 `POST /api/video/generate` 在用户点击后发起真实网络请求；后端用 `VIDEO_SUBMIT_LOCK` 把提示词保存、素材选择与任务提交串行化，用状态锁保护本机 JSON。进行中的任务由一个本机后台轮询线程查询供应商并下载，页面轮询只读取本机状态。视频 URL 与视频文件接口只接受工作台本机保存的成品，不代理任意外部 URL。

## 快速开始

### 依赖

- Python 3.10 及以上（本次在 Python 3.14.0 上验证）；海报生成、文字排版与视频首帧适配都需要 Pillow，文字排版另需 fontTools，版本见 [requirements.txt](requirements.txt)。
- 项目级 MCP 服务器 [creative_server.py](creative_server.py) 另需 `mcp` 1.x（使用 FastMCP 与 `Context.elicit`，本机验证版本 `mcp==1.27.0`，`requirements.txt` 要求 `mcp>=1.27.0`）；同时显式列出 `anyio`、`pydantic`。
- 项目已内置中文字体 `assets/fonts/NotoSansSC-Variable.ttf` 与 `assets/fonts/ZCOOLXiaoWei-Regular.ttf`（均 SIL OFL 1.1）及许可文本，无需另装系统字体。
- 正在运行的 DSH，并且已登录可用的 DeepSeek 账号。
- DSH 当前默认模型为支持图片输入的 DeepSeek 模型（本机当前为 `deepseek-account` / `deepseek-flash`）。
- 已在本机 DSH 中安装并启用识别桥接插件 `dsh-bridge/`（当前桌面 Profile 已安装并处于 `applied` 状态）。
- 一个可用的 SiliconFlow API Key（用于 `Kwai-Kolors/Kolors` 与 `MiniMaxAI/MiniMax-H3`），以及可访问 `https://api.siliconflow.cn` 的网络。视频生成只在用户点击后发起真实请求，参考图会以 Base64 data URL 发送给 SiliconFlow。

### 启动

```powershell
cd "D:\deepseek harness\projects\P04-creative"
python -m pip install -r requirements.txt
python server.py
```

访问：

- 工作台：<http://127.0.0.1:8000/>
- 健康检查：<http://127.0.0.1:8000/api/health>
- 识别服务状态：<http://127.0.0.1:8000/api/recognition/status>

停止服务：终端按 `Ctrl+C`。更换端口：`python server.py --port 8010`。启动时终端会打印识别桥接发现状态、“海报生图：已配置/未配置”、“海报文字排版：已配置/不可用”和“视频生成：MiniMax-H3 … 已接入（5 秒 / 480p / 9:16，API Key 已配置/未配置，保存到 outputs/videos）”提示（不打印 Key）；页面重新聚焦或再次操作时会重新检查识别连接。

### 配置海报与视频 API Key

后端只在服务端读取 Key，前端页面、接口响应和日志都不会包含 Key。支持两种配置方式，环境变量优先：

1. **项目根目录 `.env`**：复制 [.env.example](.env.example) 为 `.env`，填写：

   ```dotenv
   SILICONFLOW_API_KEY=你的 Key
   ```

   `.env` 已在 `.gitignore` 中，不要提交、截图或分享；`.env.example` 只包含空值占位。

2. **系统环境变量**：在启动 `server.py` 前设置 `SILICONFLOW_API_KEY`。

`server.py` 每次生成请求都会重新读取 Key。首次打开工作台会读取海报与视频配置摘要；如果服务运行期间重新配置了 Key，请刷新页面后再点击海报底图或视频生成。同一个 `SILICONFLOW_API_KEY` 同时用于 `Kwai-Kolors/Kolors` 海报底图与 `MiniMaxAI/MiniMax-H3` 视频生成；文字排版和视频首帧适配不需要该 Key。Key 缺失时，底图与视频提交接口返回 `SILICONFLOW_API_KEY_MISSING` 并提示到项目根目录 `.env` 中配置。真实底图与视频调用会在 SiliconFlow 账户产生用量，请按平台实际计费规则使用。

### 安装识别桥接插件

桥接插件位于 [dsh-bridge/](dsh-bridge/)，是 Host-only DSH bundle，使用内置 `llm`、`attachments`、`agentDefaultModel` 与 `webServer` 服务，不依赖额外 npm 包。当前桌面 Profile 已通过插件管理能力安装并启用。换用其他 Profile 时，请用 DSH 插件管理界面选择本目录安装，不要手工编辑 Profile 的 `package.json` 或 `cordis.patch.yml`。

`dsh-creative 0.1.2` 起，同一份桥接代码也内置在主组合包的 `dsh-creative/bridge` 子路径中（宿主行 ID `dsh-creative-bridge`），安装并启用主组合包后不再需要单独启用 `dsh-bridge/`。两种方式不要同时启用，以免重复注册 `/_ai-creative` 路由。桥接发现文件现在默认写入数据目录 `.runtime/dsh-bridge.json`，网页端也会兼容读取项目目录的 `.runtime/dsh-bridge.json`。

插件注册本机路由：

- `GET /_ai-creative/health`
- `POST /_ai-creative/recognize`
- `POST /_ai-creative/promo-draft`

插件版本仍为 `0.2.0`（包元数据未变），但代码与说明已包含宣传初稿路由。海报生图与视频生成都不经过该插件，而是由 `server.py` 直接调用 SiliconFlow；因此启用识别桥接插件不等于配置 `SILICONFLOW_API_KEY`。详情见 [dsh-bridge/README.md](dsh-bridge/README.md)。

## 使用说明

### 1. 图片上传

1. 点击或拖拽上传 JPG、PNG、WebP 图片，最大 10 MB。
2. 成功后显示预览、文件名、格式、尺寸、大小，并提供“重新上传”“移除”。
3. 上传成功即保存图片到 `.runtime/`；刷新页面后仍可恢复预览与后续识别。
4. 更换图片时，旧的原始识别结果、确认结果、统一数据和宣传初稿记录会被清除，“需确认”标记全部收起；当前产品字段与宣传内容保留。移除图片同理。

### 2. 识别产品信息并生成宣传初稿

1. 上传图片后点击“识别产品信息”按钮。按钮副标题为“识图 · 填字段 · 写初稿”。
2. **未上传图片时**不会发起模型请求，页面提示“请先上传产品图片”。
3. **进行中**：按钮禁用并显示旋转状态、阶段徽标和“正在理解图片内容…/正在生成宣传初稿…”说明；字段锁定，避免生成过程中数据分叉。
4. **产品识别成功后**：
   - 六个产品字段按模型结果回填；
   - 每个字段依据 `needsReview` 显示可点击的“需确认”按钮与琥珀色高亮；
   - 进入“待人工确认”“待补全”或“待确认”等状态；
   - 原始识别结果立即原样保存。
5. **宣传初稿**：若宣传字段为空或仍为上次 AI 初稿，自动生成并填入标题、宣传语、目标受众、其他宣传补充信息四个字段。模型失败时产品识别结果仍保留，可稍后重试初稿生成。
6. 如果用户已经手动修改过宣传字段，新的识别会保留手动内容，并提示“已保留手动编辑的宣传内容”；这时可手动点击“重新生成宣传初稿”覆盖。

### 3. 人工复核与产品确认

1. 点击某个字段旁的“需确认”：
   - 字段非空时，接受当前值并清除该字段的标记；
   - 字段为空时，不会确认空值，焦点会回到输入框并提示先填写。
   - 直接修改字段也会在内容非空后清除该字段的标记。
2. 点击“确认产品信息”：
   - 若存在未填写或仍标记“需确认”的字段，会列出具体字段并阻止确认，聚焦第一个问题字段；
   - 六项全部非空且都无“需确认”标记时，产品信息确认成功，按钮变为“产品信息已确认”并禁用，状态变为“已确认”；
   - 服务端同时保存 `confirmedProduct` 并生成 `unified` 统一产品数据。
3. 确认后再次修改任意产品字段，确认立即失效（状态“待重新确认”），服务端保存时清除已确认与统一数据；修改完成后需重新点击确认。
4. 确认后修改宣传字段不会使产品确认失效；保存后统一数据里的 `promo` 会随之更新。

### 4. 宣传内容与重新生成

- 宣传区包含四个可编辑字段：宣传标题、宣传语、目标受众、其他宣传补充信息。
- 手动编辑任一宣传字段后，状态显示“已手动修改”，`promoOwnership` 变为 `user`，刷新后保留。
- 点击“重新生成宣传初稿”（文案为空时为“生成宣传初稿”）会基于当前产品资料调用模型并覆盖当前四个宣传字段；成功时状态变为“AI 初稿”。
- 手动生成也会保留已确认产品信息，并更新统一产品数据中的宣传内容。

### 5. 数据管理面板

宣传内容下方有“数据管理”卡片，分别显示：

1. **原始识别结果**：是否已保存、识别时间、模型；原样保留，不随编辑改变。
2. **当前产品资料**：保存状态与最近保存时间；保存失败时显示“保存失败”和“重试保存”。
3. **已确认产品信息**：未确认/待确认/待重新确认/已确认及确认时间。
4. **统一产品数据**：是否已生成；确认后才生成，保留供后续步骤与视频使用。

可展开“查看当前产品数据快照”，查看包含原始识别、当前资料、确认快照、统一数据与图片摘要的 JSON。字段每次输入后会防抖约 350 毫秒自动保存；产品确认、失效、宣传生成和图片变更也会写入本机。页面刷新后自动恢复全部可恢复内容。

### 6. 三款海报底图生成

1. **前置条件**：六项产品信息均已填写并确认，且本机仍有保存的产品图片。条件不满足时点击“生成海报底图”会显示“暂时无法生成海报底图”并说明缺少什么，不会发起生图请求。
2. **主按钮**：点击“生成海报底图”（副标题为“Kolors · 依次生成三款底图”）后，按 `guofeng` → `youth` → `minimal` 依次调用后端 `POST /api/posters/generate`。
3. **逐款保存**：上一款请求成功返回并完成 `base_image` 保存后，才会发起下一款；生成期间按钮显示“生成中…”，字段锁定，避免资料在生成中途变化。
4. **限流等待**：每个 Key 在本机滚动 60 秒内最多发起 2 个生图请求；达到上限时服务端会等待窗口释放，因此三款连续生成时第三款通常需要额外等待约 1 分钟。每日成功保存 400 张后返回当天上限错误。等待期间页面保持生成状态并提示限流原因。
5. **卡片预览**：创意生成区展示三张风格卡片（国风典雅 / 年轻潮流 / 极简高级）。有文字成品时主图优先显示 `poster_image`，没有成品时显示 `base_image`；刷新页面后从 `/api/posters` 恢复。
6. **重新生成**：每张卡片有“重新生成”按钮，只生成对应风格；即使已有底图，也可以单独重试。失败时保留该风格上一次成功的 `base_image` 和旧文字成品，卡片与提示区会显示失败风格和具体原因。重新生成成功后，该风格旧 `poster_image` 会被清除并删除旧成品文件；对应卡片回退显示新底图，需要重新排版、下载按钮才会重新启用。
7. **部分失败**：主按钮生成时若某一款失败，其他款继续按顺序尝试（鉴权、缺少 Key、每日上限等全局错误会停止后续请求）；已成功的底图保留，提示区逐条列出失败风格。若全部成功，提示区显示“三款海报底图已生成”。
8. **本步骤边界**：只生成和保存原始底图 `base_image`；不会在本步骤调用字体排版。图片中可能出现 SiliconFlow 平台默认的“AI 生成”字样，未显式关闭平台水印。

### 7. 中文文字海报生成、预览与下载

1. **前置条件**：三款 `base_image` 均已生成；产品信息已确认；当前宣传标题和宣传语非空；“海报文字排版”依赖可用。底部“生成文字海报”按钮会在底图未齐、产品待确认或依赖缺失时禁用；标题或宣传语为空时点击会明确提示先填写。排版不需要 `SILICONFLOW_API_KEY`。
2. **点击与保存**：点击“生成文字海报”（已有成品时为“重新排版文字”，部分成品时为“继续文字排版”）后，页面会先保存当前产品资料和宣传文案，再锁定字段与按钮，然后按 `guofeng` → `youth` → `minimal` 依次调用 `POST /api/posters/typeset`。等待期间按钮显示“排版中…”，提示区显示当前排版风格。
3. **排版内容**：主标题、宣传语、产品名称、产品信息四层文字；产品信息为“类别 · 颜色”。目标受众和其他宣传补充信息不进入海报。详细样式见上文“中文文字排版”。
4. **保留底图与对应关系**：每款只读取对应 `base_image` 并另存为 `<style>-poster.png`，不覆盖底图；`poster_image.base_image` 记录底图哈希。排版成功后卡片立即显示成品，下载按钮启用。
5. **失败处理**：单款排版失败时保留该风格旧 `poster_image`（文件也不删除），提示区列出失败风格和原因，卡片可继续查看旧成品；可以修正文案或依赖后点击“重试文字排版”。底图生成失败同样不会清空旧成品。
6. **重新排版**：修改宣传标题或宣传语后需手动点击“重新排版文字”；页面不会自动重排。重新生成某款底图会使该风格旧文字成品失效并被清除。
7. **预览与下载**：卡片主图显示 `poster_image`，下载按钮下载最终 PNG。下载由浏览器读取 `/api/posters/image?style=<style>&kind=poster&v=...` 后触发“另存为”，文件名分别为 `<style>-poster.png`；本次真实验证中三份下载文件与运行时成品哈希一致。当前没有单张底图下载按钮，底图仍保存在本机并通过 API 提供。
8. **设置查看**：创意生成区“查看字体 / 字号 / 颜色 / 位置设置”面板展示三款风格的默认设置、每层字重和行高，并标注字体许可。设置目前是三套固定预设，尚未提供逐项手动调节控件。

### 8. 视频

1. **前置条件**：六项产品信息已确认；所选风格存在真实 `base_image`；`Pillow` 可用；`SILICONFLOW_API_KEY` 已配置（可先选择和编辑提示词，但缺少 Key 时无法提交）。产品未确认或底图未生成时，三张海报卡片上的“选作视频素材”按钮禁用，并显示原因。
2. **选择素材**：点击任一张海报卡片上的“选作视频素材”（已选卡片显示“重新选择素材”）。页面调用 `POST /api/video/select`；后端只读取该风格的原始底图，居中裁切并等比缩放为 720×1280 PNG，自动生成包含产品事实与所选海报风格的提示词。成功后，右侧“宣传视频”区域显示 9:16 首帧参考图、素材来源和提示词；顶部视频按钮状态变为“可生成”。
3. **编辑提示词**：视频提示词是文本框，可修改；最多 2000 字符，自动保存（约 650 毫秒防抖）。提示词来源显示“自动生成，可修改”或“已手动修改，可继续编辑”。生成任务进行中只读。修改提示词不会自动替换成品。
4. **提交真实任务**：点击右侧“生成宣传视频”或顶部同名按钮。**只有这次用户点击才会向 SiliconFlow 提交真实视频任务**；前端会先等待正在保存的提示词完成，再把当前文本传给 `POST /api/video/generate`。后端先校验产品或底图是否过期、检查首帧文件，然后以 `MiniMaxAI/MiniMax-H3`、5 秒、480p、9:16、首帧 `first_frame` 提交。页面与终端可能显示提交中；没有模拟或预置视频回退。
5. **状态与 requestId**：供应商返回的 `requestId` 会保存并在右侧提示中显示。后端状态映射为：`InQueue` → 排队中、`InProgress` → 生成中、`Succeed` → 生成成功、`Failed` → 生成失败。任务进行中禁止重复提交、修改提示词或更换素材；后端每 5 秒查询一次状态，连续查询失败或超时会记录失败原因。服务重启后会恢复未结束任务的轮询，刷新页面也会恢复任务状态。
6. **自动下载与保存**：供应商成功后，后端立即下载视频 URL（避免临时地址过期），校验媒体类型、计算 SHA-256 并原子保存到项目根目录 `outputs/videos/<style>-<时间>.mp4`（WebM 为 `.webm`）。页面右侧用 `<video controls playsinline preload="metadata">` 替换占位，支持播放、暂停、全屏；成品路径和大小显示在面板下方。浏览器“下载视频”按钮再读取 `/api/video/file` 另存到本机；视频文件接口支持 `HEAD` 与单段 `Range`（206/416），便于播放器跳转。
7. **重新生成**：已有成品时按钮显示“重新生成视频”。重新生成期间旧视频仍保留并显示加载遮罩；成功会替换成品，失败会保留旧成品并在提示区显示具体失败原因，另可从素材卡片重新选择。
8. **失败与过期**：可见的具体原因来自供应商 `reason`、后端错误码或请求错误；例如缺少 Key、产品未确认、底图已更新、视频任务超时、下载失败等。收到底图或产品变化后，页面显示“需重新选择”；过期素材不会提交。`GET /api/video` 会返回 `selection.stale`、`selection.stale_reasons`、当前任务和成品。
9. **重置**：`DELETE /api/video` 只清空素材/任务记录与首帧参考图（供测试与接口重置使用，不提供页面按钮），不删除 `outputs/videos` 中已保存的成品。页面不会自动播放声音，也不会自动伪造成功状态。

## 接口

### 页面与识别接口

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `GET` | `/api/health` | 健康检查；返回版本 `0.6.0`、识别/宣传初稿/海报/文字排版/视频能力状态、海报与视频配置摘要及桥接配置状态 |
| `GET` | `/api/recognition/status` | 检查 DSH 桥接连接与当前模型提供方/模型 ID |
| `POST` | `/api/recognize` | 识别产品图片；返回 `fields` 与 `meta` |
| `POST` | `/api/promo-draft` | 根据当前产品字段生成四个宣传字段 |
| `GET` | `/api/product-profile` | 读取当前产品资料档案 |
| `PUT` | `/api/product-profile` | 保存原始识别、当前产品、当前宣传、宣传初稿、所有权与确认信息 |
| `DELETE` | `/api/product-profile` | 清空产品资料与图片（验收隔离用，不提供界面按钮） |
| `POST` | `/api/product-profile/image` | 保存产品图片并清除图片绑定的识别/确认/初稿数据 |
| `GET` | `/api/product-profile/image` | 返回保存的产品图片字节 |
| `DELETE` | `/api/product-profile/image` | 移除产品图片并清除图片绑定数据 |
| `GET` | `/api/posters` | 读取三款海报状态、风格列表、模型/尺寸/步数/引导系数、本地限流摘要、排版字体与风格设置摘要；不返回 Key |
| `POST` | `/api/posters/generate` | 按 `{ "style": "guofeng" | "youth" | "minimal" }` 生成一款底图并保存 |
| `POST` | `/api/posters/typeset` | 按 `{ "style": "guofeng" | "youth" | "minimal" }` 在服务端生成文字海报并保存 `poster_image` |
| `GET` | `/api/posters/image?style=<style>&kind=base` | 返回已保存的海报底图字节 |
| `GET` | `/api/posters/image?style=<style>&kind=poster` | 返回已保存的文字海报字节；无成品时返回 404 |
| `DELETE` | `/api/posters` | 清空三款海报记录、底图与文字成品文件（测试/重置用，不提供界面按钮） |
| `GET` | `/api/video` | 读取视频素材、提示词、当前任务、成品与视频配置摘要；不返回 Key |
| `POST` | `/api/video/select` | 按 `{ "style": "guofeng" | "youth" | "minimal" }` 选择视频素材，生成 9:16 首帧与自动提示词 |
| `PUT` | `/api/video/prompt` | 保存用户修改的视频提示词；任务进行中返回 `VIDEO_JOB_ACTIVE` |
| `POST` | `/api/video/generate` | 用户点击后提交真实 `MiniMax-H3` 视频任务；返回 `requestId` 与最新状态 |
| `GET` | `/api/video/reference` | 返回所选素材的 9:16 首帧参考图字节；支持 `HEAD` |
| `GET` | `/api/video/file` | 返回已保存的视频成品；支持 `HEAD` 与单段 Range |
| `DELETE` | `/api/video` | 清空视频素材/任务记录与首帧参考图，不删除 `outputs/videos` 成品（测试/重置用，不提供界面按钮） |

### `PUT /api/product-profile`

请求体必须且只能包含：

```json
{
  "originalRecognition": null,
  "currentProduct": {
    "name": { "value": "", "needsReview": true },
    "category": { "value": "陶瓷杯", "needsReview": true },
    "appearance": { "value": "……", "needsReview": false },
    "colors": { "value": "白色、蓝色", "needsReview": false },
    "culture": { "value": "……", "needsReview": true },
    "sellingPoints": { "value": "……", "needsReview": true }
  },
  "currentPromo": {
    "title": "白底蓝花，一杯清雅",
    "slogan": "……",
    "audience": "……",
    "extra": "……"
  },
  "promoDraft": null,
  "promoOwnership": "auto",
  "confirmedProduct": null
}
```

成功响应为 `{ "ok": true, "profile": { ... } }`。`image` 与 `unified` 由服务端管理，客户端不可写入。若提供了 `confirmedProduct` 但其字段与当前产品资料不一致、含空值或仍带 `needsReview`，接口会返回 `409 PROFILE_CONFLICT`（或 `400 INVALID_PROFILE`）。产品图片需要另行通过图片接口上传。

### `POST /api/promo-draft`

请求体为 `{ "product": { ...六项含 value 与 needsReview 的字段... } }`；至少一项产品信息非空，否则返回 `400 NO_PRODUCT_INFO`。成功响应：

```json
{
  "ok": true,
  "fields": {
    "title": "白底蓝花，一杯清雅",
    "slogan": "……",
    "audience": "……",
    "extra": "……"
  },
  "meta": {
    "provider": "deepseek-account",
    "model": "deepseek-flash",
    "reasoningEffort": "off",
    "latencyMs": 1200
  }
}
```

### 识别结果格式

`POST /api/recognize` 的请求体与成功响应沿用了 v0.2 的结构：每个产品字段包含 `value`（字符串）和 `needsReview`（布尔值），`meta` 包含模型信息。当前 `POST /api/recognize` 仍要求 `image.mediaType` 与内容检测结果一致；图片接口的请求还包含 `width` 与 `height`。

### 海报接口

`POST /api/posters/generate` 的请求体只有风格键：

```json
{ "style": "guofeng" }
```

服务端会重新读取当前已确认的产品快照和保存的产品图片；缺少确认信息或图片时返回 `409 POSTER_PREREQUISITES_MISSING`。成功时返回：

```json
{
  "ok": true,
  "style": "guofeng",
  "poster": {
    "name": "国风典雅",
    "status": "ready",
    "base_image": { "相对路径与元数据": "……" },
    "poster_image": null,
    "last_attempt": { "请求参数与供应商状态": "……" }
  },
  "posters": { "version": 1, "updatedAt": "……", "styles": {} },
  "generation": {
    "provider": "siliconflow",
    "model": "Kwai-Kolors/Kolors",
    "image_size": "960x1280",
    "num_inference_steps": 30,
    "guidance_scale": 9.0,
    "api_key_configured": true,
    "rate_limit": { "used_today": 1, "remaining_today": 399 },
    "styles": []
  },
  "provider_status": 200
}
```

实际发送给 SiliconFlow 的请求参数保存在 `poster.last_attempt.request_parameters`（包含完整 `prompt`、`negative_prompt`、模型、尺寸、步数、引导系数和参考图摘要）。参考图来自 `.runtime/product-image.bin`，以 Base64 data URL 放入 `images[0].url`；浏览器不会获得该 Base64 或 API Key。接口不会在状态、响应或日志中返回 Key。

底图生成成功时，如果该风格已经存在文字成品，服务端会清除旧的 `poster_image` 与 `typeset` 状态、删除旧成品文件，然后写入新底图；所以新底图的成功响应中 `poster_image` 为 `null`，文字排版需要重新点击。

如果某款失败，HTTP 状态为对应错误状态（例如 502、429、503 或 504），响应包含 `error`、当前 `posters` 与 `generation`（若可读取）；该风格的 `base_image` 保留旧值，`status` 改为 `error`，失败原因和供应商 HTTP 状态写入 `last_attempt` 与 `error`。常见的海报错误码包括 `INVALID_POSTER_STYLE`、`SILICONFLOW_API_KEY_MISSING`、`POSTER_PREREQUISITES_MISSING`、`SILICONFLOW_AUTH_FAILED`、`SILICONFLOW_PROVIDER_RATE_LIMITED`、`SILICONFLOW_REQUEST_REJECTED`、`SILICONFLOW_SERVICE_ERROR`、`SILICONFLOW_TIMEOUT`、`SILICONFLOW_UNAVAILABLE`、`SILICONFLOW_INVALID_RESPONSE`、`POSTER_IMAGE_DOWNLOAD_FAILED`、`POSTER_SAVE_FAILED`、`POSTER_STATE_IO_ERROR` 与 `SILICONFLOW_DAILY_LIMIT`。

`GET /api/posters` 返回同一份海报状态、模型配置和本地限流摘要；`GET /api/posters/image?style=<style>&kind=base` 返回底图字节，`kind=poster` 返回文字成品字节（没有成品时返回 `404 POSTER_IMAGE_NOT_FOUND`）。`DELETE /api/posters` 用于测试重置，会删除三款记录、底图和文字成品文件，不提供页面按钮。

### 文字排版接口

`POST /api/posters/typeset` 的请求体只有风格键：

```json
{ "style": "guofeng" }
```

它读取该风格当前 `base_image`、当前已确认产品信息，以及当前保存的 `currentPromo.title` 与 `currentPromo.slogan`。缺少底图、产品确认或标题/宣传语时返回 `409 POSTER_TYPESET_PREREQUISITES_MISSING`；未知风格返回 `400 INVALID_POSTER_STYLE`。排版完全在本机进行，不调用 SiliconFlow，也不需要 API Key。成功时返回：

```json
{
  "ok": true,
  "style": "guofeng",
  "poster": {
    "name": "国风典雅",
    "base_image": { "……": "原底图，保持不变" },
    "poster_image": {
      "file": "guofeng-poster.png",
      "relative_path": ".runtime/posters/guofeng-poster.png",
      "width": 960,
      "height": 1280,
      "media_type": "image/png",
      "sha256": "……",
      "base_image": { "file": "guofeng-base.png", "sha256": "……" }
    },
    "typeset": { "status": "ready", "error": null, "last_attempt": { "……": "完整排版设置与检查" } }
  },
  "posters": { "version": 1, "updatedAt": "……", "styles": {} },
  "generation": { "typography": { "available": true, "engine": "Pillow 11.3.0 + FreeType", "fonts": [], "styles": {} } },
  "typography": {
    "style_key": "guofeng",
    "engine": "Pillow 11.3.0 + FreeType",
    "fit_scale": 1.0,
    "safe_zone": { "left": 80, "right": 880, "top": 0, "bottom": 404 },
    "bottom": 311,
    "checks": { "all_text_supported": true, "all_contrast_passed": true, "min_contrast": 6.64, "text_layers": [], "fonts_used": [] },
    "elements": []
  }
}
```

`typography` 是本次排版的完整设置与检查结果，同时保存到该风格的 `typeset.last_attempt.typography`；`poster_image.typography` 只保存引擎、自动缩放系数、最小对比度和完整性布尔值摘要。排版失败时返回对应 HTTP 状态，响应包含 `error`、当前 `posters` 与 `generation`，旧 `poster_image` 与旧成品文件保留。文字排版错误码包括 `POSTER_TYPESET_PREREQUISITES_MISSING`、`POSTER_TYPESET_UNAVAILABLE`、`POSTER_TYPESET_FONT_MISSING`、`POSTER_TYPESET_IMAGE_INVALID`、`POSTER_TYPESET_TEXT_UNSUPPORTED`、`POSTER_TYPESET_OVERFLOW`、`POSTER_TYPESET_RENDER_FAILED`、`POSTER_TYPESET_SAVE_FAILED`、`POSTER_STATE_IO_ERROR` 与 `INVALID_POSTER_STYLE`。`GET /api/posters` 的 `generation.typography` 字段返回三款风格的字体/字号/颜色/位置设置，供页面展示。

### 视频接口

视频提交与状态查询按 SiliconFlow 官方 API 形状实现：[视频提交](https://docs.siliconflow.cn/docs/api/video-submit-post)、[视频状态](https://docs.siliconflow.cn/docs/api/video-status-post)、[视频能力说明](https://docs.siliconflow.cn/docs/userguide/capabilities/video)。当前固定使用 `MiniMaxAI/MiniMax-H3`，参数为 `duration=5`、`resolution=480p`、`ratio=9:16`；参考图放在 `images[0]`，`role` 为 `first_frame`，值为 PNG 的 Base64 data URL。提交成功由供应商返回 `requestId`，随后由后端轮询状态；不会并行提交第二个活动任务。

`POST /api/video/select` 请求为 `{ "style": "guofeng" | "youth" | "minimal" }`，成功返回 `{ "ok": true, "video": ..., "generation": ... }`，其中 `video.selection` 包含自动提示词、首帧和来源底图；`generation` 摘要包含模型、时长、分辨率、画幅、保存目录与 `api_key_configured` 布尔值。缺少产品确认、底图或首帧依赖时返回 `409 VIDEO_PREREQUISITES_MISSING`；未知风格返回 `400 INVALID_POSTER_STYLE`；活动任务期间返回 `409 VIDEO_JOB_ACTIVE`。

`PUT /api/video/prompt` 请求为 `{ "prompt": "..." }`；提示词去除首尾空白后要求非空、不超过 2000 字符，成功保存为 `prompt_source: "user"`。生成中返回 `VIDEO_JOB_ACTIVE`，缺少选择返回 `VIDEO_PREREQUISITES_MISSING`。

`POST /api/video/generate` 请求可为 `{ "prompt": "..." }` 或 `{}`（使用已保存的提示词）。成功响应：

```json
{
  "ok": true,
  "requestId": "供应商 requestId",
  "video": {
    "selection": { "style": "guofeng", "prompt": "...", "prompt_source": "user" },
    "job": {
      "status": "queued",
      "request_id": "供应商 requestId",
      "provider_status": "InQueue",
      "error": null
    },
    "output": null
  },
  "generation": {
    "available": true,
    "model": "MiniMaxAI/MiniMax-H3",
    "duration": 5,
    "resolution": "480p",
    "ratio": "9:16",
    "output_directory": "outputs/videos",
    "api_key_configured": true
  }
}
```

任务状态写入同一视频状态；在 `GET /api/video` 返回时，`selection.stale` 与 `selection.stale_reasons` 是根据当前产品确认与当前底图即时计算的新鲜度，不是持久字段。`GET /api/video/file` 返回已保存成品，支持 `HEAD` 与单个 `Range: bytes=...`：正常 `200/206`，无效范围 `416`；`GET /api/video/reference` 返回首帧 PNG。视频文件与参考图接口只使用本机已记录的文件路径，不能用于代理外部视频 URL。

视频常见错误码包括 `VIDEO_PREREQUISITES_MISSING`、`VIDEO_SELECTION_STALE`、`VIDEO_JOB_ACTIVE`、`INVALID_VIDEO_PROMPT`、`VIDEO_REFERENCE_RENDER_FAILED`、`VIDEO_REFERENCE_SAVE_FAILED`、`SILICONFLOW_API_KEY_MISSING`、`SILICONFLOW_AUTH_FAILED`、`SILICONFLOW_REQUEST_REJECTED`、`SILICONFLOW_PROVIDER_RATE_LIMITED`、`SILICONFLOW_SERVICE_ERROR`、`SILICONFLOW_TIMEOUT`、`SILICONFLOW_UNAVAILABLE`、`VIDEO_INVALID_RESPONSE`、`VIDEO_PROVIDER_FAILED`、`VIDEO_PROVIDER_STATUS_INVALID`、`VIDEO_STATUS_INVALID_RESPONSE`、`VIDEO_DOWNLOAD_FAILED`、`VIDEO_RESULT_MISSING`、`VIDEO_SAVE_FAILED`、`VIDEO_JOB_TIMEOUT`、`VIDEO_STATE_IO_ERROR`。`DELETE /api/video` 是测试/重置接口，只允许在没有活动任务时执行。

常见接口错误码还包括：`INVALID_REQUEST`、`INVALID_JSON`、`INVALID_IMAGE_DATA`、`UNSUPPORTED_IMAGE_TYPE`、`IMAGE_TOO_LARGE`、`INVALID_IMAGE_DIMENSIONS`、`REQUEST_TOO_LARGE`、`INVALID_PROFILE`、`PROFILE_CONFLICT`、`PROFILE_IO_ERROR`、`NO_PRODUCT_INFO`、`IMAGE_NOT_FOUND`、`RECOGNITION_UNAVAILABLE`、`RECOGNITION_TIMEOUT`、`RECOGNITION_BRIDGE_UNAUTHORIZED`、`UNSUPPORTED_IMAGE_INPUT`、`MISSING_CREDENTIAL`、`RATE_LIMIT`、`MODEL_OUTPUT_INVALID` 等。

## 共用服务入口、项目索引与 MCP 服务器

网页请求处理器与 MCP 工具都调用 [workbench_service.py](workbench_service.py)，不再各自实现业务逻辑。该模块在 `server.py` 加载完成后绑定同一个 `server` 模块命名空间，因此两边的锁、状态文件和网络适配器完全一致，原网页接口的输入、输出与状态字段保持不变。

| 共用函数 | 输入 | 返回 |
| --- | --- | --- |
| `read_works(work_id=None)` | 可选作品编号，如 `P04-001` | `project-index.json` 中的作品摘要或单个作品（含确认稿、视频编号、成果路径、风格与原始底图对应关系） |
| `get_poster_state(style_key=None)` | 可选 `guofeng` / `youth` / `minimal` | 与 `GET /api/posters` 相同的 `{ok, posters, generation}`；传风格时额外带 `style` 与 `poster` |
| `typeset_poster(style_key, *, persist=True, output_path=None, include_base64=False, title_override=None)` | 风格 key；`persist=True` 写回 `.runtime/posters`，`persist=False` 只试排；可选项目内输出路径；`title_override` 仅用于试排时覆盖标题 | `persist=True` 时与 `POST /api/posters/typeset` 相同；试排时返回 PNG 哈希、尺寸、底图快照、排版检查结果，`include_base64=True` 可带回图片字节；`title_override` 不修改当前文案或正式海报 |
| `submit_video(prompt=None)` | 可选提示词；为空时使用当前素材提示词 | 与 `POST /api/video/generate` 相同的 `{ok, requestId, video, generation}`；会真实调用 SiliconFlow |
| `query_video_status(request_id=None)` | 可选 `requestId`，用于附带回 `matched` | 与 `GET /api/video` 相同的 `{ok, video, generation}`；只读取本机状态 |
| `refresh_project_index(work_id='P04-001')` | 作品编号 | 从当前产品档案、海报状态和视频状态重建并写入 `project-index.json` 的单个作品条目 |

### 项目索引

[project-index.json](project-index.json) 的 `works["P04-001"]` 登记当前已完成作品。每条记录包含：

- `confirmedDraft`：确认状态、确认时间、六项确认产品信息、当前宣传文案与来源元数据；
- `styleBaseMap` 与 `styles`：`guofeng`、`youth`、`minimal` 各自对应的原始底图文件、路径、SHA-256、文字成品路径与 SHA-256，以及 `typesetCopy`（该成品实际排版使用的文案）；
- `videos`：已生成视频的 `requestId`、provider 状态、参数、成品文件路径、字节数、SHA-256 及校验结果；
- `trials`：试排产物（如 `outputs/posters/P04-001/guofeng-trial.png`）及其校验清单；
- `posterCopyMatchesCurrentPromo`：当前宣传文案与三张文字成品排版时文案的对应情况；文案修改后不会自动重排，该字段用于避免误判。

### MCP 服务器（通用适配层）

[mcp_server.py](mcp_server.py) 通过 stdio 暴露 `read_works`、`get_poster_state`、`typeset_poster`、`query_video_status`、`submit_video`、`refresh_project_index` 六个工具，仅作为共用函数的适配层：

```powershell
python mcp_server.py
```

`typeset_poster` 在 MCP 中默认 `persist=false`，不会覆盖 `.runtime/posters` 中的成品；需要与网页一致地落库时显式传 `persist=true`。`submit_video` 会提交真实 `MiniMax-H3` 任务并产生费用，只有用户明确要求生成视频时才应调用。MCP 服务器不监听端口，也不会被静态文件服务公开。

### 项目级 MCP 服务器（creative_server.py）

[creative_server.py](creative_server.py) 是面向本项目的 stdio MCP 服务器。它复用 `workbench_service` 与 `server` 的既有实现，而不是复制业务逻辑，注册以下四个工具：

| 工具 | 参数 | 行为 |
| --- | --- | --- |
| `get_project` | `project_id` | 读取已登记项目、索引中的产品信息、风格底图/文字成品状态和本机视频提交记录；只读，不访问网络 |
| `render_poster` | `project_id, style, title` | 校验标题非空、风格为 `guofeng`/`youth`/`minimal`、项目与底图已登记且当前工作台一致；生成带指定标题的试排海报与 JPEG 缩略图，返回 `artifact_id`、成品路径、缩略图 data URL 和清单 |
| `submit_video` | `project_id, style, motion` | 校验项目、素材、产品、活动任务和冷却期重复提交；通过 MCP elicitation 获得用户明确确认后，按 `motion` 构造镜头提示词并提交真实 `MiniMax-H3` 任务，返回 `request_id` |
| `get_video_status` | `project_id, request_id` | 只接受属于该项目的已登记 `request_id`；返回排队/生成/成功/失败状态，成功时校验并返回已保存视频的 `artifact_id` |

要点：

- **项目解析**：优先使用 `project-index.json` 的 `works` 编号（如 `P04-001`）；顶层 `project` 名称（如 `P04-creative`）仅在只对应一个作品时作为别名接受。
- **素材与归属**：`render_poster` 和 `submit_video` 只使用项目索引登记的底图与当前已确认产品信息；校验文件存在、SHA-256 与索引一致、当前运行时底图/产品也与索引一致。服务端不接受调用方传入的任意素材路径。
- **风格约束**：工具参数在 MCP schema 中即限定为 `guofeng`、`youth`、`minimal`，运行函数内还会再次校验。
- **标题限制**：`render_poster` 拒绝空字符串或全空白标题。试排会写到 `outputs/posters/<works 编号>/` 并生成 `.json` 清单和缩略图，但不覆盖正式 `poster_image`、当前文案或 `project-index.json`。
- **先确认再提交**：`submit_video` 在调用供应商前使用 MCP `elicitation` 请求确认。拒绝、取消、客户端不支持 elicitation 或确认表单未明确返回 `confirm=true` 时都不会调用供应商；日志不记录 `motion` 原文。
- **重复提交保护**：当前工作台有 `queued`/`processing` 任务时拒绝新提交；相同项目/风格/motion 的提交在提交时间起 120 秒内再次提交会被拒绝并回传已有 `request_id`。冷却窗口可通过环境变量 `CREATIVE_SERVER_SUBMIT_COOLDOWN_SECONDS` 调整。
- **统一编号**：工具返回和本机提交记录统一使用 `request_id`；供应商返回的 `requestId` 会写入 `.runtime/creative-server/submissions.json`，`get_project` 的项目数据中的 `requestId` 也会规范化为 `request_id`。
- **状态与成品**：`get_video_status` 只在 `request_id` 能归属到该项目时返回；成功时校验视频文件路径在 `outputs/` 内、存在且哈希一致，返回 `artifact_id` 和 `saved: true`。查询本身不提交新任务。
- **错误结构**：业务错误返回 `{ "ok": false, "error": { "code", "message", "status" } }`；例如 `INVALID_POSTER_TITLE`、`PROJECT_NOT_FOUND`、`VIDEO_SUBMISSION_NOT_CONFIRMED`、`VIDEO_SUBMISSION_DUPLICATE`。
- **日志与协议**：Python 日志只写 stderr；设置 `CREATIVE_SERVER_LOG_FILE` 时同时写指定日志文件。stdout 只用于 MCP 协议消息。日志过滤器会遮蔽 `Bearer ...` 与 `sk-...` 形态的密钥。
- **调试安全**：服务器启动不会提交任何视频任务；`submit_video` 的调试/验收可使用 mock，绝不能在未获得用户明确同意时对真实供应商调用。

启动命令（由 MCP 客户端按 stdio 拉起，不要把它当作 HTTP 服务常驻）：

```powershell
python creative_server.py
```

依赖：Python 3.10+；`mcp>=1.27.0`（本机验证版本为 `mcp==1.27.0`，使用 FastMCP 与 `Context.elicit`）；`Pillow`、`fontTools`、`anyio`、`pydantic`。完整清单见 [requirements.txt](requirements.txt)。如果客户端不支持 elicitation，`submit_video` 会失败关闭并提示改用支持该能力的客户端或网页生成按钮。

#### 通用 MCP 客户端配置示例

```json
{
  "mcpServers": {
    "creative": {
      "command": "C:\\Users\\kegul\\AppData\\Local\\Programs\\Python\\Python314\\python.exe",
      "args": ["D:\\deepseek harness\\projects\\P04-creative\\creative_server.py"],
      "cwd": "D:\\deepseek harness\\projects\\P04-creative"
    }
  }
}
```

#### DSH `dsh-mcp-client` 接入（配置型 bundle，已安装）

本机已创建并安装配置型 bundle `@local/creative-mcp`，源码目录为 [dsh-creative-mcp/](dsh-creative-mcp/)。它向当前 `desktop` Profile 插入一个 `@deepseek-ai/dsh-mcp-client` 行，服务器名称为 `creative`、transport 为 `stdio`。本次没有修改 DSH 核心源码，也没有改写 `mcp-manager.servers` 或其他已有插件配置。DSH 0.3.0-rc.2 的插件管理器安装结果为 `application: applied`，实际注册的工具在 DSH 中为 `mcp__creative__*`。

bundle 的 [cordis.patch.yml](dsh-creative-mcp/cordis.patch.yml)：

```yaml
- insert:
    - id: creative-mcp
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: creative
        transport: stdio
        command: 'C:\Users\kegul\AppData\Local\Programs\Python\Python314\python.exe'
        args:
          - 'D:\deepseek harness\projects\P04-creative\creative_server.py'
        cwd: 'D:\deepseek harness\projects\P04-creative'
        startupTimeoutMs: 30000
        toolCallTimeoutMs: 180000
        failOnStartupError: true
```

按上面配置，DSH 中会出现 `mcp__creative__get_project`、`mcp__creative__render_poster`、`mcp__creative__submit_video`、`mcp__creative__get_video_status`。注意：当前安装的 `dsh-mcp-client` 在创建 MCP Client 时声明空的 client capabilities，未提供 elicitation 回调；在这种连接下调用 `submit_video` 会返回 `VIDEO_CONFIRMATION_UNAVAILABLE`，不会提交任何视频任务。此时请使用支持 MCP elicitation 的客户端，或继续通过网页的生成按钮发起真实视频生成；`get_project`、`render_poster` 和 `get_video_status` 不依赖 elicitation。

#### 本次验证（2026-12-21，北京时间）

- 四个模块编译通过；既有离线检查仍为视频 119 项、文字排版 78 项、海报 50 项全部通过。
- MCP stdio 初始化与 `list_tools` 成功：只注册四个工具；`render_poster` 与 `submit_video` 的 `style` schema 为三值枚举，`submit_video` 的 `ctx` 不进入客户端参数。空标题、未知项目、非法风格均被拒绝。
- `get_project`、`get_video_status` 在本机工作台读取成功；`get_video_status` 能校验既有视频成品并返回 `artifact_id`。
- `render_poster` 在隔离临时工作区验证了标题覆盖、成品保存与 JPEG 缩略图，未写入正式产物或 `project-index.json`。
- `submit_video` 用 mock 覆盖了确认通过后的提交记录、确认拒绝、elicitation 不可用、重复提交与活动任务保护。另在无 `.env`/Key 的临时项目副本中，通过官方 Python MCP 客户端验证了真实 elicitation 握手：`decline` 与 `accept(confirm=false)` 都返回未确认，未调用供应商，也未写提交记录；不声明 elicitation 的客户端返回 `VIDEO_CONFIRMATION_UNAVAILABLE`。
- 全程未向 SiliconFlow 发出真实视频提交请求，生产 `.runtime/video/state.json` 与 `outputs/videos` 保持原状。
- DSH 接入验证（2026-12-21）：DSH 0.3.0-rc.2 实际注册了四个 `mcp__creative__*` 工具；通过 DSH 实际调用 `get_project` 与 `get_video_status` 成功，未调用 `render_poster`，未提交视频任务。

## 本机数据与安全

- `.runtime/product-profile.json` 保存用户输入的产品/宣传数据与识别元数据；`.runtime/product-image.bin` 保存产品图片；`.runtime/posters/state.json`、`.runtime/posters/<style>-base.png` 与 `.runtime/posters/<style>-poster.png` 保存海报状态、底图和文字成品；`.runtime/video/state.json` 保存视频素材、提示词、任务与成品记录，`.runtime/video/references/` 保存 9:16 首帧；`.runtime/siliconflow-rate.json` 保存本地滚动限流记录；`outputs/videos/` 保存真实下载的视频成品。`.runtime/` 与 `outputs/` 都通过 API 访问，不在静态文件白名单内。
- `.runtime/creative-server/submissions.json` 保存通过 `creative_server.py` 提交的视频 `request_id`、项目/风格、motion 签名、状态和成品路径；不保存 API Key。`render_poster` 的缩略图保存为 `outputs/posters/<project_id>/thumbnails/*.jpg`，并写入对应 `.json` 清单。
- `.runtime/` 已加入 `.gitignore`。其中的桥接发现文件还包含随机访问令牌，不应提交或分享。
- `.env` 已加入 `.gitignore`，只保存本地 `SILICONFLOW_API_KEY`；不要把 `.env` 或真实 Key 提交、截图或粘贴到公开位置。`.env.example` 不含真实 Key。
- 产品资料、图片、海报和视频记录均是本机工作台数据；删除 `.runtime/` 下文件或调用 `DELETE /api/product-profile` 会清空资料和图片。清空产品资料不会自动删除已生成海报或视频成品；`DELETE /api/posters` 清空海报记录，`DELETE /api/video` 清空视频素材/任务记录与首帧引用但不删除 `outputs/videos` 成品。当前没有账号、权限、多用户或同步机制。
- 静态服务只允许 `/`、`/index.html` 与 `/assets/` 下的公开资源；`.runtime`、`.env`、`outputs/`、`server.py`、`tests/`、`.gitignore` 等经 HTTP 请求返回 404。
- 图片识别请求会把图片发送给当前 DSH 配置的模型提供方；宣传初稿请求只发送产品文本；底图生成请求会把已确认产品事实、提示词和产品图片发送给 SiliconFlow 的图片生成接口，并把生成图片下载到本机。文字排版不发送网络请求，只在本机把已保存的 base 图片、产品信息与文案合成为新 PNG。视频生成在用户点击后把已确认产品事实组成的可编辑提示词与 720×1280 首帧 PNG（Base64 data URL）发送给 SiliconFlow 的 `MiniMax-H3` 视频接口，并把生成视频下载到本机；视频接口的临时 URL 不在浏览器暴露。请在真实使用前确认数据与隐私要求。

## 文件说明

| 路径 | 说明 |
| --- | --- |
| [index.html](index.html) | 工作台入口：上传、十项字段、需确认按钮、确认按钮、宣传区、数据管理、三个操作按钮、文字排版设置入口、三张海报卡片（含选作视频素材按钮）与视频面板（首帧/提示词/播放器/下载） |
| [server.py](server.py) | 静态服务器、识别/宣传初稿代理、产品资料持久化、图片接口、SiliconFlow 海报生成与本地限流、海报文字排版接口、视频素材选择/提示词/提交/状态轮询/下载/文件服务、校验与安全响应头 |
| [workbench_service.py](workbench_service.py) | 网页与 MCP 共用的服务入口：读取作品索引、读取海报状态、中文排版（可只试排）、视频提交、视频状态查询、项目索引重建 |
| [mcp_server.py](mcp_server.py) | MCP stdio 服务器：把共用服务入口注册为 6 个 MCP 工具，不复制业务逻辑 |
| [creative_server.py](creative_server.py) | 项目级 MCP stdio 服务器：注册 `get_project`、`render_poster`、`submit_video`、`get_video_status`；校验已登记项目/素材，提交前 elicitation 确认，限制重复提交，日志与 stdio 协议隔离 |
| [dsh-creative-mcp/](dsh-creative-mcp/) | 配置型 DSH MCP bundle：插入 `creative` stdio 客户端行，包含中英文语言元数据、图标、使用说明与安装清单；已作为 `@local/creative-mcp` 安装到 `desktop` Profile |
| [project-index.json](project-index.json) | 已完成作品的项目索引：`P04-001` 的确认稿、三款风格与原始底图对应关系、视频 `requestId`、成果文件路径与哈希、试排记录 |
| [poster_typography.py](poster_typography.py) | 海报中文文字排版模块：字体/许可登记、四层文字布局、动态换行与自动缩小、安全区、对比度与字体覆盖检查、PNG 渲染 |
| [video_generation.py](video_generation.py) | 视频首帧适配与提示词构造：原始底图居中裁切为 720×1280 PNG，组合已确认产品事实与海报风格，定义视频依赖错误类型 |
| [requirements.txt](requirements.txt) | 海报生成、文字排版与项目级 MCP 依赖：Pillow、fontTools、mcp（>=1.27.0）、anyio、pydantic；字体文件已随项目提供 |
| [assets/css/styles.css](assets/css/styles.css) | 设计变量、响应式布局、需确认按钮/高亮、确认状态、宣传工具条、数据管理面板、海报卡片/预览/加载与失败提示、文字排版设置条、视频首帧/播放器/提示词/加载遮罩 |
| [assets/js/app.js](assets/js/app.js) | 上传、字段编辑、需确认/确认流程、初稿生成、海报底图生成状态/预览/逐款重新生成、文字排版/下载、视频素材选择/提示词保存/提交/轮询/播放/下载/重新生成、自动保存与恢复、数据面板、错误处理 |
| [assets/js/config.js](assets/js/config.js) | 接口地址、字段绑定、宣传字段、海报风格配置、视频接口与轮询间隔、图片限制 |
| [assets/js/store.js](assets/js/store.js) | 当前会话的图片、产品信息与宣传内容状态 |
| [assets/js/services/ai-service.js](assets/js/services/ai-service.js) | `recognizeProductImage()`、`generatePromoDraft()` 两个模型服务入口 |
| [assets/js/services/poster-service.js](assets/js/services/poster-service.js) | 读取三款海报状态、提交单款海报底图生成请求与文字排版请求 |
| [assets/js/services/video-service.js](assets/js/services/video-service.js) | 读取视频状态、选择素材、保存提示词、提交真实视频生成任务；统一错误与本地响应结构 |
| [assets/js/services/profile-service.js](assets/js/services/profile-service.js) | 产品资料读取/保存、图片上传/读取/移除、资料清空 |
| [assets/js/utils/file-base64.js](assets/js/utils/file-base64.js) | 文件读取为 Base64 |
| [assets/js/utils/image-file.js](assets/js/utils/image-file.js) | 图片格式、大小、可解码性相关工具 |
| [assets/images/sample-product.jpg](assets/images/sample-product.jpg) | “使用示例图”的产品图副本 |
| [assets/images/favicon.svg](assets/images/favicon.svg) | 页面图标 |
| [assets/fonts/](assets/fonts/) | 项目内置中文字体：Noto Sans SC（思源黑体）与 ZCOOL XiaoWei（站酷小薇体），以及 `OFL-NotoSansSC.txt`、`OFL-ZCOOLXiaoWei.txt` 与来源说明 |
| [4.1产品图片.jpg](4.1产品图片.jpg) | 工作区原始真实文创产品图（未改动），也是验收识别的图片 |
| [dsh-bridge/index.js](dsh-bridge/index.js) | 桥接实现：识别路由、宣传初稿路由、附件处理、默认模型调用、发现文件 |
| [dsh-bridge/package.json](dsh-bridge/package.json) | 本地 Host-only DSH bundle 清单与引擎范围（版本 0.2.0） |
| [dsh-bridge/cordis.patch.yml](dsh-bridge/cordis.patch.yml) | 向 Profile 插入桥接宿主行 |
| [dsh-bridge/locale/](dsh-bridge/locale/) / [dsh-bridge/icon.svg](dsh-bridge/icon.svg) | 插件管理界面元数据与图标 |
| [dsh-bridge/README.md](dsh-bridge/README.md) | 插件行为、路由、限制与安装说明 |
| [tests/e2e_check.py](tests/e2e_check.py) | v0.6 浏览器验收脚本：真实模型识别、确认、持久化、图片变更、海报前置保护、视频入口保护、文字排版入口、布局与安全；运行时会清空本机产品资料、海报和视频记录（不删除 outputs/videos 成品） |
| [tests/poster_check.py](tests/poster_check.py) | 海报底图后端离线检查：提示词差异、请求参数、状态保存、失败保留旧图、本地限流；不访问网络、不读取真实 Key |
| [tests/typography_check.py](tests/typography_check.py) | 文字排版离线检查：字体许可、四层文字与检查指标、服务端 poster_image 保存、base/poster 对应关系、失败保留旧成品、底图更新清理 |
| [tests/video_check.py](tests/video_check.py) | 视频后端离线检查：提示词与 9:16 首帧适配、临时状态下的选素材/提示词/提交/轮询/失败/下载/保存、重复提交保护、视频接口 GET/HEAD/Range、官方提交形状的本地模拟；不访问真实 SiliconFlow |
| [tests/video_ui_e2e_check.py](tests/video_ui_e2e_check.py) | 视频全栈界面联调：独立临时工作台、浏览器点击选素材与生成、真实后端 HTTP 适配器调用本地模拟供应商、自动保存、播放器、下载处理和失败保留旧视频；不触碰真实工作台数据或真实 MiniMax-H3 |
| [tests/fixtures/reupload-product.png](tests/fixtures/reupload-product.png) | 更换图片测试素材 |
| [tests/artifacts/](tests/artifacts/) | 验收截图与日志，包括真实海报验证记录、底图/成品副本与页面证据 |
| [tests/artifacts/kolors-poster-verification.json](tests/artifacts/kolors-poster-verification.json) | 较早的 v0.4 真实底图验证记录（完整提示词、请求参数、供应商状态、保存路径与哈希）；作为历史保留 |
| [tests/artifacts/v05-poster-verification.json](tests/artifacts/v05-poster-verification.json) | v0.5 历史验证记录：三款真实底图、文字排版全部设置、对比度/完整性检查、base/poster 哈希对应、页面与下载证据 |
| [tests/artifacts/v05-ui-typography-check.json](tests/artifacts/v05-ui-typography-check.json) | v0.5 浏览器状态证据：成品显示、设置面板、字段锁定、下载文件哈希、移动端无横向溢出（历史保留） |
| [tests/artifacts/v06-video-ui-check.json](tests/artifacts/v06-video-ui-check.json) | v0.6 视频 UI 定向验证证据：素材选择、首帧显隐、提示词保存、按钮状态与页面错误检查；明确未触发真实视频生成 |
| [tests/artifacts/v06-video-material-selected-1440.png](tests/artifacts/v06-video-material-selected-1440.png) | 选择国风典雅原始底图后的视频面板截图（只有参考首帧与提示词，没有伪造视频） |
| [tests/artifacts/v06-video-mock-e2e-check.json](tests/artifacts/v06-video-mock-e2e-check.json) | 视频全栈模拟供应商 UI 验证证据：73 项检查、排队/生成/成功/失败状态、requestId、播放器、下载处理、旧成品保留，以及真实数据未改动校验 |
| [tests/artifacts/v06-video-mock-e2e-success-1440.png](tests/artifacts/v06-video-mock-e2e-success-1440.png) | 视频全栈模拟供应商成功态截图：右侧为 testsrc 合成测试视频（不是产品视频，也不是真实 MiniMax-H3 结果） |
| [tests/artifacts/v06-video-mock-e2e-failure-1440.png](tests/artifacts/v06-video-mock-e2e-failure-1440.png) | 视频全栈模拟供应商失败态截图：显示具体失败原因并保留旧测试视频 |
| [.env.example](.env.example) | 空值配置模板；复制为 `.env` 后填写本地 Key |
| [.gitignore](.gitignore) | 忽略缓存、`.runtime/`、`outputs/`、`.env`、浏览器临时目录与验收临时文件 |

`.runtime/` 由运行中的工作台与桥接插件生成；如果工作目录中没有该目录，首次上传/保存或桥接注册时会创建。

## 运行验收

### 海报后端离线检查

以下检查不访问网络、不读取真实 `.env`，也不会触碰当前 `.runtime` 中的产品与海报：

```powershell
python tests/poster_check.py
```

本次运行 **50 项全部通过**：三套提示词在产品事实和背景/占比/装饰/光线四项上两两不同；请求使用 `Kwai-Kolors/Kolors`、960×1280、30 步和 9.0 引导系数，参考图以 Base64 data URL 随 `images` 发送且不携带已下线的 `batch_size`；模拟成功会保存 `base_image` 并让 `poster_image` 保持 `null`；模拟失败会保留旧底图并记录供应商状态；每日 400 张上限与滚动 60 秒最多 2 张的等待逻辑被覆盖。

### 文字排版离线检查

```powershell
python tests/typography_check.py
```

本次运行 **78 项全部通过**：检查项目内置 Noto Sans SC / ZCOOL XiaoWei 字体与 OFL 许可文件存在；三款风格都有四层文字且每层具备字体、字号、颜色与位置；在合成 960×1280 底图上实际渲染三款风格，全部文字完整、对比度达标、文字位于安全区；使用临时状态验证 `poster_image` 保存、base_image 对应哈希、排版失败保留旧成品、底图更新清理旧文字成品与 `typeset.idle`。脚本不访问网络、不读取真实 `.env`，也不碰当前 `.runtime` 中的产品和成品。

### 视频后端离线检查

```powershell
python tests/video_check.py
```

本次运行 **119 项全部通过**：三款风格视频提示词均包含产品事实、风格、9:16/5 秒、缓慢推进与局部特写要求；合成 3:4 底图会居中裁切为 720×1280 且不改动原字节；在临时 `.runtime` 状态中验证选素材、提示词保存、官方提交载荷、首帧 Base64 内容、排队/生成/成功/失败映射、重复提交与生成中修改保护、成功后自动下载并保存到临时 `outputs/videos`、提交失败/下载失败/供应商失败时保留旧成品、底图或产品变化后的过期保护；并通过临时 HTTP 服务验证 `/api/video`、参考图与视频文件接口的 GET/HEAD/Range（206/416）。脚本使用测试替身和本地模拟的供应商端点，不读取真实 `.env`、不访问真实 SiliconFlow，也不触碰当前 `.runtime` 中的产品和视频状态。

### 视频全栈界面联调（本地模拟供应商，非真实生成）

```powershell
python -m pip install websockets imageio-ffmpeg
python tests/video_ui_e2e_check.py
```

本次运行 **73 项全部通过**：脚本把当前工作台的产品资料、产品图片、三张海报状态与图片复制到临时 `.runtime`，启动独立的临时 WorkbenchServer；在真实浏览器中点击“选作视频素材”和“生成宣传视频”，通过真实的后端视频提交/状态 HTTP 适配器调用本地模拟供应商。测试覆盖排队中、生成中、生成成功和生成失败状态，`requestId` 写入与界面展示，生成中控件锁定，成功后自动保存到隔离 `outputs/videos`，`<video>` 控件加载与播放/暂停，界面下载处理器获取完整视频字节，以及第二次任务失败时保留旧成品和显示具体原因。

该测试中的视频由 `imageio-ffmpeg` 生成 `testsrc` 合成测试图案（360×640，仅用于验证播放器），**不是产品视频，也不是真实的 MiniMax-H3 结果**；服务端启动前替换了 API Key、供应商 URL、下载函数与识别桥接发现路径，因此不读取真实 `.env`、不访问真实 SiliconFlow/DSH、不写真实 `.runtime` 或 `outputs/videos`。脚本结束前会比较真实产品、海报、视频状态与 `outputs/videos` 文件列表，确认隔离测试未改动真实数据。程序化证据见 [v06-video-mock-e2e-check.json](tests/artifacts/v06-video-mock-e2e-check.json)，截图见 [成功态](tests/artifacts/v06-video-mock-e2e-success-1440.png) 与 [失败态](tests/artifacts/v06-video-mock-e2e-failure-1440.png)。真实视频生成仍需用户在工作台点击按钮后才会发生。

### 浏览器验收（v0.6，脚本为破坏性）

`tests/e2e_check.py` 仍是**破坏性**验收脚本：开始和结束都会调用 `DELETE /api/product-profile`、`DELETE /api/posters` 与 `DELETE /api/video`，清空本机产品资料、图片、海报记录与视频素材/任务记录。删除视频记录不会删除 `outputs/videos` 中已下载的成品，但会清除当前视频素材和任务状态。不要对含有手工数据、已生成海报或需要保留当前视频记录的工作台直接运行。脚本需要 DSH 与桥接插件已运行；它会自动启动临时无头 Edge，也可以先手动启动调试浏览器后通过 `--debug-port 9333` 连接：

```powershell
python -m pip install websockets
python tests/e2e_check.py
```

手动启动浏览器的示例：

```powershell
& "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" `
  --headless=new --remote-debugging-port=9333 `
  --user-data-dir="tests/.edge-profile" --remote-allow-origins=* about:blank

python tests/e2e_check.py --debug-port 9333
```

脚本已同步到 v0.6 的版本、能力、页脚与按钮预期：检查 `poster=true`、`posterTypography=true`、`video=true`、`videoGeneration` 模型/时长/分辨率/画幅/输出目录摘要、服务端海报模型与限流摘要、未知风格被底图/排版接口拒绝、无海报图片时 404；初始没有底图时“生成文字海报”按钮禁用且状态为“等待底图”，视频按钮显示“待选素材”并禁用，三个“选作视频素材”按钮全部禁用，视频区没有参考首帧、成品或播放源；并验证在缺少确认产品或图片时点击海报入口只显示阻止提示、不生成媒体。它不触发真实 SiliconFlow 生图、真实文字排版或真实视频生成；真实海报调用与页面结果见历史记录，视频真实提交由用户在工作台点击触发。

> v0.6 本轮没有在保留用户成品的本机数据上运行上述破坏性 e2e；改用保留现有产品、三张海报与视频素材的无头 Edge 定向会话验证：在 1440 与 390 视口检查视频素材选择、首帧参考、提示词保存、按钮禁用/启用、布局与浏览器错误，并确认没有触发真实视频生成。凭证见 [v06-video-ui-check.json](tests/artifacts/v06-video-ui-check.json)。

### 本次 v0.6 视频功能与 UI 联调验证（2026-12-20，北京时间）

- 保留用户现有已确认产品“青花缠枝莲纹品茗杯”、三张真实 `base_image` / `poster_image`，没有运行会清空数据的破坏性 e2e，也没有重新调用海报生图、文字排版或真实视频供应商。
- 通过真实工作台页面选择“国风典雅”海报的原始底图：右侧显示 720×1280 / 9:16 首帧参考图和 422 字自动提示词；三个素材按钮状态、顶部“待选素材/可生成”徽标和生成按钮禁用/启用状态均符合预期。又切换到“年轻潮流”并重新选择“国风典雅”，验证素材切换、首帧和提示词刷新；切换未改动任何 `base_image`、`poster_image` 文件。
- 在页面把提示词改为用户文本并等待防抖保存，`GET /api/video` 显示 `prompt_source: "user"`；重新选择“国风典雅”后恢复为自动提示词（`prompt_source: "auto"`）。整个过程中没有点击“生成宣传视频”，因此没有产生真实任务、`requestId` 或视频文件；这是按“真实生成由用户点击触发”的要求刻意保留的状态。
- `python tests/video_check.py` 离线测试 **119 项全部通过**（见上节）；`GET /api/video`、参考图、视频文件 Range 和本地模拟供应商请求形状均有覆盖。
- 浏览器定向验证程序化记录见 [v06-video-ui-check.json](tests/artifacts/v06-video-ui-check.json)，截图见 [v06-video-material-selected-1440.png](tests/artifacts/v06-video-material-selected-1440.png)。另通过隔离的全栈界面测试（本地模拟供应商，73 项）验证了界面排队/生成/成功/失败状态、播放器、下载处理和旧成品保留；该测试使用 testsrc 合成测试视频，不访问真实供应商，不改变生产数据。真实视频生成仍需用户在工作台点击后产生。
- 当前 `outputs/videos/` 中没有预置、模拟或占位 MP4；服务端保存逻辑会在真实任务成功并下载完成后自动写入该目录。

### v0.5 真实海报与文字排版验证（2026-12-20，北京时间，历史记录）

- 使用工作区已有产品图片（`4.1产品图片.jpg`，790×790，42,779 字节）与识别数据；验证前将产品名称补为“青花缠枝莲纹品茗杯”并完成产品确认。
- 当前保留的三张 `base_image` 来自真实 SiliconFlow Kolors 调用，供应商响应均为 HTTP 200；本次文字排版没有重新调用生图模型，也没有触发 `POST /api/posters/generate`。当前底图参数与保存时间如下（底图文件均保持为原样）：

| 风格 | 底图 seed | 底图保存时间（北京时间） | 底图字节数 | `poster_image` 保存时间（北京时间） | 文字成品字节数 | 最小对比度 / 文字底部 y |
| --- | --- | --- | --- | --- | --- | --- |
| `guofeng` 国风典雅 | `1534159983` | 13:47:25 | 1,594,729 | 14:11:15 | 1,247,266 | 6.64 / 311 |
| `youth` 年轻潮流 | `585267073` | 13:43:52 | 1,324,010 | 14:11:17 | 1,146,435 | 9.22 / 353 |
| `minimal` 极简高级 | `1925213799` | 13:44:44 | 1,592,613 | 14:11:18 | 1,401,492 | 4.62 / 357 |

- 页面通过“重新排版文字”按钮逐款调用 `POST /api/posters/typeset`，顺序为 `guofeng` → `youth` → `minimal`；排版期间字段、主按钮、重新生成、下载和文字排版按钮全部锁定，完成后恢复。三款最终成品均为 960×1280 PNG，标题、宣传语、产品名称和“类别 · 颜色”信息完整；自动缩放系数均为 1.0，四层文字均位于顶部安全区内，最小对比度全部达到阈值。
- 排版前后逐字节比较三张 `base_image` 的 SHA-256 与 mtime 均未改变；`poster_image.base_image.sha256` 与当前 base 文件一致，三张 `poster_image` 均与对应 base 内容不同。`poster_image` 的 `sha256` 与 `.runtime/posters/<style>-poster.png` 实际文件一致。
- 浏览器在桌面 1440 和移动端 390 视口下均无脚本/资源/CSP 错误，移动端 `scrollWidth` 等于视口宽度（无横向溢出）；三张卡片均显示成品、下载按钮启用，设置面板可展开查看字体/字号/颜色/位置。逐一点击三个下载按钮后得到 `<style>-poster.png`，三份文件的 SHA-256 分别与运行时成品完全一致。
- 人工查看三张 960×1280 成品和页面截图：文字不裁切、可读，标题与宣传语层次清楚，文字区位于产品上方，不遮挡产品主体。详情、完整请求参数、四层样式设置、所有检查结果、字体哈希、base/poster 哈希对应关系和页面证据保存在 [v0.5 海报真实验证记录](tests/artifacts/v05-poster-verification.json)。
- 三款风格视觉上可区分：国风典雅使用木格栅与深色木台、暖色侧光；年轻潮流使用珊瑚橙与红色高光亚克力台；极简高级使用浅暖灰背景、石材台与柔和漫射光。由于 SiliconFlow 使用参考图，部分背景道具和纹样细节会在不同随机种子下变化；最终结果不保证完全按提示词摆放全部装饰。
- 较早的 v0.4 底图验证记录仍保留在 [kolors-poster-verification.json](tests/artifacts/kolors-poster-verification.json)；当前保留的底图是上表所示版本，v0.5 时代的成品与对应关系以上述 v0.5 记录为准。

验收截图：

- [三款文字海报结果（1440）](tests/artifacts/v05-posters-typography-1440.png)
- [文字排版设置面板（1440）](tests/artifacts/v05-posters-typography-settings-1440.png)
- [文字海报完整页面（1440）](tests/artifacts/v05-posters-typography-full-1440.png)
- [手机端文字海报结果（390）](tests/artifacts/v05-posters-typography-mobile-390.png)
- 真实成品副本：[国风典雅](tests/artifacts/poster-guofeng-typography.png)、[年轻潮流](tests/artifacts/poster-youth-typography.png)、[极简高级](tests/artifacts/poster-minimal-typography.png)
- 当前真实底图副本：[国风典雅](tests/artifacts/poster-guofeng-base-v05.png)、[年轻潮流](tests/artifacts/poster-youth-base-v05.png)、[极简高级](tests/artifacts/poster-minimal-base-v05.png)

## 尚未实现与限制

- **文字排版的可调性**：当前为三套固定风格预设，字体、字号、颜色、对齐、装饰与安全区参数由 `poster_typography.py` 定义；页面可查看默认字重、行高、许可与设置，但没有逐项手动调节或单张覆盖控件。修改宣传标题/宣传语后不会自动重排，需要手动点击“重新排版文字”。
- **辅助文字范围**：当前只把产品名称、类别、颜色以及宣传标题、宣传语排入海报；目标受众与其他宣传补充信息不参与排版。
- **长文案与字体覆盖**：标题/宣传语超长时会在安全区内自动缩小，仍放不下则返回 `POSTER_TYPESET_OVERFLOW`；字体只覆盖项目内置的 Noto Sans SC 与 ZCOOL XiaoWei，缺字时会尝试回退，仍缺字则返回 `POSTER_TYPESET_TEXT_UNSUPPORTED`，不会绘制缺字方块。
- **成品失效与丢失**：重新生成某款底图会清除该风格旧 `poster_image` 并删除旧成品文件，避免 base/poster 错配；当前没有撤销或恢复旧成品按钮。
- **海报输出与平台水印**：SiliconFlow 默认水印未显式关闭，实际底图与文字成品右下角可见“AI 生成”字样；参考图会保留部分原图环境元素，具体构图、道具与纹样细节随随机种子变化，不能保证每次都完全按提示词呈现。当前没有取消进行中请求的界面按钮。
- **引导参数兼容性**：`guidance_scale` 当前对 `Kwai-Kolors/Kolors` 仍然生效；SiliconFlow 公告已将 `guidance_scale` 归为逐步下线的兼容参数。若后续完全失效，请求仍会工作，但风格与提示词的贴合程度可能变化。
- **视频生成参数**：当前固定 `MiniMaxAI/MiniMax-H3`、5 秒、480p、9:16，页面没有可调的时长、分辨率、画幅、seed 或音频提示词控件；没有上传本地视频或取消进行中任务的界面按钮，也没有多任务队列。一个活动任务会锁定产品、海报、视频素材与提示词，直到成功、失败或超时。
- **视频首帧**：当前只使用所选海报的原始 `base_image`，以 3:4 → 9:16 居中裁切适配；不能手动调整裁切区域或重新构图，裁切会丢失底图左右边缘内容。生成视频对器型、纹样与材质的保持由供应商模型决定，提示词只能约束，不能保证完全一致。
- **视频成品与验证边界**：本次交付没有触发真实付费视频生成，`outputs/videos/` 中没有预置或模拟成品；真实请求载荷、状态轮询、失败原因、自动下载与 Range 播放由本地模拟供应商测试覆盖，另有隔离的全栈界面测试（本地模拟供应商 + testsrc 合成测试视频）覆盖成功/失败 UI、播放器、下载处理和旧成品保留。真实平台限流、账户计费、模型质量、真实 MiniMax-H3 视频质量与平台默认水印效果需要在用户点击后按 SiliconFlow 实际返回为准；当前没有取消后清理供应商任务的能力。视频 URL 下载由后端立即完成，成品不依赖供应商临时 URL 长期有效。
- **历史版本与多产品项目**：当前只保存一份“当前产品”资料，没有识别历史、版本回滚、多任务列表或撤销栈。
- **冲突合并与多标签同步**：多个浏览器标签同时编辑时，以最后一次保存为准，没有实时同步或冲突合并提示。
- **模型错误与提示词边界**：模型输出可能随每次调用变化；提示词与“需确认”标记只是辅助，不能替代事实核验。
- **多用户、账号、权限、计费、全局配额**：本地工作台已实现每 Key 的本地海报滚动限流和每日成功数记录，但没有账号、权限、多用户、跨机器共享计数或平台账单管理；工作台只绑定本机，真实的平台账户限额仍受 SiliconFlow 控制。
- **浏览器覆盖**：本次 v0.6 视频页面用 Microsoft Edge 无头模式在 1440 与 390px 视口做定向验证，并检查页面没有脚本、资源或横向溢出问题；Chrome、Firefox、Safari 未逐一实测。
- **真实拖拽事件自动化验收**：拖拽事件处理已实现，自动验收覆盖的是点击选择文件路径，未模拟真实拖拽事件。
- **界面一键清空资料**：只有测试/接口用 `DELETE /api/product-profile`、`DELETE /api/posters` 与 `DELETE /api/video`，页面没有“全部清空”按钮；视频重置不会删除 `outputs/videos` 中的 MP4。

通过 `python server.py` 访问，不要直接用 `file://` 打开 `index.html`，否则浏览器会阻止 ES Modules。识别与宣传初稿依赖 DSH 正在运行与桥接插件启用；海报底图、真实视频生成依赖有效的 `SILICONFLOW_API_KEY`、网络和 SiliconFlow 服务；视频首帧适配与文字排版依赖 Pillow（文字排版另需 fontTools 与项目内 OFL 字体），完全在本机运行，不调用外部网络；真实视频任务只在用户点击后发起。
