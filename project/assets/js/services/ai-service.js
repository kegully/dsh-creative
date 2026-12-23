import { PROMO_GENERATION, RECOGNITION } from '../config.js';
import { readFileAsBase64 } from '../utils/file-base64.js';

/**
 * 调用本地工作台识别接口。接口再通过 DSH 识别桥接插件调用 DSH 当前默认的
 * DeepSeek 多模态模型；浏览器不接触任何模型密钥或 DSH 访问凭据。
 *
 * @param {{ image: object }} context 当前状态快照
 * @param {{ signal?: AbortSignal }} options 由界面层控制取消
 * @returns {Promise<object>} 成功：{ ok: true, fields, meta }；
 *   失败：{ ok: false, aborted, code, message, status? }
 */
export async function recognizeProductImage(context, { signal } = {}) {
  const image = context?.image;

  if (!image || image.status !== 'ready' || !image.file) {
    return {
      ok: false,
      aborted: false,
      code: 'NO_IMAGE',
      message: '请先上传产品图片后再识别。'
    };
  }

  let base64;

  try {
    base64 = await readFileAsBase64(image.file);
  } catch {
    return {
      ok: false,
      aborted: false,
      code: 'IMAGE_READ_FAILED',
      message: '无法读取图片文件，请重新上传后重试。'
    };
  }

  let response;

  try {
    response = await fetch(RECOGNITION.endpoint, {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({
        image: {
          base64,
          mediaType: image.type || image.file.type || '',
          fileName: image.name || image.file.name || 'product-image'
        }
      }),
      signal
    });
  } catch (error) {
    if (error?.name === 'AbortError') {
      return {
        ok: false,
        aborted: true,
        code: 'ABORTED',
        message: '识别请求已取消。'
      };
    }

    return {
      ok: false,
      aborted: false,
      code: 'NETWORK_ERROR',
      message: '无法连接本地工作台识别服务，请确认服务正在运行后重试。'
    };
  }

  let payload = null;

  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok || !payload || payload.ok !== true) {
    return {
      ok: false,
      aborted: false,
      status: response.status,
      code: payload?.error?.code || 'RECOGNITION_FAILED',
      message: payload?.error?.message || `识别失败（HTTP ${response.status}），请稍后重试。`
    };
  }

  return {
    ok: true,
    fields: payload.fields,
    meta: payload.meta && typeof payload.meta === 'object' ? payload.meta : {}
  };
}

/**
 * 基于产品信息生成宣传初稿。产品字段可包含 needsReview 标记，模型会据此谨慎措辞。
 *
 * @param {{ product: Record<string, { value: string, needsReview: boolean }> }} context
 * @param {{ signal?: AbortSignal }} options
 * @returns {Promise<object>} 成功：{ ok: true, fields: { title, slogan, audience, extra }, meta }；
 *   失败：{ ok: false, aborted, code, message, status? }
 */
export async function generatePromoDraft(context, { signal } = {}) {
  const product = context?.product;

  if (!product || typeof product !== 'object') {
    return {
      ok: false,
      aborted: false,
      code: 'NO_PRODUCT_INFO',
      message: '没有可用于生成宣传初稿的产品信息，请先识别或填写产品信息。'
    };
  }

  let response;

  try {
    response = await fetch(PROMO_GENERATION.endpoint, {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({ product }),
      signal
    });
  } catch (error) {
    if (error?.name === 'AbortError') {
      return {
        ok: false,
        aborted: true,
        code: 'ABORTED',
        message: '宣传初稿生成已取消。'
      };
    }

    return {
      ok: false,
      aborted: false,
      code: 'NETWORK_ERROR',
      message: '无法连接本地工作台服务，请确认服务正在运行后重试。'
    };
  }

  let payload = null;

  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok || !payload || payload.ok !== true) {
    return {
      ok: false,
      aborted: false,
      status: response.status,
      code: payload?.error?.code || 'PROMO_DRAFT_FAILED',
      message: payload?.error?.message || `宣传初稿生成失败（HTTP ${response.status}），请稍后重试。`
    };
  }

  return {
    ok: true,
    fields: payload.fields,
    meta: payload.meta && typeof payload.meta === 'object' ? payload.meta : {}
  };
}
