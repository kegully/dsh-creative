# AI创意坊识别桥接

这是 [AI创意坊](../) 的本地 DSH 插件。它在 DSH Host 中注册仅限本机回环地址访问的 HTTP 路由，让工作台的 `server.py` 可以用 **DSH 当前默认模型** 识别上传的产品图片、并基于识别结果生成宣传初稿，而不额外接入第三方视觉模型或保存另一套模型密钥。

## 行为

- `POST /_ai-creative/recognize`：接收 `image.base64`、`image.mediaType`、`image.fileName`，调用 `ctx.llm.stream()` 识别产品信息，返回六个字段：
  ```json
  {
    "ok": true,
    "fields": {
      "name": { "value": "", "needsReview": true },
      "category": { "value": "陶瓷茶具", "needsReview": false },
      "appearance": { "value": "…", "needsReview": false },
      "colors": { "value": "…", "needsReview": false },
      "culture": { "value": "…", "needsReview": true },
      "sellingPoints": { "value": "…", "needsReview": true }
    },
    "meta": { "provider": "…", "model": "…", "latencyMs": 0 }
  }
  ```
- `GET /_ai-creative/health`：返回桥接是否存活、当前默认模型提供方与模型 ID。
- `POST /_ai-creative/promo-draft`：接收当前产品字段（六项，每项含 `value` 与 `needsReview`），根据这些识别结果生成宣传初稿，返回 `fields`：
  ```json
  {
    "ok": true,
    "fields": {
      "title": "…",
      "slogan": "…",
      "audience": "…",
      "extra": "…"
    },
    "meta": { "provider": "…", "model": "…", "latencyMs": 0 }
  }
  ```
  提示词要求仅使用输入中的产品事实，不得编造品牌、历史、工艺、认证、功效、价格、销量等信息；`needsReview: true` 或空值不得作为确定事实。
- 每次加载插件时生成随机 32 字节访问令牌，默认写入 AI创意坊数据目录的 `.runtime/dsh-bridge.json`（Windows 下为 `%USERPROFILE%\AI-Creative\data\.runtime\dsh-bridge.json`，包含 `baseUrl` 与 `token`）；可用 `AI_CREATIVE_DATA_DIR`、`AI_CREATIVE_HOME` 或 `AI_CREATIVE_BRIDGE_DISCOVERY_FILE` 覆盖位置。卸载插件时撤销路由并删除该文件。`server.py` 读取这个发现文件并携带 `X-AI-Creative-Token` 请求头。
- 仅接受 JPG、PNG、WebP，单张不超过 10 MB；请求先经 `ctx.attachments.saveImage()` 校验和规范化，再作为图片内容块传给模型。
- 模型信息不足时，提示词明确要求留空并将 `needsReview` 设为 `true`；插件不会把空值当成已确认，也不会在字段缺失时补造内容。

## 依赖与限制

- 需要 AI创意坊的 `server.py` 与 DSH 同时运行；本插件只负责 DSH 侧的模型调用。
- 使用 DSH 当前默认模型（本机当前为 `deepseek-account` / `deepseek-flash`），不硬编码模型、不切换到其他供应商。若默认模型不支持图片输入，接口会返回 `UNSUPPORTED_IMAGE_INPUT`。
- 路由使用随机令牌；仍建议只在可信本机环境使用。桥接只接受来自回环地址的请求。
- 图片会存入 DSH 附件存储并发送给当前模型提供方，请遵守相应的数据与隐私要求。
- 关闭插件后，`server.py` 的识别与宣传初稿请求会返回“识别服务未连接”错误；工作台的图片上传、预览和编辑功能不受影响。

## 安装

该插件位于工作区的 `dsh-bridge/` 目录，由 DSH 的插件管理能力从本地目录安装。安装后它出现在插件列表中，宿主行 ID 为 `ai-creative-bridge`。从 `dsh-creative 0.1.2` 开始，同一份桥接代码也随主组合包内置（子路径 `dsh-creative/bridge`，宿主行 ID 为 `dsh-creative-bridge`），安装主组合包时不需要再单独启用本目录的插件；两者不要同时启用，避免重复注册 `/_ai-creative` 路由。本说明中的路由、发现文件与响应格式均由当前实现提供；不依赖任何额外 npm 包。
