/**
 * 工作台共享配置。
 * 字段映射、输入限制与模型能力都在这里声明，界面层不直接判断服务商或 SDK。
 */

/**
 * 已接入的图片识别能力。
 * 实际模型调用发生在工作区 server.py -> DSH 识别桥接插件 -> DSH 当前默认 DeepSeek 多模态模型。
 */
export const RECOGNITION = Object.freeze({
  triggerLabel: '识别产品信息',
  endpoint: '/api/recognize',
  statusEndpoint: '/api/recognition/status',
  idleSubtitle: '识图 · 填字段 · 写初稿',
  clientTimeoutMs: 160_000,
  fieldKeys: Object.freeze([
    'name',
    'category',
    'appearance',
    'colors',
    'culture',
    'sellingPoints'
  ])
});

export const PROMO_GENERATION = Object.freeze({
  endpoint: '/api/promo-draft',
  clientTimeoutMs: 160_000
});

export const PRODUCT_PROFILE = Object.freeze({
  endpoint: '/api/product-profile',
  imageEndpoint: '/api/product-profile/image',
  promoFieldKeys: Object.freeze(['title', 'slogan', 'audience', 'extra'])
});

/**
 * 三款宣传海报：后端调用 SiliconFlow Kolors 生成底图，再在服务端用内置中文字体排版。
 * 顺序即依次生成与展示的顺序；底图与文字成品分别保存为 base_image / poster_image。
 */
export const POSTER_GENERATION = Object.freeze({
  stateEndpoint: '/api/posters',
  generateEndpoint: '/api/posters/generate',
  typesetEndpoint: '/api/posters/typeset',
  styles: Object.freeze([
    Object.freeze({ key: 'guofeng', name: '国风典雅', chip: '传统国风' }),
    Object.freeze({ key: 'youth', name: '年轻潮流', chip: '活力现代' }),
    Object.freeze({ key: 'minimal', name: '极简高级', chip: '克制留白' })
  ])
});

/**
 * 产品展示短视频：由后端调用硅基流动 MiniMaxAI/MiniMax-H3。
 * 参考首帧来自所选海报的原始 base_image，服务器完成 9:16 适配后提交视频任务。
 */
export const VIDEO_GENERATION = Object.freeze({
  stateEndpoint: '/api/video',
  selectEndpoint: '/api/video/select',
  promptEndpoint: '/api/video/prompt',
  generateEndpoint: '/api/video/generate',
  referenceEndpoint: '/api/video/reference',
  fileEndpoint: '/api/video/file',
  defaultPollIntervalMs: 2500
});

export const FIELD_BINDINGS = Object.freeze({
  product: Object.freeze({
    name: 'product-name',
    category: 'product-category',
    appearance: 'product-appearance',
    colors: 'product-colors',
    culture: 'product-culture',
    sellingPoints: 'product-selling-points'
  }),
  promo: Object.freeze({
    title: 'promo-title',
    slogan: 'promo-slogan',
    audience: 'promo-audience',
    extra: 'promo-extra'
  })
});

export const IMAGE_LIMITS = Object.freeze({
  maxBytes: 10 * 1024 * 1024,
  types: Object.freeze(['image/jpeg', 'image/png', 'image/webp']),
  extensions: Object.freeze(['.jpg', '.jpeg', '.png', '.webp'])
});
