import { randomBytes, timingSafeEqual } from 'node:crypto';
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

export const name = 'ai-creative-workbench-bridge';
export const inject = ['webServer', 'llm', 'attachments', 'agentDefaultModel'];

const PLUGIN_VERSION = '0.2.0';
const ROUTE_PREFIX = '/_ai-creative';
const MAX_REQUEST_BYTES = 16 * 1024 * 1024;
const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const MODEL_TIMEOUT_MS = 120_000;

function userHome() {
  if (process.platform === 'win32') {
    return process.env.USERPROFILE?.trim() || os.homedir();
  }

  return process.env.HOME?.trim() || os.homedir();
}

function resolveDataRoot() {
  const dataOverride = process.env.AI_CREATIVE_DATA_DIR?.trim();

  if (dataOverride) {
    return path.resolve(dataOverride);
  }

  const homeOverride = process.env.AI_CREATIVE_HOME?.trim();
  const aiHome = homeOverride
    ? path.resolve(homeOverride)
    : path.join(userHome(), 'AI-Creative');

  return path.join(aiHome, 'data');
}

const DATA_ROOT = resolveDataRoot();
const DISCOVERY_FILE = process.env.AI_CREATIVE_BRIDGE_DISCOVERY_FILE
  ? path.resolve(process.env.AI_CREATIVE_BRIDGE_DISCOVERY_FILE)
  : path.join(DATA_ROOT, '.runtime', 'dsh-bridge.json');

const ALLOWED_IMAGE_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp']);

const FIELD_SPECS = Object.freeze([
  { key: 'name', label: '产品名称', maxLength: 40 },
  { key: 'category', label: '产品类别', maxLength: 30 },
  { key: 'appearance', label: '外观特征', maxLength: 200 },
  { key: 'colors', label: '主要颜色', maxLength: 40 },
  { key: 'culture', label: '文化元素', maxLength: 80 },
  { key: 'sellingPoints', label: '产品卖点', maxLength: 160 },
]);

const PROMO_FIELD_SPECS = Object.freeze([
  { key: 'title', label: '宣传标题', maxLength: 40 },
  { key: 'slogan', label: '宣传语', maxLength: 100 },
  { key: 'audience', label: '目标受众', maxLength: 60 },
  { key: 'extra', label: '其他宣传补充信息', maxLength: 200 },
]);

const SYSTEM_PROMPT = [
  '你是一个严谨的产品图片识别助手，只能依据用户上传图片中直接可见的信息作答，使用简体中文。',
  '禁止猜测、脑补或编造图片中无法确认的信息，不要借助外部知识、常识联想或营销话术来填补空白。',
  '请只返回一个 JSON 对象，不要返回解释、Markdown 代码块或其他任何文字。',
  'JSON 必须且只能包含 name、category、appearance、colors、culture、sellingPoints 六个键；每个键的值都必须是一个对象，包含 value（字符串）和 needsReview（布尔值）。',
  '字段要求：',
  '1. name：产品名称。只有图片中出现清晰可读、足以确认产品名称的文字或品牌时才填写；否则 value 必须为空字符串，needsReview 为 true。',
  '2. category：产品类别。根据可见的形态和用途判断，例如“陶瓷茶具”“文创礼品”。只有图片能明确支持时才将 needsReview 设为 false。',
  '3. appearance：外观特征。只描述可见的造型、结构、纹样、材质观感等，不超过 200 字。',
  '4. colors：主要颜色。列出可见的主要颜色，不超过 40 字。',
  '5. culture：文化元素。仅当图片中出现可识别的纹样、文字或符号等明确视觉线索时才填写，并保持描述克制；不得编造历史、产地、工艺、非遗或品牌故事，否则 value 留空并将 needsReview 设为 true。',
  '6. sellingPoints：产品卖点。只能概括由可见特征直接支持的卖点，不得编造功能、认证、材质参数或功效；若需要主观推断，needsReview 必须为 true。',
  '规则：',
  'A. 只要某个字段的信息无法从图片中确认，就将 value 设为空字符串，并将 needsReview 设为 true，绝不能为了填满字段而猜测。',
  'B. 只能由图片合理推测、但无法完全确认的字段，可以填写有限而克制的描述，但 needsReview 必须为 true。',
  'C. 不要超出以下长度：name ≤ 40 字，category ≤ 30 字，appearance ≤ 200 字，colors ≤ 40 字，culture ≤ 80 字，sellingPoints ≤ 160 字。',
  'D. 六个键都必须出现，每个值都必须同时包含 value 和 needsReview。',
].join('\n');

const PROMO_SYSTEM_PROMPT = [
  '你是一位严谨的品牌文案策划，负责根据产品图片识别结果撰写中文宣传初稿。',
  '输入中的每个产品字段都包含 value 和 needsReview。needsReview 为 true 表示该信息尚未经人工确认，value 为空表示无法从图片中确认。',
  '你只能使用输入中已有的产品事实；不得编造或补充品牌、产地、历史、工艺、认证、功效、材质参数、价格、促销、销量、评价等未被确认的信息。',
  '不要依赖 value 为空或 needsReview 为 true 的信息来写确定性卖点；如需提及，只能采用不超出输入事实的克制表达。',
  '请只返回一个 JSON 对象，不要返回解释、Markdown 代码块或其他任何文字。',
  'JSON 必须且只能包含以下四个字符串键：',
  '1. title：宣传标题，简洁、有记忆点，不超过 40 字。',
  '2. slogan：宣传语，适合海报和短视频口播，不超过 100 字。',
  '3. audience：目标受众，描述适合的人群或使用场景，不超过 60 字。',
  '4. extra：其他宣传补充信息，可包含建议使用场景、传播语气、可搭配的话题方向或应避免的表述，不超过 200 字。',
  '文案应基于已确认或可由图片直接支持的视觉事实；如果信息不足，就用不依赖该信息的通用表达，绝不能虚构。',
  '四个键都必须出现，且值都是非空字符串。',
].join('\n');

class BridgeError extends Error {
  constructor(message, code, status = 400) {
    super(message);
    this.name = 'BridgeError';
    this.code = code;
    this.status = status;
  }
}

function writeJson(res, status, payload, extraHeaders = {}) {
  if (res.writableEnded || res.destroyed) {
    return;
  }

  const body = JSON.stringify(payload);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
    'Content-Length': Buffer.byteLength(body),
    ...extraHeaders,
  });
  res.end(body);
}

function sendError(res, status, code, message, extraHeaders = {}) {
  writeJson(res, status, { ok: false, error: { code, message } }, extraHeaders);
}

function isLoopback(address) {
  if (typeof address !== 'string') {
    return false;
  }

  return (
    address === '::1' ||
    address === '::ffff:127.0.0.1' ||
    address.startsWith('127.') ||
    address.startsWith('::ffff:127.')
  );
}

function isAuthorized(req, token) {
  const provided = req.headers['x-ai-creative-token'];

  if (typeof provided !== 'string') {
    return false;
  }

  const providedBuffer = Buffer.from(provided, 'utf8');
  const tokenBuffer = Buffer.from(token, 'utf8');

  return providedBuffer.length === tokenBuffer.length && timingSafeEqual(providedBuffer, tokenBuffer);
}

async function readJsonBody(req) {
  const chunks = [];
  let size = 0;

  for await (const chunk of req) {
    size += chunk.length;

    if (size > MAX_REQUEST_BYTES) {
      throw new BridgeError('请求内容过大。', 'REQUEST_TOO_LARGE', 413);
    }

    chunks.push(chunk);
  }

  if (size === 0) {
    throw new BridgeError('请求体不能为空。', 'INVALID_REQUEST', 400);
  }

  try {
    return JSON.parse(Buffer.concat(chunks).toString('utf8'));
  } catch {
    throw new BridgeError('请求体不是有效的 JSON。', 'INVALID_REQUEST', 400);
  }
}

function detectImageMediaType(bytes) {
  if (bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) {
    return 'image/jpeg';
  }

  if (
    bytes.length >= 8 &&
    bytes[0] === 0x89 &&
    bytes[1] === 0x50 &&
    bytes[2] === 0x4e &&
    bytes[3] === 0x47 &&
    bytes[4] === 0x0d &&
    bytes[5] === 0x0a &&
    bytes[6] === 0x1a &&
    bytes[7] === 0x0a
  ) {
    return 'image/png';
  }

  if (
    bytes.length >= 12 &&
    bytes.toString('ascii', 0, 4) === 'RIFF' &&
    bytes.toString('ascii', 8, 12) === 'WEBP'
  ) {
    return 'image/webp';
  }

  return undefined;
}

function sanitizeFileName(value) {
  if (typeof value !== 'string') {
    return 'product-image';
  }

  const baseName = value.replaceAll('\\', '/').split('/').pop()?.trim() ?? '';
  const nameWithoutControls = [...baseName].filter((character) => character >= ' ').join('');
  return nameWithoutControls.slice(0, 120) || 'product-image';
}

function validateRecognitionPayload(payload) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new BridgeError('请求体必须是 JSON 对象。', 'INVALID_REQUEST', 400);
  }

  const image = payload.image;

  if (!image || typeof image !== 'object' || Array.isArray(image)) {
    throw new BridgeError('请求缺少图片数据。', 'INVALID_REQUEST', 400);
  }

  const mediaType = typeof image.mediaType === 'string' ? image.mediaType.toLowerCase() : '';

  if (!ALLOWED_IMAGE_TYPES.has(mediaType)) {
    throw new BridgeError('仅支持 JPG、PNG 或 WebP 格式的图片。', 'UNSUPPORTED_IMAGE_TYPE', 415);
  }

  const base64 = typeof image.base64 === 'string' ? image.base64.replace(/\s+/g, '') : '';

  if (!base64) {
    throw new BridgeError('请求缺少图片数据。', 'INVALID_REQUEST', 400);
  }

  if (!/^[A-Za-z0-9+/]+={0,2}$/.test(base64) || base64.length % 4 !== 0) {
    throw new BridgeError('图片数据不是有效的 Base64 编码。', 'INVALID_IMAGE_DATA', 400);
  }

  if (base64.length > Math.ceil(MAX_IMAGE_BYTES / 3) * 4 + 4) {
    throw new BridgeError('图片大小不能超过 10 MB。', 'IMAGE_TOO_LARGE', 413);
  }

  let bytes;

  try {
    bytes = Buffer.from(base64, 'base64');
  } catch {
    throw new BridgeError('图片数据不是有效的 Base64 编码。', 'INVALID_IMAGE_DATA', 400);
  }

  if (bytes.length === 0) {
    throw new BridgeError('图片内容为空。', 'INVALID_IMAGE_DATA', 400);
  }

  if (bytes.length > MAX_IMAGE_BYTES) {
    throw new BridgeError('图片大小不能超过 10 MB。', 'IMAGE_TOO_LARGE', 413);
  }

  const detectedType = detectImageMediaType(bytes);

  if (!detectedType) {
    throw new BridgeError('图片内容无法识别，请选择有效的 JPG、PNG 或 WebP 图片。', 'INVALID_IMAGE_DATA', 400);
  }

  if (detectedType !== mediaType) {
    throw new BridgeError('图片内容与声明的格式不一致，请重新选择图片。', 'IMAGE_TYPE_MISMATCH', 400);
  }

  return {
    bytes,
    mediaType,
    fileName: sanitizeFileName(image.fileName),
  };
}

function currentModelSelection(ctx) {
  let selection;

  try {
    selection = ctx.agentDefaultModel.currentSelection();
  } catch {
    throw new BridgeError('DSH 当前没有可用的默认模型，请在 DSH 中检查模型配置。', 'NO_DEFAULT_MODEL', 503);
  }

  if (!selection || typeof selection.provider !== 'string' || typeof selection.model !== 'string' || !selection.provider || !selection.model) {
    throw new BridgeError('DSH 当前没有可用的默认模型，请在 DSH 中检查模型配置。', 'NO_DEFAULT_MODEL', 503);
  }

  return selection;
}

function providerErrorDetails(code) {
  switch (code) {
    case 'MISSING_CREDENTIAL':
      return { message: '当前 DSH 的 DeepSeek 账号未登录或凭据不可用。请在 DSH 中检查账号登录状态后重试。', status: 503 };
    case 'AUTH':
      return { message: 'DeepSeek 账号认证失败，请在 DSH 中重新登录账号后重试。', status: 503 };
    case 'QUOTA':
      return { message: 'DeepSeek 账号额度不足，请在 DSH 中检查账号余额后重试。', status: 503 };
    case 'RATE_LIMIT':
      return { message: '模型请求过于频繁，请稍后重试。', status: 429 };
    case 'TIMEOUT':
      return { message: '模型响应超时，请稍后重试。', status: 504 };
    case 'CONTEXT_WINDOW_EXCEEDED':
      return { message: '图片或提示内容超出模型上下文限制，请更换图片后重试。', status: 422 };
    case 'INVALID_REQUEST':
      return { message: '模型请求未被接受，请确认当前 DSH 默认模型支持图片输入后重试。', status: 502 };
    case 'CONTENT_REFUSED':
      return { message: '模型拒绝处理这张图片，请更换图片后重试。', status: 422 };
    case 'EMPTY_RESPONSE':
      return { message: '模型没有返回内容，请稍后重试。', status: 502 };
    default:
      return {
        message: code && code !== 'UNKNOWN' ? `模型调用失败（${code}），请稍后重试。` : '模型调用失败，请稍后重试。',
        status: 502,
      };
  }
}

function toBridgeError(error) {
  if (error instanceof BridgeError) {
    return error;
  }

  const code =
    (typeof error?.code === 'string' && error.code) ||
    (typeof error?.failure?.code === 'string' && error.failure.code) ||
    'UNKNOWN';
  const details = providerErrorDetails(code);

  return new BridgeError(details.message, code === 'UNKNOWN' ? 'MODEL_ERROR' : code, details.status);
}

function parseModelJson(text) {
  const trimmed = String(text).replace(/^\uFEFF/, '').trim();
  const fenced = trimmed.match(/```(?:json)?\s*([\s\S]*?)```/i);
  const candidates = [];

  if (fenced) {
    candidates.push(fenced[1]);
  }

  candidates.push(trimmed);

  for (const candidate of candidates) {
    const start = candidate.indexOf('{');
    const end = candidate.lastIndexOf('}');

    if (start >= 0 && end > start) {
      try {
        return JSON.parse(candidate.slice(start, end + 1));
      } catch {
        // 尝试下一个候选片段
      }
    }
  }

  throw new BridgeError('模型未返回有效的结构化结果，请重试。', 'MODEL_OUTPUT_INVALID', 502);
}

function normalizePromoFields(parsed) {
  const rawFields = parsed && typeof parsed === 'object' && !Array.isArray(parsed)
    ? parsed.fields && typeof parsed.fields === 'object' && !Array.isArray(parsed.fields)
      ? parsed.fields
      : parsed
    : null;

  if (!rawFields) {
    throw new BridgeError('模型未返回有效的宣传初稿，请重试。', 'MODEL_OUTPUT_INVALID', 502);
  }

  const fields = {};

  for (const spec of PROMO_FIELD_SPECS) {
    const raw = rawFields[spec.key];
    const rawValue = typeof raw === 'string'
      ? raw
      : raw && typeof raw === 'object' && typeof raw.value === 'string'
        ? raw.value
        : '';
    const value = rawValue.replace(/\s+/g, ' ').trim();

    if (!value) {
      throw new BridgeError(`模型未返回有效的“${spec.label}”初稿，请重试。`, 'MODEL_OUTPUT_INVALID', 502);
    }

    fields[spec.key] = value.slice(0, spec.maxLength);
  }

  return fields;
}

function validatePromoPayload(payload) {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
    throw new BridgeError('请求体必须是 JSON 对象。', 'INVALID_REQUEST', 400);
  }

  const product = payload.product;

  if (!product || typeof product !== 'object' || Array.isArray(product)) {
    throw new BridgeError('请求缺少产品信息。', 'INVALID_REQUEST', 400);
  }

  const normalized = {};
  let hasValue = false;

  for (const spec of FIELD_SPECS) {
    const item = product[spec.key];

    if (!item || typeof item !== 'object' || Array.isArray(item)) {
      throw new BridgeError(`产品字段 ${spec.key} 缺失或格式错误。`, 'INVALID_REQUEST', 400);
    }

    const value = typeof item.value === 'string'
      ? item.value.replace(/\s+/g, ' ').trim().slice(0, spec.maxLength)
      : '';
    const needsReview = item.needsReview !== false || !value;

    if (value) {
      hasValue = true;
    }

    normalized[spec.key] = { value, needsReview };
  }

  if (!hasValue) {
    throw new BridgeError('没有可用于生成宣传初稿的产品信息，请先识别或填写产品信息。', 'NO_PRODUCT_INFO', 400);
  }

  return normalized;
}

function normalizeRecognitionFields(parsed) {
  const rawFields = parsed && typeof parsed === 'object' && !Array.isArray(parsed)
    ? parsed.fields && typeof parsed.fields === 'object' && !Array.isArray(parsed.fields)
      ? parsed.fields
      : parsed
    : null;

  if (!rawFields) {
    throw new BridgeError('模型未返回有效的结构化识别结果，请重试。', 'MODEL_OUTPUT_INVALID', 502);
  }

  const hasKnownField = FIELD_SPECS.some((spec) =>
    Object.prototype.hasOwnProperty.call(rawFields, spec.key),
  );

  if (!hasKnownField) {
    throw new BridgeError('模型返回的字段与约定不一致，请重试。', 'MODEL_OUTPUT_INVALID', 502);
  }

  const fields = {};

  for (const spec of FIELD_SPECS) {
    const raw = rawFields[spec.key];
    const rawValue = raw && typeof raw === 'object' && typeof raw.value === 'string' ? raw.value : '';
    const collapsed = rawValue.replace(/\s+/g, ' ').trim();
    const wasTruncated = collapsed.length > spec.maxLength;
    const value = collapsed.slice(0, spec.maxLength);
    const needsReview = raw?.needsReview !== false || !value || wasTruncated;

    fields[spec.key] = { value, needsReview };
  }

  return fields;
}

async function recognizeProductImage(ctx, image, signal, timedOut) {
  const selection = currentModelSelection(ctx);
  let modelInfo;

  try {
    modelInfo = await ctx.llm.resolveModelInfo(selection.provider, selection.model, signal);
  } catch (error) {
    throw toBridgeError(error);
  }

  if (Array.isArray(modelInfo?.inputModalities) && !modelInfo.inputModalities.includes('image')) {
    throw new BridgeError(
      `当前 DSH 默认模型 ${selection.provider}/${selection.model} 不支持图片输入，请在 DSH 中切换到 DeepSeek 多模态模型后重试。`,
      'UNSUPPORTED_IMAGE_INPUT',
      422,
    );
  }

  let imageRef;

  try {
    imageRef = await ctx.attachments.saveImage({
      data: image.bytes,
      mediaType: image.mediaType,
      name: image.fileName,
    });
  } catch {
    throw new BridgeError('图片无法被识别服务读取，请更换图片后重试。', 'INVALID_IMAGE', 400);
  }

  const efforts = new Set((modelInfo?.reasoning?.efforts ?? []).map((effort) => String(effort.id)));
  let reasoningEffort;

  if (efforts.has('off')) {
    reasoningEffort = 'off';
  } else if (efforts.has('low')) {
    reasoningEffort = 'low';
  }

  const startedAt = Date.now();
  let text = '';
  let finishReason;
  let stream;

  try {
    stream = ctx.llm.stream({
      provider: selection.provider,
      model: selection.model,
      reasoningEffort,
      temperature: 0.1,
      maxTokens: reasoningEffort === 'off' ? 1600 : 3200,
      system: SYSTEM_PROMPT,
      messages: [
        {
          role: 'user',
          content: [
            { type: 'image', attachment: imageRef },
            { type: 'text', text: '请识别图中主体产品的信息，并严格按约定返回 JSON。' },
          ],
        },
      ],
      signal,
    });

    for await (const chunk of stream) {
      if (chunk.type === 'text-delta') {
        text += chunk.text;
      } else if (chunk.type === 'finish') {
        finishReason = chunk.reason;
      }
    }
  } catch (error) {
    const bridgeError = toBridgeError(error);

    if (timedOut()) {
      throw new BridgeError('模型响应超时，请稍后重试。', 'MODEL_TIMEOUT', 504);
    }

    throw bridgeError;
  }

  if (finishReason?.kind === 'error' || finishReason?.kind === 'aborted') {
    if (timedOut()) {
      throw new BridgeError('模型响应超时，请稍后重试。', 'MODEL_TIMEOUT', 504);
    }

    const failure = finishReason.failure ?? {};
    const code = typeof failure.code === 'string' ? failure.code : 'MODEL_ERROR';
    const details = providerErrorDetails(code);
    throw new BridgeError(details.message, code, details.status);
  }

  if (!text.trim()) {
    const code = finishReason?.kind === 'max-tokens' ? 'MODEL_OUTPUT_TRUNCATED' : 'MODEL_OUTPUT_EMPTY';
    throw new BridgeError(
      code === 'MODEL_OUTPUT_TRUNCATED' ? '模型输出不完整，请重试。' : '模型没有返回可解析的内容，请重试。',
      code,
      502,
    );
  }

  let parsed;

  try {
    parsed = parseModelJson(text);
  } catch (error) {
    if (finishReason?.kind === 'max-tokens') {
      throw new BridgeError('模型输出不完整，请重试。', 'MODEL_OUTPUT_TRUNCATED', 502);
    }

    throw error;
  }

  const fields = normalizeRecognitionFields(parsed);

  return {
    fields,
    meta: {
      provider: selection.provider,
      model: selection.model,
      reasoningEffort: reasoningEffort ?? 'default',
      latencyMs: Date.now() - startedAt,
      image: {
        mediaType: imageRef.mediaType,
        width: imageRef.width,
        height: imageRef.height,
        bytes: imageRef.bytes,
      },
    },
  };
}

async function generatePromoDraft(ctx, product, signal, timedOut) {
  const selection = currentModelSelection(ctx);
  let modelInfo;

  try {
    modelInfo = await ctx.llm.resolveModelInfo(selection.provider, selection.model, signal);
  } catch (error) {
    throw toBridgeError(error);
  }

  const efforts = new Set((modelInfo?.reasoning?.efforts ?? []).map((effort) => String(effort.id)));
  let reasoningEffort;

  if (efforts.has('off')) {
    reasoningEffort = 'off';
  } else if (efforts.has('low')) {
    reasoningEffort = 'low';
  }

  const startedAt = Date.now();
  let text = '';
  let finishReason;
  let stream;

  try {
    stream = ctx.llm.stream({
      provider: selection.provider,
      model: selection.model,
      reasoningEffort,
      temperature: 0.7,
      maxTokens: reasoningEffort === 'off' ? 1400 : 3200,
      system: PROMO_SYSTEM_PROMPT,
      messages: [
        {
          role: 'user',
          content: [
            {
              type: 'text',
              text: `产品图片识别结果如下。needsReview 为 true 的字段尚未经人工确认，请谨慎使用：\n${JSON.stringify({ product }, null, 2)}\n\n请生成宣传初稿，并严格按约定返回 JSON。`,
            },
          ],
        },
      ],
      signal,
    });

    for await (const chunk of stream) {
      if (chunk.type === 'text-delta') {
        text += chunk.text;
      } else if (chunk.type === 'finish') {
        finishReason = chunk.reason;
      }
    }
  } catch (error) {
    if (timedOut()) {
      throw new BridgeError('模型响应超时，请稍后重试。', 'MODEL_TIMEOUT', 504);
    }

    throw toBridgeError(error);
  }

  if (finishReason?.kind === 'error' || finishReason?.kind === 'aborted') {
    if (timedOut()) {
      throw new BridgeError('模型响应超时，请稍后重试。', 'MODEL_TIMEOUT', 504);
    }

    const failure = finishReason.failure ?? {};
    const code = typeof failure.code === 'string' ? failure.code : 'MODEL_ERROR';
    const details = providerErrorDetails(code);
    throw new BridgeError(details.message, code, details.status);
  }

  if (!text.trim()) {
    const code = finishReason?.kind === 'max-tokens' ? 'MODEL_OUTPUT_TRUNCATED' : 'MODEL_OUTPUT_EMPTY';
    throw new BridgeError(
      code === 'MODEL_OUTPUT_TRUNCATED' ? '模型输出不完整，请重试。' : '模型没有返回可解析的内容，请重试。',
      code,
      502,
    );
  }

  let parsed;

  try {
    parsed = parseModelJson(text);
  } catch (error) {
    if (finishReason?.kind === 'max-tokens') {
      throw new BridgeError('模型输出不完整，请重试。', 'MODEL_OUTPUT_TRUNCATED', 502);
    }

    throw error;
  }

  const fields = normalizePromoFields(parsed);

  return {
    fields,
    meta: {
      provider: selection.provider,
      model: selection.model,
      reasoningEffort: reasoningEffort ?? 'default',
      latencyMs: Date.now() - startedAt,
    },
  };
}

function createRouteHandler(ctx, token, route) {
  return async (req, res) => {
    try {
      if (!isLoopback(req.socket.remoteAddress)) {
        sendError(res, 403, 'FORBIDDEN', '该识别桥接仅允许本机访问。');
        return;
      }

      if (!isAuthorized(req, token)) {
        sendError(res, 401, 'UNAUTHORIZED', '识别桥接凭据无效。');
        return;
      }

      if (route === 'health') {
        if (req.method !== 'GET') {
          sendError(res, 405, 'METHOD_NOT_ALLOWED', '该接口仅支持 GET 请求。', { Allow: 'GET' });
          return;
        }

        const selection = currentModelSelection(ctx);
        writeJson(res, 200, {
          ok: true,
          service: 'ai-creative-workbench-bridge',
          pluginVersion: PLUGIN_VERSION,
          provider: selection.provider,
          model: selection.model,
          updatedAt: new Date().toISOString(),
        });
        return;
      }

      if (req.method !== 'POST') {
        sendError(res, 405, 'METHOD_NOT_ALLOWED', '该接口仅支持 POST 请求。', { Allow: 'POST' });
        return;
      }

      const payload = await readJsonBody(req);
      const isPromo = route === 'promo';
      const image = isPromo ? null : validateRecognitionPayload(payload);
      const product = isPromo ? validatePromoPayload(payload) : null;
      const controller = new AbortController();
      let timedOut = false;
      const timer = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, MODEL_TIMEOUT_MS);
      const onClose = () => {
        if (!res.writableEnded) {
          controller.abort();
        }
      };

      res.on('close', onClose);

      try {
        const result = isPromo
          ? await generatePromoDraft(ctx, product, controller.signal, () => timedOut)
          : await recognizeProductImage(ctx, image, controller.signal, () => timedOut);
        writeJson(res, 200, {
          ok: true,
          fields: result.fields,
          meta: result.meta,
        });
      } catch (error) {
        let bridgeError = toBridgeError(error);

        if (timedOut && ['ABORTED', 'MODEL_ERROR'].includes(bridgeError.code)) {
          bridgeError = new BridgeError('模型响应超时，请稍后重试。', 'MODEL_TIMEOUT', 504);
        }

        console.error(
          `[ai-creative-bridge] ${isPromo ? 'promo-draft' : 'recognition'} failed (${bridgeError.code}): ${bridgeError.message}`,
        );
        sendError(res, bridgeError.status, bridgeError.code, bridgeError.message);
      } finally {
        clearTimeout(timer);
        res.off('close', onClose);
      }
    } catch (error) {
      if (res.writableEnded || res.destroyed) {
        return;
      }

      const bridgeError = error instanceof BridgeError
        ? error
        : new BridgeError('识别桥接发生内部错误，请稍后重试。', 'INTERNAL_ERROR', 500);

      if (!(error instanceof BridgeError)) {
        console.error('[ai-creative-bridge] unexpected route error:', error);
      }

      const extraHeaders = bridgeError.code === 'REQUEST_TOO_LARGE' ? { Connection: 'close' } : {};
      sendError(res, bridgeError.status, bridgeError.code, bridgeError.message, extraHeaders);
    }
  };
}

function writeDiscoveryFile(discovery) {
  mkdirSync(path.dirname(DISCOVERY_FILE), { recursive: true });
  writeFileSync(DISCOVERY_FILE, `${JSON.stringify(discovery, null, 2)}\n`, {
    encoding: 'utf8',
    mode: 0o600,
  });
}

export function apply(ctx) {
  const token = randomBytes(32).toString('hex');
  const baseUrl = `${ctx.webServer.getOrigin()}${ROUTE_PREFIX}`;

  ctx.effect(() => {
    const disposeRecognize = ctx.webServer.register({
      kind: 'exact',
      path: `${ROUTE_PREFIX}/recognize`,
      auth: 'anonymous',
      handler: createRouteHandler(ctx, token, 'recognize'),
    });
    const disposePromoDraft = ctx.webServer.register({
      kind: 'exact',
      path: `${ROUTE_PREFIX}/promo-draft`,
      auth: 'anonymous',
      handler: createRouteHandler(ctx, token, 'promo'),
    });
    const disposeHealth = ctx.webServer.register({
      kind: 'exact',
      path: `${ROUTE_PREFIX}/health`,
      auth: 'anonymous',
      handler: createRouteHandler(ctx, token, 'health'),
    });

    return () => {
      disposeHealth();
      disposePromoDraft();
      disposeRecognize();
    };
  });

  writeDiscoveryFile({
    baseUrl,
    token,
    pluginVersion: PLUGIN_VERSION,
    pid: process.pid,
    updatedAt: new Date().toISOString(),
  });

  ctx.effect(() => () => {
    try {
      const current = JSON.parse(readFileSync(DISCOVERY_FILE, 'utf8'));

      if (current.token === token) {
        rmSync(DISCOVERY_FILE, { force: true });
      }
    } catch {
      // 发现文件不存在或已被新实例覆盖时无需处理
    }
  });
}
