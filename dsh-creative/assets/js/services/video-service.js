import { VIDEO_GENERATION } from '../config.js';

function makeError(message, code, status = 0) {
  const error = new Error(message);
  error.code = code || 'VIDEO_REQUEST_FAILED';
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

async function requestJson(endpoint, method, payload, { signal, fallbackMessage, fallbackCode } = {}) {
  let response;

  try {
    response = await fetch(endpoint, {
      method,
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json'
      },
      body: JSON.stringify(payload),
      signal
    });
  } catch (error) {
    return {
      ok: false,
      status: 0,
      code: error?.name === 'AbortError' ? 'ABORTED' : 'NETWORK_ERROR',
      message: error?.name === 'AbortError'
        ? '视频请求已取消。'
        : '无法连接本地工作台服务，请确认服务正在运行后重试。'
    };
  }

  const payloadData = await readJson(response);

  if (!response.ok || !payloadData || payloadData.ok !== true) {
    return {
      ok: false,
      status: response.status,
      code: payloadData?.error?.code || fallbackCode || 'VIDEO_REQUEST_FAILED',
      message: payloadData?.error?.message || fallbackMessage || `视频请求失败（HTTP ${response.status}），请稍后重试。`,
      video: payloadData?.video,
      generation: payloadData?.generation
    };
  }

  return {
    ok: true,
    status: response.status,
    video: payloadData.video,
    generation: payloadData.generation,
    requestId: payloadData.requestId
  };
}

/**
 * 读取视频素材、提示词、当前任务与成品状态。
 *
 * @param {{ signal?: AbortSignal }} options
 * @returns {Promise<{ video: object, generation: object }>}
 */
export async function fetchVideoState({ signal } = {}) {
  let response;

  try {
    response = await fetch(VIDEO_GENERATION.stateEndpoint, {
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
      payload?.error?.message || `读取视频状态失败（HTTP ${response.status}）。`,
      payload?.error?.code || 'VIDEO_STATE_FAILED',
      response.status
    );
  }

  return {
    video: payload.video,
    generation: payload.generation && typeof payload.generation === 'object' ? payload.generation : {}
  };
}

/**
 * 选择一款海报的原始底图作为视频首帧，并由服务端自动生成初始提示词。
 *
 * @param {'guofeng'|'youth'|'minimal'} styleKey
 * @param {{ signal?: AbortSignal }} options
 */
export async function selectVideoSource(styleKey, { signal } = {}) {
  return requestJson(
    VIDEO_GENERATION.selectEndpoint,
    'POST',
    { style: styleKey },
    {
      signal,
      fallbackCode: 'VIDEO_SELECT_FAILED',
      fallbackMessage: '选择视频素材失败，请稍后重试。'
    }
  );
}

/**
 * 保存用户修改后的视频提示词。
 *
 * @param {string} prompt
 * @param {{ signal?: AbortSignal }} options
 */
export async function saveVideoPrompt(prompt, { signal } = {}) {
  return requestJson(
    VIDEO_GENERATION.promptEndpoint,
    'PUT',
    { prompt },
    {
      signal,
      fallbackCode: 'VIDEO_PROMPT_SAVE_FAILED',
      fallbackMessage: '保存视频提示词失败，请稍后重试。'
    }
  );
}

/**
 * 提交真实视频生成任务。成功时返回 requestId；后续由后端定期查询并下载成品。
 *
 * @param {string} prompt
 * @param {{ signal?: AbortSignal }} options
 */
export async function generateVideo(prompt, { signal } = {}) {
  return requestJson(
    VIDEO_GENERATION.generateEndpoint,
    'POST',
    { prompt },
    {
      signal,
      fallbackCode: 'VIDEO_GENERATION_FAILED',
      fallbackMessage: '提交视频生成任务失败，请稍后重试。'
    }
  );
}
