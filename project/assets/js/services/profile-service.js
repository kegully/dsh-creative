import { PRODUCT_PROFILE } from '../config.js';
import { readFileAsBase64 } from '../utils/file-base64.js';

function makeError(message, code, status) {
  const error = new Error(message);
  error.code = code || 'PROFILE_REQUEST_FAILED';
  error.status = status || 0;
  return error;
}

async function requestProfile(url, { method = 'GET', body, signal } = {}) {
  const headers = { Accept: 'application/json' };

  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  let response;

  try {
    response = await fetch(url, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
      cache: 'no-store'
    });
  } catch {
    throw makeError('无法连接本地工作台服务，请确认服务正在运行后重试。', 'NETWORK_ERROR', 0);
  }

  let payload = null;

  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok || !payload || payload.ok !== true) {
    throw makeError(
      payload?.error?.message || `产品资料请求失败（HTTP ${response.status}）。`,
      payload?.error?.code || 'PROFILE_REQUEST_FAILED',
      response.status
    );
  }

  return payload;
}

export async function fetchProductProfile() {
  const payload = await requestProfile(PRODUCT_PROFILE.endpoint);
  return payload.profile;
}

/**
 * 保存当前可编辑状态。image、unified 与 revision 由服务器维护。
 *
 * @param {{
 *   originalRecognition: object | null,
 *   currentProduct: Record<string, { value: string, needsReview: boolean }>,
 *   currentPromo: Record<string, string>,
 *   promoDraft: object | null,
 *   promoOwnership: 'empty' | 'auto' | 'user',
 *   confirmedProduct: object | null
 * }} state
 */
export async function saveProductProfile(state) {
  const payload = await requestProfile(PRODUCT_PROFILE.endpoint, {
    method: 'PUT',
    body: {
      originalRecognition: state.originalRecognition,
      currentProduct: state.currentProduct,
      currentPromo: state.currentPromo,
      promoDraft: state.promoDraft,
      promoOwnership: state.promoOwnership,
      confirmedProduct: state.confirmedProduct
    }
  });
  return payload.profile;
}

export async function uploadProfileImage(file, width, height) {
  const base64 = await readFileAsBase64(file);
  const payload = await requestProfile(PRODUCT_PROFILE.imageEndpoint, {
    method: 'POST',
    body: {
      image: {
        base64,
        mediaType: file.type || '',
        fileName: file.name || 'product-image',
        width,
        height
      }
    }
  });
  return payload.profile;
}

export async function deleteProfileImage() {
  const payload = await requestProfile(PRODUCT_PROFILE.imageEndpoint, { method: 'DELETE' });
  return payload.profile;
}

export async function deleteProductProfile() {
  const payload = await requestProfile(PRODUCT_PROFILE.endpoint, { method: 'DELETE' });
  return payload.profile;
}

export async function fetchProfileImageBlob(image) {
  if (!image || typeof image.url !== 'string') {
    throw makeError('没有已保存的产品图片。', 'IMAGE_NOT_FOUND', 404);
  }

  let response;

  try {
    response = await fetch(image.url, { cache: 'no-store' });
  } catch {
    throw makeError('无法读取已保存的产品图片。', 'NETWORK_ERROR', 0);
  }

  if (!response.ok) {
    throw makeError('已保存的产品图片无法读取。', 'IMAGE_NOT_FOUND', response.status);
  }

  return response.blob();
}
