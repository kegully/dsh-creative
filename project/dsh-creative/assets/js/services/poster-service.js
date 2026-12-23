import { POSTER_GENERATION } from '../config.js';

function makeError(message, code, status = 0) {
  const error = new Error(message);
  error.code = code || 'POSTER_REQUEST_FAILED';
  error.status = status;
  return error;
}

async function readJson(response) {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

/**
 * 读取三款海报的已保存状态与生图配置。
 * 浏览器只与本机后端通信；SiliconFlow Key 始终留在服务端环境变量或 .env 中。
 *
 * @param {{ signal?: AbortSignal }} options
 */
export async function fetchPosterState({ signal } = {}) {
  let response;

  try {
    response = await fetch(POSTER_GENERATION.stateEndpoint, {
      headers: { Accept: 'application/json' },
      cache: 'no-store',
      signal
    });
  } catch {
    throw makeError('无法连接本地工作台服务，请确认服务正在运行后重试。', 'NETWORK_ERROR', 0);
  }

  const payload = await readJson(response);

  if (!response.ok || !payload || payload.ok !== true) {
    throw makeError(
      payload?.error?.message || `读取海报状态失败（HTTP ${response.status}）。`,
      payload?.error?.code || 'POSTER_STATE_FAILED',
      response.status
    );
  }

  return {
    posters: payload.posters,
    generation: payload.generation && typeof payload.generation === 'object' ? payload.generation : {}
  };
}

/**
 * 生成某一款海报底图。每次请求只生成一款，由调用方按风格顺序串行调用，
 * 后端会在返回前保存 base_image；若失败，后端返回具体错误并保留先前成功结果。
 *
 * @param {'guofeng'|'youth'|'minimal'} styleKey
 * @param {{ signal?: AbortSignal }} options
 * @returns {Promise<object>} 成功：{ ok: true, style, poster, posters, generation, provider_status }；
 *   失败：{ ok: false, style, code, message, status, posters?, generation?, providerStatus? }
 */
export async function generatePosterBase(styleKey, { signal } = {}) {
  let response;

  try {
    response = await fetch(POSTER_GENERATION.generateEndpoint, {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({ style: styleKey }),
      signal
    });
  } catch (error) {
    if (error?.name === 'AbortError') {
      return {
        ok: false,
        style: styleKey,
        code: 'ABORTED',
        message: '海报生成请求已取消。'
      };
    }

    return {
      ok: false,
      style: styleKey,
      code: 'NETWORK_ERROR',
      message: '无法连接本地工作台服务，请确认服务正在运行后重试。'
    };
  }

  const payload = await readJson(response);

  if (!response.ok || !payload || payload.ok !== true) {
    return {
      ok: false,
      style: styleKey,
      status: response.status,
      code: payload?.error?.code || 'POSTER_GENERATION_FAILED',
      message: payload?.error?.message || `海报生成失败（HTTP ${response.status}），请稍后重试。`,
      providerStatus: payload?.error?.providerStatus,
      posters: payload?.posters,
      generation: payload?.generation
    };
  }

  return {
    ok: true,
    style: styleKey,
    poster: payload.poster,
    posters: payload.posters,
    generation: payload.generation,
    provider_status: payload.provider_status
  };
}

/**
 * 在某一款底图上进行中文文字排版。
 * 后端保留 base_image，仅写入 poster_image；成功后可下载成品。
 *
 * @param {'guofeng'|'youth'|'minimal'} styleKey
 * @param {{ signal?: AbortSignal }} options
 * @returns {Promise<object>} 成功：{ ok: true, style, poster, posters, generation, typography }；
 *   失败：{ ok: false, style, code, message, status, posters?, generation? }
 */
export async function typesetPoster(styleKey, { signal } = {}) {
  let response;

  try {
    response = await fetch(POSTER_GENERATION.typesetEndpoint, {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({ style: styleKey }),
      signal
    });
  } catch (error) {
    if (error?.name === 'AbortError') {
      return {
        ok: false,
        style: styleKey,
        code: 'ABORTED',
        message: '文字排版请求已取消。'
      };
    }

    return {
      ok: false,
      style: styleKey,
      code: 'NETWORK_ERROR',
      message: '无法连接本地工作台服务，请确认服务正在运行后重试。'
    };
  }

  const payload = await readJson(response);

  if (!response.ok || !payload || payload.ok !== true) {
    return {
      ok: false,
      style: styleKey,
      status: response.status,
      code: payload?.error?.code || 'POSTER_TYPESET_FAILED',
      message: payload?.error?.message || `文字海报生成失败（HTTP ${response.status}），请稍后重试。`,
      posters: payload?.posters,
      generation: payload?.generation
    };
  }

  return {
    ok: true,
    style: styleKey,
    poster: payload.poster,
    posters: payload.posters,
    generation: payload.generation,
    typography: payload.typography
  };
}
