import { FIELD_BINDINGS, POSTER_GENERATION, PRODUCT_PROFILE, PROMO_GENERATION, RECOGNITION, VIDEO_GENERATION } from './config.js';
import { createStore } from './store.js';
import { generatePromoDraft, recognizeProductImage } from './services/ai-service.js';
import { fetchPosterState, generatePosterBase, typesetPoster } from './services/poster-service.js';
import { fetchVideoState, generateVideo, saveVideoPrompt, selectVideoSource } from './services/video-service.js';
import {
  deleteProfileImage,
  deleteProductProfile,
  fetchProductProfile,
  fetchProfileImageBlob,
  saveProductProfile,
  uploadProfileImage
} from './services/profile-service.js';
import { formatFileSize, getImageFormatLabel, validateImageFile } from './utils/image-file.js';

const SAMPLE_IMAGE_URL = new URL('../images/sample-product.jpg', import.meta.url).href;
const PRODUCT_KEYS = RECOGNITION.fieldKeys;
const PROMO_KEYS = PRODUCT_PROFILE.promoFieldKeys;
const POSTER_STYLE_KEYS = POSTER_GENERATION.styles.map((style) => style.key);
const POSTER_STYLE_META = Object.fromEntries(POSTER_GENERATION.styles.map((style) => [style.key, style]));
const SAVE_DEBOUNCE_MS = 350;
const POSTER_FATAL_ERROR_CODES = new Set([
  'NETWORK_ERROR',
  'ABORTED',
  'SILICONFLOW_API_KEY_MISSING',
  'POSTER_PREREQUISITES_MISSING',
  'SILICONFLOW_DAILY_LIMIT',
  'SILICONFLOW_AUTH_FAILED',
  'SILICONFLOW_PROVIDER_RATE_LIMITED',
  'SILICONFLOW_TIMEOUT',
  'SILICONFLOW_UNAVAILABLE',
  'SILICONFLOW_RATE_STATE_ERROR',
  'POSTER_STATE_IO_ERROR',
  'UNEXPECTED_ERROR',
  'INTERNAL_ERROR'
]);

const PRODUCT_LABELS = Object.freeze({
  name: '产品名称',
  category: '产品类别',
  appearance: '外观特征',
  colors: '主要颜色',
  culture: '文化元素',
  sellingPoints: '产品卖点'
});

const CONNECTION_ERROR_CODES = new Set([
  'RECOGNITION_UNAVAILABLE',
  'RECOGNITION_BRIDGE_UNAUTHORIZED',
  'NETWORK_ERROR'
]);

const TOAST_MARKS = Object.freeze({
  warning: 'i',
  success: '✓',
  error: '!'
});

function getElement(id) {
  const element = document.getElementById(id);

  if (!element) {
    throw new Error(`页面缺少必要的元素：#${id}`);
  }

  return element;
}

const ui = {
  imageInput: getElement('imageInput'),
  uploadArea: getElement('uploadArea'),
  uploadTrigger: getElement('uploadTrigger'),
  previewPane: getElement('previewPane'),
  imagePreview: getElement('imagePreview'),
  imageStatus: getElement('imageStatus'),
  uploadError: getElement('uploadError'),
  uploadSamples: getElement('uploadSamples'),
  sampleButton: getElement('sampleButton'),
  previewMeta: getElement('previewMeta'),
  imageName: getElement('imageName'),
  imageInfo: getElement('imageInfo'),
  reuploadButton: getElement('reuploadButton'),
  removeImageButton: getElement('removeImageButton'),
  productForm: getElement('productForm'),
  modelStatusPill: getElement('modelStatusPill'),
  modelStatusText: getElement('modelStatusText'),
  actionBarTag: getElement('actionBarTag'),
  recognitionStatus: getElement('recognitionStatus'),
  recognitionNotice: getElement('recognitionNotice'),
  recognitionNoticeTitle: getElement('recognitionNoticeTitle'),
  recognitionNoticeText: getElement('recognitionNoticeText'),
  recognitionBadge: getElement('recognitionBadge'),
  posterActionButton: getElement('posterActionButton'),
  posterActionBadge: getElement('posterActionBadge'),
  confirmProductButton: getElement('confirmProductButton'),
  confirmProductButtonText: getElement('confirmProductButtonText'),
  promoStatus: getElement('promoStatus'),
  generatePromoButton: getElement('generatePromoButton'),
  generatePromoButtonText: getElement('generatePromoButtonText'),
  promoNotice: getElement('promoNotice'),
  promoNoticeTitle: getElement('promoNoticeTitle'),
  promoNoticeText: getElement('promoNoticeText'),
  posterStatus: getElement('posterStatus'),
  posterTypesetButton: getElement('posterTypesetButton'),
  posterTypesetButtonText: getElement('posterTypesetButtonText'),
  posterTypesetStatus: getElement('posterTypesetStatus'),
  posterTypesetSettings: getElement('posterTypesetSettings'),
  posterTypesetSettingsBody: getElement('posterTypesetSettingsBody'),
  posterNotice: getElement('posterNotice'),
  posterNoticeTitle: getElement('posterNoticeTitle'),
  posterNoticeText: getElement('posterNoticeText'),
  videoActionButton: getElement('videoActionButton'),
  videoActionBadge: getElement('videoActionBadge'),
  videoStatus: getElement('videoStatus'),
  videoNotice: getElement('videoNotice'),
  videoNoticeTitle: getElement('videoNoticeTitle'),
  videoNoticeText: getElement('videoNoticeText'),
  videoStage: getElement('videoStage'),
  videoPlaceholder: getElement('videoPlaceholder'),
  videoPlaceholderTitle: getElement('videoPlaceholderTitle'),
  videoPlaceholderCopy: getElement('videoPlaceholderCopy'),
  videoPlaceholderBadge: getElement('videoPlaceholderBadge'),
  videoReferenceImage: getElement('videoReferenceImage'),
  videoReferenceCaption: getElement('videoReferenceCaption'),
  videoReferenceName: getElement('videoReferenceName'),
  resultVideo: getElement('resultVideo'),
  videoLoading: getElement('videoLoading'),
  videoLoadingText: getElement('videoLoadingText'),
  videoSourceSummary: getElement('videoSourceSummary'),
  videoFormatSummary: getElement('videoFormatSummary'),
  videoPrompt: getElement('videoPrompt'),
  videoPromptMeta: getElement('videoPromptMeta'),
  videoGenerateButton: getElement('videoGenerateButton'),
  videoGenerateButtonText: getElement('videoGenerateButtonText'),
  videoOutputTitle: getElement('videoOutputTitle'),
  videoOutputMeta: getElement('videoOutputMeta'),
  videoDownload: getElement('videoDownload'),
  saveStatePill: getElement('saveStatePill'),
  retrySaveButton: getElement('retrySaveButton'),
  originalRecognitionStatus: getElement('originalRecognitionStatus'),
  originalRecognitionMeta: getElement('originalRecognitionMeta'),
  currentDataStatus: getElement('currentDataStatus'),
  saveStateText: getElement('saveStateText'),
  confirmedProductStatus: getElement('confirmedProductStatus'),
  confirmedProductMeta: getElement('confirmedProductMeta'),
  unifiedDataStatus: getElement('unifiedDataStatus'),
  unifiedDataMeta: getElement('unifiedDataMeta'),
  dataPreviewDetails: getElement('dataPreviewDetails'),
  productDataPreview: getElement('productDataPreview'),
  toastRegion: getElement('toastRegion')
};

const recognitionButton = document.querySelector('[data-action="recognition"]');

if (!recognitionButton) {
  throw new Error('页面缺少“识别产品信息”按钮。');
}

const recognitionSubtitle = recognitionButton.querySelector('.action-text small');

if (!recognitionSubtitle) {
  throw new Error('页面缺少识别按钮的说明文字。');
}

const posterActionSubtitle = ui.posterActionButton.querySelector('.action-text small');

if (!posterActionSubtitle) {
  throw new Error('页面缺少海报按钮的说明文字。');
}

const productFieldInputs = {};
const promoFieldInputs = {};
const productReviewFlags = {};

for (const key of PRODUCT_KEYS) {
  productFieldInputs[key] = getElement(FIELD_BINDINGS.product[key]);

  const flag = document.querySelector(`[data-review-flag="${key}"]`);

  if (!flag) {
    throw new Error(`页面缺少字段确认标记：${key}`);
  }

  productReviewFlags[key] = flag;
}

for (const key of PROMO_KEYS) {
  promoFieldInputs[key] = getElement(FIELD_BINDINGS.promo[key]);
}

const allFieldInputs = [...Object.values(productFieldInputs), ...Object.values(promoFieldInputs)];

const posterCards = {};

for (const style of POSTER_GENERATION.styles) {
  const key = style.key;
  const card = document.querySelector(`[data-poster-style="${key}"]`);

  if (!card) {
    throw new Error(`页面缺少海报卡片：${key}`);
  }

  const findPart = (selector) => {
    const element = card.querySelector(selector);

    if (!element) {
      throw new Error(`页面缺少海报卡片元素：${key} ${selector}`);
    }

    return element;
  };

  posterCards[key] = {
    key,
    meta: style,
    card,
    stage: findPart(`[data-poster-stage="${key}"]`),
    placeholder: findPart(`[data-poster-placeholder="${key}"]`),
    image: findPart(`[data-poster-image="${key}"]`),
    loading: findPart(`[data-poster-loading="${key}"]`),
    loadingText: findPart(`[data-poster-loading-text="${key}"]`),
    badge: findPart(`[data-poster-badge="${key}"]`),
    error: findPart(`[data-poster-error="${key}"]`),
    regenerate: findPart(`[data-poster-regenerate="${key}"]`),
    download: findPart(`[data-poster-download="${key}"]`),
    videoSource: findPart(`[data-video-source="${key}"]`),
    videoSourceLabel: findPart(`[data-video-source-label="${key}"]`)
  };
}

const store = createStore();

let dragDepth = 0;
let toastTimer = 0;
let sampleLoading = false;
let imageBusy = false;
let profileHydrating = true;
let profileLoaded = false;
let profileRevision = 0;
let profileSavedAt = null;

let originalRecognition = null;
let productNeedsReview = createFlagMap(false);
let confirmedProduct = null;
let confirmedInvalidated = false;
let promoDraft = null;
let promoOwnership = 'empty';

let recognitionAvailable = null;
let recognitionAvailabilityMessage = '';
let recognitionServiceInfo = null;
let recognitionStatusInFlight = false;

let recognitionBusy = false;
let promoBusy = false;
let confirming = false;

let posterState = createEmptyPosterState();
let posterGeneration = null;
let posterStateLoaded = false;
let posterLoadError = '';
let posterBusy = false;
let posterBusyKind = null;
let posterActiveStyle = null;
let posterMode = null;
let posterTransientErrors = {};
let posterTypesetTransientErrors = {};
let posterTypographySettingsSignature = '';

let videoState = createEmptyVideoState();
let videoGeneration = null;
let videoStateLoaded = false;
let videoLoadError = '';
let videoOperation = null;
let videoPromptDirty = false;
let videoPromptSaveTimer = null;
let videoPromptSavePromise = null;
let videoPollTimer = null;
let videoPollInFlight = false;
let videoTransientError = null;

let saveStatus = 'idle';
let saveError = '';
let saveDirty = false;
let saveTimer = null;
let saveLoopPromise = null;

/* --------------------------------------------------------------------------
   通用工具
   -------------------------------------------------------------------------- */

function createFlagMap(value) {
  return Object.fromEntries(PRODUCT_KEYS.map((key) => [key, value]));
}

function cloneJson(value) {
  return value === null || value === undefined ? value : JSON.parse(JSON.stringify(value));
}

function utcNowIso() {
  return new Date().toISOString();
}

function formatTime(iso) {
  if (!iso) {
    return '';
  }

  const date = new Date(iso);

  if (Number.isNaN(date.getTime())) {
    return '';
  }

  const today = new Date();
  const sameDay = date.toDateString() === today.toDateString();

  return date
    .toLocaleString('zh-CN', sameDay
      ? { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }
      : { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })
    .replace(/\//g, '-');
}

function isBusy() {
  return recognitionBusy
    || promoBusy
    || confirming
    || posterBusy
    || videoOperation !== null
    || isVideoJobActive()
    || imageBusy
    || sampleLoading
    || profileHydrating;
}

function createEmptyPosterStyle(key) {
  const meta = POSTER_STYLE_META[key] || { key, name: key, chip: '' };

  return {
    key,
    name: meta.name,
    chip: meta.chip,
    base_image: null,
    poster_image: null,
    typeset: normalizePosterTypesetRecord(null, false),
    status: 'idle',
    error: null,
    last_attempt: null
  };
}

function createEmptyPosterState() {
  return {
    version: 1,
    updatedAt: null,
    styles: Object.fromEntries(POSTER_STYLE_KEYS.map((key) => [key, createEmptyPosterStyle(key)]))
  };
}

function normalizePosterImageRecord(raw) {
  if (!raw || typeof raw !== 'object' || typeof raw.url !== 'string' || !raw.url) {
    return null;
  }

  return {
    ...raw,
    width: Number(raw.width) || 0,
    height: Number(raw.height) || 0
  };
}

function normalizePosterErrorRecord(raw) {
  if (!raw) {
    return null;
  }

  if (typeof raw === 'string') {
    return { code: 'POSTER_ERROR', message: raw };
  }

  if (typeof raw !== 'object') {
    return null;
  }

  return {
    ...raw,
    code: typeof raw.code === 'string' && raw.code ? raw.code : 'POSTER_ERROR',
    message: typeof raw.message === 'string' && raw.message ? raw.message : '海报生成失败，请稍后重试。'
  };
}

function normalizePosterTypesetRecord(raw, hasPoster) {
  if (!raw || typeof raw !== 'object') {
    return {
      status: hasPoster ? 'ready' : 'idle',
      error: null,
      last_attempt: null
    };
  }

  return {
    status: ['idle', 'ready', 'error'].includes(raw.status)
      ? raw.status
      : hasPoster ? 'ready' : 'idle',
    error: normalizePosterErrorRecord(raw.error),
    last_attempt: raw.last_attempt && typeof raw.last_attempt === 'object' ? raw.last_attempt : null
  };
}

function normalizePosterState(raw) {
  const normalized = createEmptyPosterState();

  if (!raw || typeof raw !== 'object') {
    return normalized;
  }

  normalized.updatedAt = typeof raw.updatedAt === 'string' ? raw.updatedAt : null;
  const styles = raw.styles && typeof raw.styles === 'object' ? raw.styles : {};

  for (const key of POSTER_STYLE_KEYS) {
    const source = styles[key];

    if (!source || typeof source !== 'object') {
      continue;
    }

    const baseImage = normalizePosterImageRecord(source.base_image);
    const posterImage = normalizePosterImageRecord(source.poster_image);
    const status = ['idle', 'ready', 'error'].includes(source.status)
      ? source.status
      : baseImage ? 'ready' : 'idle';

    normalized.styles[key] = {
      ...normalized.styles[key],
      base_image: baseImage,
      poster_image: posterImage,
      typeset: normalizePosterTypesetRecord(source.typeset, Boolean(posterImage)),
      status,
      error: normalizePosterErrorRecord(source.error),
      last_attempt: source.last_attempt && typeof source.last_attempt === 'object'
        ? source.last_attempt
        : null
    };
  }

  return normalized;
}

function createEmptyVideoSelection() {
  return {
    style: null,
    style_name: null,
    selected_at: null,
    base_image: null,
    reference_image: null,
    prompt: '',
    prompt_source: 'auto',
    prompt_updated_at: null,
    product_digest: null,
    stale: false,
    stale_reasons: []
  };
}

function createEmptyVideoJob() {
  return {
    status: 'idle',
    request_id: null,
    provider_status: null,
    provider_reason: '',
    error: null,
    style: null,
    style_name: null,
    prompt: null,
    base_image: null,
    reference_image: null,
    params: null,
    submitted_at: null,
    last_checked_at: null,
    finished_at: null,
    provider: null,
    poll: {
      attempts: 0,
      consecutive_errors: 0,
      last_error: null
    }
  };
}

function createEmptyVideoState() {
  return {
    version: 1,
    updatedAt: null,
    selection: createEmptyVideoSelection(),
    job: createEmptyVideoJob(),
    output: null
  };
}

function normalizeVideoErrorRecord(raw) {
  if (!raw || typeof raw !== 'object') {
    return null;
  }

  return {
    ...raw,
    code: typeof raw.code === 'string' && raw.code ? raw.code : 'VIDEO_ERROR',
    message: typeof raw.message === 'string' && raw.message
      ? raw.message
      : '视频生成失败，请稍后重试。',
    provider_status: Number.isInteger(raw.provider_status) ? raw.provider_status : null,
    at: typeof raw.at === 'string' ? raw.at : null
  };
}

function normalizeVideoImageRecord(raw) {
  if (!raw || typeof raw !== 'object') {
    return null;
  }

  return {
    ...raw,
    url: typeof raw.url === 'string' ? raw.url : '',
    width: Number(raw.width) || 0,
    height: Number(raw.height) || 0
  };
}

function normalizeVideoStaleReason(raw) {
  if (!raw || typeof raw !== 'object') {
    return null;
  }

  const message = typeof raw.message === 'string' ? raw.message.trim() : '';

  if (!message) {
    return null;
  }

  return {
    code: typeof raw.code === 'string' && raw.code ? raw.code : 'VIDEO_SELECTION_STALE',
    message
  };
}

function normalizeVideoSelection(raw) {
  const empty = createEmptyVideoSelection();

  if (!raw || typeof raw !== 'object') {
    return empty;
  }

  const style = typeof raw.style === 'string' && POSTER_STYLE_KEYS.includes(raw.style)
    ? raw.style
    : null;

  if (!style) {
    return empty;
  }

  const meta = POSTER_STYLE_META[style] || { style, name: style };
  const staleReasons = Array.isArray(raw.stale_reasons)
    ? raw.stale_reasons.map(normalizeVideoStaleReason).filter(Boolean)
    : [];

  return {
    style,
    style_name: typeof raw.style_name === 'string' && raw.style_name ? raw.style_name : meta.name,
    selected_at: typeof raw.selected_at === 'string' ? raw.selected_at : null,
    base_image: normalizeVideoImageRecord(raw.base_image),
    reference_image: normalizeVideoImageRecord(raw.reference_image),
    prompt: typeof raw.prompt === 'string' ? raw.prompt : '',
    prompt_source: raw.prompt_source === 'user' ? 'user' : 'auto',
    prompt_updated_at: typeof raw.prompt_updated_at === 'string' ? raw.prompt_updated_at : null,
    product_digest: typeof raw.product_digest === 'string' ? raw.product_digest : null,
    stale: raw.stale === true || staleReasons.length > 0,
    stale_reasons: staleReasons
  };
}

function normalizeVideoPoll(raw) {
  if (!raw || typeof raw !== 'object') {
    return { attempts: 0, consecutive_errors: 0, last_error: null };
  }

  return {
    attempts: Number(raw.attempts) || 0,
    consecutive_errors: Number(raw.consecutive_errors) || 0,
    last_error: normalizeVideoErrorRecord(raw.last_error)
  };
}

function normalizeVideoJob(raw) {
  const empty = createEmptyVideoJob();

  if (!raw || typeof raw !== 'object') {
    return empty;
  }

  return {
    ...empty,
    ...raw,
    status: ['idle', 'queued', 'processing', 'succeeded', 'failed'].includes(raw.status)
      ? raw.status
      : 'idle',
    request_id: typeof raw.request_id === 'string' ? raw.request_id : null,
    provider_status: typeof raw.provider_status === 'string' ? raw.provider_status : null,
    provider_reason: typeof raw.provider_reason === 'string' ? raw.provider_reason : '',
    error: normalizeVideoErrorRecord(raw.error),
    style: typeof raw.style === 'string' && POSTER_STYLE_KEYS.includes(raw.style) ? raw.style : null,
    style_name: typeof raw.style_name === 'string' ? raw.style_name : null,
    prompt: typeof raw.prompt === 'string' ? raw.prompt : null,
    base_image: normalizeVideoImageRecord(raw.base_image),
    reference_image: normalizeVideoImageRecord(raw.reference_image),
    params: raw.params && typeof raw.params === 'object' ? raw.params : null,
    submitted_at: typeof raw.submitted_at === 'string' ? raw.submitted_at : null,
    last_checked_at: typeof raw.last_checked_at === 'string' ? raw.last_checked_at : null,
    finished_at: typeof raw.finished_at === 'string' ? raw.finished_at : null,
    provider: raw.provider && typeof raw.provider === 'object' ? raw.provider : null,
    poll: normalizeVideoPoll(raw.poll)
  };
}

function normalizeVideoOutput(raw) {
  if (!raw || typeof raw !== 'object' || typeof raw.url !== 'string' || !raw.url) {
    return null;
  }

  const style = typeof raw.style === 'string' && POSTER_STYLE_KEYS.includes(raw.style)
    ? raw.style
    : null;

  return {
    request_id: typeof raw.request_id === 'string' ? raw.request_id : null,
    style,
    style_name: typeof raw.style_name === 'string' ? raw.style_name : null,
    prompt: typeof raw.prompt === 'string' ? raw.prompt : null,
    params: raw.params && typeof raw.params === 'object' ? raw.params : null,
    provider_status: typeof raw.provider_status === 'string' ? raw.provider_status : null,
    provider: raw.provider && typeof raw.provider === 'object' ? raw.provider : null,
    file: typeof raw.file === 'string' ? raw.file : null,
    relative_path: typeof raw.relative_path === 'string' ? raw.relative_path : null,
    url: raw.url,
    media_type: typeof raw.media_type === 'string' ? raw.media_type : null,
    bytes: Number(raw.bytes) || 0,
    sha256: typeof raw.sha256 === 'string' ? raw.sha256 : null,
    saved_at: typeof raw.saved_at === 'string' ? raw.saved_at : null
  };
}

function normalizeVideoState(raw) {
  const normalized = createEmptyVideoState();

  if (!raw || typeof raw !== 'object') {
    return normalized;
  }

  normalized.updatedAt = typeof raw.updatedAt === 'string' ? raw.updatedAt : null;
  normalized.selection = normalizeVideoSelection(raw.selection);
  normalized.job = normalizeVideoJob(raw.job);
  normalized.output = normalizeVideoOutput(raw.output);
  return normalized;
}

function isVideoJobActive() {
  return Boolean(videoState?.job && ['queued', 'processing'].includes(videoState.job.status));
}

function isPosterPrerequisitesReady() {
  const image = store.getState().image;

  return confirmedProduct !== null && image.status === 'ready' && Boolean(image.file);
}

function getPosterImageCount(kind) {
  return POSTER_STYLE_KEYS.filter((key) => Boolean(posterState?.styles?.[key]?.[kind])).length;
}

function areAllPosterBasesReady() {
  return getPosterImageCount('base_image') === POSTER_STYLE_KEYS.length;
}

function isPosterTypographyAvailable() {
  const typography = posterGeneration?.typography;

  return !typography || typography.available !== false;
}

function getPosterTypographyUnavailableMessage() {
  const typography = posterGeneration?.typography;

  if (typography && typography.available === false) {
    return typography.message || '海报文字排版依赖未安装，请先安装项目依赖。';
  }

  return '';
}

function isVideoModuleAvailable() {
  return !videoGeneration || videoGeneration.available !== false;
}

function getVideoModuleUnavailableMessage() {
  if (videoGeneration && videoGeneration.available === false) {
    return videoGeneration.message || '视频首帧适配依赖不可用，请先安装项目依赖。';
  }

  return '';
}

function isVideoKeyConfigured() {
  return !videoGeneration || videoGeneration.api_key_configured !== false;
}

function isVideoSourceAvailable(styleKey) {
  return confirmedProduct !== null
    && isVideoModuleAvailable()
    && Boolean(posterState?.styles?.[styleKey]?.base_image);
}

function getCurrentVideoPrompt() {
  return ui.videoPrompt.value;
}

function getVideoStaleReasons() {
  const selection = videoState.selection;

  if (!selection.style) {
    return [];
  }

  const reasons = Array.isArray(selection.stale_reasons)
    ? [...selection.stale_reasons]
    : [];
  const addReason = (reason) => {
    if (!reasons.some((item) => item.code === reason.code)) {
      reasons.push(reason);
    }
  };
  const currentBase = posterState?.styles?.[selection.style]?.base_image;
  const storedBase = selection.base_image || {};

  if (!currentBase) {
    addReason({
      code: 'BASE_MISSING',
      message: '所选海报的原始底图已不存在，请重新选择视频素材。'
    });
  } else if (
    currentBase.file !== storedBase.file
    || currentBase.relative_path !== storedBase.relative_path
    || currentBase.saved_at !== storedBase.saved_at
  ) {
    addReason({
      code: 'BASE_CHANGED',
      message: '所选海报的原始底图已经更新，请重新选择视频素材。'
    });
  }

  if (confirmedProduct === null) {
    addReason({
      code: 'PRODUCT_UNCONFIRMED',
      message: '产品信息已变更或待重新确认，请重新确认后选择视频素材。'
    });
  }

  if (!selection.reference_image || !selection.reference_image.url) {
    addReason({
      code: 'REFERENCE_MISSING',
      message: '视频首帧参考图文件缺失，请重新选择视频素材。'
    });
  }

  return reasons;
}

function getVideoGenerateBlockReason() {
  if (!videoStateLoaded) {
    return '视频状态尚未读取，请稍后重试。';
  }

  if (!videoState.selection.style) {
    return '请先在海报卡片上点击“选作视频素材”。';
  }

  if (confirmedProduct === null) {
    return '请先确认产品信息，再生成视频。';
  }

  if (!isVideoModuleAvailable()) {
    return getVideoModuleUnavailableMessage() || '视频首帧适配依赖不可用。';
  }

  if (!isVideoKeyConfigured()) {
    return '尚未配置 SILICONFLOW_API_KEY，请在项目根目录 .env 中配置后刷新页面。';
  }

  if (!videoState.selection.reference_image || !videoState.selection.reference_image.url) {
    return '视频首帧参考图缺失，请重新选择视频素材。';
  }

  const staleReasons = getVideoStaleReasons();

  if (staleReasons.length > 0) {
    return staleReasons[0].message;
  }

  if (isVideoJobActive()) {
    return '视频正在生成中，请等待完成后再提交。';
  }

  if (videoOperation !== null) {
    return '正在处理视频请求，请稍候。';
  }

  if (!getCurrentVideoPrompt().trim()) {
    return '请填写视频提示词后再生成。';
  }

  return '';
}

function getVideoSourceBlockReason(styleKey) {
  if (isBusy()) {
    return '正在处理当前操作，请稍候。';
  }

  if (confirmedProduct === null) {
    return '请先确认产品信息，再选择视频素材。';
  }

  if (!isVideoModuleAvailable()) {
    return getVideoModuleUnavailableMessage() || '视频首帧适配依赖不可用。';
  }

  if (!posterState?.styles?.[styleKey]?.base_image) {
    return '请先生成该风格的海报底图。';
  }

  return '';
}

function getVideoPollIntervalMs() {
  return VIDEO_GENERATION.defaultPollIntervalMs || 2500;
}

function posterStyleName(styleKey) {
  return POSTER_STYLE_META[styleKey]?.name || styleKey;
}

function getProductFieldsFromForm() {
  const product = store.getState().product;

  return Object.fromEntries(
    PRODUCT_KEYS.map((key) => [
      key,
      {
        value: typeof product[key] === 'string' ? product[key] : '',
        needsReview: Boolean(productNeedsReview[key])
      }
    ])
  );
}

function getPromoFieldsFromForm() {
  const promo = store.getState().promo;

  return Object.fromEntries(
    PROMO_KEYS.map((key) => [key, typeof promo[key] === 'string' ? promo[key] : ''])
  );
}

function hasAnyProductValue(fields = getProductFieldsFromForm()) {
  return PRODUCT_KEYS.some((key) => fields[key].value.trim() !== '');
}

function hasAnyPromoValue(fields = getPromoFieldsFromForm()) {
  return PROMO_KEYS.some((key) => fields[key].trim() !== '');
}

function getProductIssues(fields = getProductFieldsFromForm()) {
  const issues = [];

  for (const key of PRODUCT_KEYS) {
    const item = fields[key];

    if (!item.value.trim()) {
      issues.push({ key, label: PRODUCT_LABELS[key], type: 'empty' });
    } else if (item.needsReview) {
      issues.push({ key, label: PRODUCT_LABELS[key], type: 'review' });
    }
  }

  return issues;
}

function describeRecognitionModel(meta) {
  const provider = typeof meta?.provider === 'string' && meta.provider
    ? meta.provider
    : recognitionServiceInfo?.provider;
  const model = typeof meta?.model === 'string' && meta.model
    ? meta.model
    : recognitionServiceInfo?.model;

  return provider || model ? [provider, model].filter(Boolean).join(' / ') : 'DSH 当前默认模型';
}

function currentImageSummary() {
  const image = store.getState().image;

  if (image.status !== 'ready') {
    return null;
  }

  return {
    id: image.imageId || null,
    name: image.name,
    mediaType: image.type,
    width: image.width,
    height: image.height,
    bytes: image.size,
    url: image.remoteUrl || null
  };
}

/* --------------------------------------------------------------------------
   通用界面反馈
   -------------------------------------------------------------------------- */

function setPill(element, text, variant) {
  const variantClass = `pill--${variant}`;

  if (element.textContent === text && element.classList.contains(variantClass)) {
    return;
  }

  element.textContent = text;
  element.classList.remove('pill--neutral', 'pill--ready', 'pill--pending', 'pill--error');
  element.classList.add(variantClass);
}

function setModelStatus(text, variant) {
  ui.modelStatusText.textContent = text;
  ui.modelStatusPill.classList.remove('status-pill--pending', 'status-pill--ready', 'status-pill--error');
  ui.modelStatusPill.classList.add(`status-pill--${variant}`);
}

function setRecognitionBadge(text, variant) {
  ui.recognitionBadge.className = 'action-badge';

  if (variant) {
    ui.recognitionBadge.classList.add(`action-badge--${variant}`);
  }

  ui.recognitionBadge.textContent = text;
}

function setPosterActionBadge(text, variant) {
  ui.posterActionBadge.className = 'action-badge';

  if (variant) {
    ui.posterActionBadge.classList.add(`action-badge--${variant}`);
  }

  ui.posterActionBadge.textContent = text;
}

function setVideoActionBadge(text, variant) {
  ui.videoActionBadge.className = 'action-badge';

  if (variant) {
    ui.videoActionBadge.classList.add(`action-badge--${variant}`);
  }

  ui.videoActionBadge.textContent = text;
}

function showToast(title, message, tone = 'warning') {
  window.clearTimeout(toastTimer);

  const toast = document.createElement('div');
  toast.className = `toast toast--${tone}`;

  const mark = document.createElement('span');
  mark.className = 'toast__mark';
  mark.setAttribute('aria-hidden', 'true');
  mark.textContent = TOAST_MARKS[tone] || TOAST_MARKS.warning;

  const body = document.createElement('div');
  body.className = 'toast__body';

  const titleElement = document.createElement('p');
  titleElement.className = 'toast__title';
  titleElement.textContent = title;

  const messageElement = document.createElement('p');
  messageElement.className = 'toast__message';
  messageElement.textContent = message;

  body.append(titleElement, messageElement);

  const closeButton = document.createElement('button');
  closeButton.type = 'button';
  closeButton.className = 'toast__close';
  closeButton.setAttribute('aria-label', '关闭提示');
  closeButton.textContent = '×';
  closeButton.addEventListener('click', () => dismissToast(toast));

  toast.append(mark, body, closeButton);
  ui.toastRegion.replaceChildren(toast);

  window.requestAnimationFrame(() => {
    toast.classList.add('is-visible');
  });

  toastTimer = window.setTimeout(() => dismissToast(toast), 7000);
}

function dismissToast(toast) {
  window.clearTimeout(toastTimer);
  toast.classList.remove('is-visible');
  window.setTimeout(() => toast.remove(), 220);
}

function showUploadError(message) {
  ui.uploadError.textContent = message;
  ui.uploadError.hidden = false;
}

function clearUploadError() {
  ui.uploadError.textContent = '';
  ui.uploadError.hidden = true;
}

function resetImageInput() {
  ui.imageInput.value = '';
}

function restoreImageStatus() {
  const image = store.getState().image;
  setPill(ui.imageStatus, image.status === 'ready' && image.imageId ? '已上传' : '未上传', image.status === 'ready' && image.imageId ? 'ready' : 'neutral');
}

function openImagePicker() {
  if (isBusy()) {
    return;
  }

  ui.imageInput.click();
}

function showRecognitionNotice(tone, title, message) {
  const toneClass = tone === 'success'
    ? 'inline-notice--success'
    : tone === 'error'
      ? 'inline-notice--error'
      : tone === 'info'
        ? 'inline-notice--info'
        : '';

  ui.recognitionNotice.classList.remove('inline-notice--success', 'inline-notice--error', 'inline-notice--info');

  if (toneClass) {
    ui.recognitionNotice.classList.add(toneClass);
  }

  if (ui.recognitionNoticeTitle.textContent !== title) {
    ui.recognitionNoticeTitle.textContent = title;
  }

  if (ui.recognitionNoticeText.textContent !== message) {
    ui.recognitionNoticeText.textContent = message;
  }

  ui.recognitionNotice.hidden = false;
}

function hideRecognitionNotice() {
  ui.recognitionNotice.hidden = true;
  ui.recognitionNotice.classList.remove('inline-notice--success', 'inline-notice--error', 'inline-notice--info');
}

function showPromoNotice(tone, title, message) {
  const toneClass = tone === 'success'
    ? 'inline-notice--success'
    : tone === 'error'
      ? 'inline-notice--error'
      : tone === 'info'
        ? 'inline-notice--info'
        : '';

  ui.promoNotice.classList.remove('inline-notice--success', 'inline-notice--error', 'inline-notice--info');

  if (toneClass) {
    ui.promoNotice.classList.add(toneClass);
  }

  if (ui.promoNoticeTitle.textContent !== title) {
    ui.promoNoticeTitle.textContent = title;
  }

  if (ui.promoNoticeText.textContent !== message) {
    ui.promoNoticeText.textContent = message;
  }

  ui.promoNotice.hidden = false;
}

function hidePromoNotice() {
  ui.promoNotice.hidden = true;
  ui.promoNotice.classList.remove('inline-notice--success', 'inline-notice--error', 'inline-notice--info');
}

function showPosterNotice(tone, title, message) {
  const toneClass = tone === 'success'
    ? 'inline-notice--success'
    : tone === 'error'
      ? 'inline-notice--error'
      : tone === 'info'
        ? 'inline-notice--info'
        : '';

  ui.posterNotice.classList.remove('inline-notice--success', 'inline-notice--error', 'inline-notice--info');

  if (toneClass) {
    ui.posterNotice.classList.add(toneClass);
  }

  if (ui.posterNoticeTitle.textContent !== title) {
    ui.posterNoticeTitle.textContent = title;
  }

  if (ui.posterNoticeText.textContent !== message) {
    ui.posterNoticeText.textContent = message;
  }

  ui.posterNotice.hidden = false;
}

function hidePosterNotice() {
  ui.posterNotice.hidden = true;
  ui.posterNotice.classList.remove('inline-notice--success', 'inline-notice--error', 'inline-notice--info');
}

function showVideoNotice(tone, title, message) {
  const toneClass = tone === 'success'
    ? 'inline-notice--success'
    : tone === 'error'
      ? 'inline-notice--error'
      : tone === 'info'
        ? 'inline-notice--info'
        : '';

  ui.videoNotice.classList.remove('inline-notice--success', 'inline-notice--error', 'inline-notice--info');

  if (toneClass) {
    ui.videoNotice.classList.add(toneClass);
  }

  if (ui.videoNoticeTitle.textContent !== title) {
    ui.videoNoticeTitle.textContent = title;
  }

  if (ui.videoNoticeText.textContent !== message) {
    ui.videoNoticeText.textContent = message;
  }

  ui.videoNotice.hidden = false;
}

function hideVideoNotice() {
  ui.videoNotice.hidden = true;
  ui.videoNotice.classList.remove('inline-notice--success', 'inline-notice--error', 'inline-notice--info');
}

/* --------------------------------------------------------------------------
   控制状态、标识与操作按钮
   -------------------------------------------------------------------------- */

function updateProductFlagsUi() {
  for (const key of PRODUCT_KEYS) {
    const flagged = Boolean(productNeedsReview[key]);
    productReviewFlags[key].hidden = !flagged;
    productFieldInputs[key].closest('.field')?.classList.toggle('is-needs-review', flagged);
  }
}

function updateControlStates() {
  const busy = isBusy();

  for (const input of allFieldInputs) {
    input.readOnly = busy;
  }

  ui.imageInput.disabled = busy;
  ui.uploadTrigger.disabled = busy;
  ui.reuploadButton.disabled = busy;
  ui.removeImageButton.disabled = busy;
  ui.sampleButton.disabled = busy || sampleLoading;

  recognitionButton.disabled = busy;
  ui.posterActionButton.disabled = busy;
  ui.posterTypesetButton.disabled = busy
    || confirmedProduct === null
    || !areAllPosterBasesReady()
    || !isPosterTypographyAvailable();
  ui.generatePromoButton.disabled = busy || !hasAnyProductValue();
  ui.confirmProductButton.disabled = busy || confirmedProduct !== null;
  ui.confirmProductButton.classList.toggle('is-confirmed', confirmedProduct !== null);
  ui.confirmProductButtonText.textContent = confirming
    ? '正在确认…'
    : confirmedProduct !== null
      ? '产品信息已确认'
      : '确认产品信息';
  ui.retrySaveButton.disabled = busy;

  for (const key of POSTER_STYLE_KEYS) {
    posterCards[key].regenerate.disabled = busy || !isPosterPrerequisitesReady();
    posterCards[key].videoSource.disabled = busy || Boolean(getVideoSourceBlockReason(key));
  }

  ui.videoPrompt.disabled = busy || !videoState.selection.style;
  ui.videoGenerateButton.disabled = busy || Boolean(getVideoGenerateBlockReason());
  ui.videoActionButton.disabled = busy || Boolean(getVideoGenerateBlockReason());
  ui.videoDownload.disabled = busy || !videoState.output;
}

function renderRecognitionAvailability() {
  if (recognitionAvailable === true) {
    setModelStatus('DeepSeek 识别已连接', 'ready');

    if (!recognitionBusy) {
      setRecognitionBadge('已接入', 'ready');
    }

    ui.actionBarTag.textContent = 'DeepSeek 识别已连接 · 海报与视频已接入';
    ui.modelStatusPill.title = `当前识别模型：${describeRecognitionModel(recognitionServiceInfo)}`;
  } else if (recognitionAvailable === false) {
    setModelStatus('识别服务未连接', 'error');

    if (!recognitionBusy) {
      setRecognitionBadge('未连接', 'muted');
    }

    ui.actionBarTag.textContent = '识别服务未连接 · 海报与视频已接入';
    ui.modelStatusPill.title = recognitionAvailabilityMessage
      || '请确认 DSH 与“AI创意坊识别桥接”插件正在运行。';
  } else {
    setModelStatus('正在检查识别服务', 'pending');

    if (!recognitionBusy) {
      setRecognitionBadge('检查中', 'checking');
    }

    ui.actionBarTag.textContent = '识别服务检查中';
    ui.modelStatusPill.title = '正在检查本机 DSH 识别服务。';
  }

  updateControlStates();
}

async function refreshRecognitionAvailability() {
  if (recognitionStatusInFlight || recognitionBusy || promoBusy) {
    return;
  }

  recognitionStatusInFlight = true;

  try {
    const response = await fetch(RECOGNITION.statusEndpoint, {
      headers: { Accept: 'application/json' },
      cache: 'no-store'
    });
    let data = null;

    try {
      data = await response.json();
    } catch {
      data = null;
    }

    if (response.ok && data?.connected === true) {
      recognitionAvailable = true;
      recognitionAvailabilityMessage = '';

      if (data.provider || data.model) {
        recognitionServiceInfo = {
          provider: data.provider || '',
          model: data.model || ''
        };
      }
    } else {
      recognitionAvailable = false;
      recognitionAvailabilityMessage = data?.message
        || '无法连接识别服务，请确认 DSH 与“AI创意坊识别桥接”插件正在运行。';
    }
  } catch {
    recognitionAvailable = false;
    recognitionAvailabilityMessage = '无法连接本地工作台服务，请确认服务正在运行。';
  } finally {
    recognitionStatusInFlight = false;
    renderRecognitionAvailability();
  }
}

function setRecognitionButtonStage(stage) {
  if (stage === 'idle') {
    recognitionButton.classList.remove('is-busy');
    recognitionButton.setAttribute('aria-busy', 'false');
    recognitionSubtitle.textContent = RECOGNITION.idleSubtitle;
    return;
  }

  recognitionButton.classList.add('is-busy');
  recognitionButton.setAttribute('aria-busy', 'true');

  if (stage === 'promo') {
    recognitionSubtitle.textContent = '正在生成宣传初稿…';
    setRecognitionBadge('写初稿', 'checking');
  } else {
    recognitionSubtitle.textContent = '正在理解图片内容…';
    setRecognitionBadge('识别中', 'checking');
  }
}

function markAvailabilityError(code, message) {
  if (!CONNECTION_ERROR_CODES.has(code)) {
    return;
  }

  recognitionAvailable = false;
  recognitionAvailabilityMessage = message;
  recognitionServiceInfo = null;
}

/* --------------------------------------------------------------------------
   数据展示与统一数据
   -------------------------------------------------------------------------- */

function setDataItem(strongElement, smallElement, text, state, detail) {
  strongElement.textContent = text;
  strongElement.dataset.state = state || '';

  if (smallElement) {
    smallElement.textContent = detail;
  }
}

function normalizeProductShape(raw) {
  const source = raw && typeof raw === 'object' ? raw : {};

  return Object.fromEntries(
    PRODUCT_KEYS.map((key) => {
      const item = source[key];

      return [
        key,
        {
          value: item && typeof item.value === 'string' ? item.value : '',
          needsReview: Boolean(item && item.needsReview)
        }
      ];
    })
  );
}

function normalizePromoShape(raw) {
  const source = raw && typeof raw === 'object' ? raw : {};

  return Object.fromEntries(
    PROMO_KEYS.map((key) => [key, typeof source[key] === 'string' ? source[key] : ''])
  );
}

function normalizeOriginalRecognition(raw) {
  if (!raw || typeof raw !== 'object') {
    return null;
  }

  return {
    fields: normalizeProductShape(raw.fields),
    meta: raw.meta && typeof raw.meta === 'object' ? cloneJson(raw.meta) : {},
    recognizedAt: typeof raw.recognizedAt === 'string' ? raw.recognizedAt : utcNowIso(),
    imageId: typeof raw.imageId === 'string' ? raw.imageId : null
  };
}

function normalizePromoDraftRecord(raw) {
  if (!raw || typeof raw !== 'object') {
    return null;
  }

  const fieldsSource = raw.fields && typeof raw.fields === 'object' ? raw.fields : {};
  const fields = Object.fromEntries(
    PROMO_KEYS.map((key) => [
      key,
      typeof fieldsSource[key] === 'string'
        ? fieldsSource[key]
        : typeof fieldsSource[key]?.value === 'string'
          ? fieldsSource[key].value
          : ''
    ])
  );

  return {
    fields,
    meta: raw.meta && typeof raw.meta === 'object' ? cloneJson(raw.meta) : {},
    generatedAt: typeof raw.generatedAt === 'string' ? raw.generatedAt : utcNowIso()
  };
}

function normalizeConfirmedProduct(raw) {
  if (!raw || typeof raw !== 'object') {
    return null;
  }

  const fields = normalizeProductShape(raw.fields);

  for (const key of PRODUCT_KEYS) {
    fields[key].needsReview = false;
  }

  return {
    fields,
    confirmedAt: typeof raw.confirmedAt === 'string' ? raw.confirmedAt : utcNowIso(),
    imageId: typeof raw.imageId === 'string' ? raw.imageId : null
  };
}

function buildLocalUnified() {
  if (!confirmedProduct) {
    return null;
  }

  const promo = getPromoFieldsFromForm();

  return {
    version: 1,
    product: Object.fromEntries(PRODUCT_KEYS.map((key) => [key, confirmedProduct.fields[key].value])),
    promo: Object.fromEntries(PROMO_KEYS.map((key) => [key, promo[key]])),
    image: currentImageSummary(),
    source: {
      recognition: originalRecognition
        ? {
            provider: originalRecognition.meta?.provider ?? null,
            model: originalRecognition.meta?.model ?? null,
            recognizedAt: originalRecognition.recognizedAt
          }
        : null,
      confirmedAt: confirmedProduct.confirmedAt
    },
    generatedAt: utcNowIso()
  };
}

function buildProfilePayload() {
  return {
    originalRecognition: originalRecognition ? cloneJson(originalRecognition) : null,
    currentProduct: getProductFieldsFromForm(),
    currentPromo: getPromoFieldsFromForm(),
    promoDraft: promoDraft ? cloneJson(promoDraft) : null,
    promoOwnership,
    confirmedProduct: confirmedProduct ? cloneJson(confirmedProduct) : null
  };
}

function buildDataPreview() {
  const product = getProductFieldsFromForm();
  const promo = getPromoFieldsFromForm();

  return {
    image: currentImageSummary(),
    originalRecognition: originalRecognition ? cloneJson(originalRecognition) : null,
    currentProduct: product,
    currentPromo: promo,
    promoDraft: promoDraft ? cloneJson(promoDraft) : null,
    promoOwnership,
    confirmedProduct: confirmedProduct ? cloneJson(confirmedProduct) : null,
    unified: buildLocalUnified()
  };
}

function renderDataPreview() {
  const hasAnything = store.getState().image.status === 'ready'
    || hasAnyProductValue()
    || hasAnyPromoValue()
    || Boolean(originalRecognition)
    || Boolean(confirmedProduct);

  ui.productDataPreview.textContent = hasAnything
    ? JSON.stringify(buildDataPreview(), null, 2)
    : '尚无产品数据。';
}

function renderDataPanel() {
  const product = getProductFieldsFromForm();
  const issues = getProductIssues(product);
  const flaggedCount = PRODUCT_KEYS.filter((key) => productNeedsReview[key]).length;
  const emptyCount = PRODUCT_KEYS.filter((key) => !product[key].value.trim()).length;
  const hasAnyProduct = hasAnyProductValue(product);

  let saveLabel = '尚未保存';
  let saveVariant = 'neutral';
  let currentLabel = '尚未保存';
  let currentState = '';
  let saveDetail = '修改会自动保存到本机';

  if (saveStatus === 'pending' || saveStatus === 'saving') {
    saveLabel = '保存中…';
    saveVariant = 'pending';
    currentLabel = '更新中';
    currentState = 'pending';
    saveDetail = profileSavedAt ? `最近保存 ${formatTime(profileSavedAt)}` : '正在同步到本机产品资料';
  } else if (saveStatus === 'saved') {
    saveLabel = '已保存';
    saveVariant = 'ready';
    currentLabel = '已保存';
    currentState = 'ready';
    saveDetail = profileSavedAt ? `最近保存 ${formatTime(profileSavedAt)}` : '已同步到本机产品资料';
  } else if (saveStatus === 'error') {
    saveLabel = '保存失败';
    saveVariant = 'error';
    currentLabel = '保存失败';
    currentState = 'error';
    saveDetail = saveError || '请点击“重试保存”后重试';
  }

  setPill(ui.saveStatePill, saveLabel, saveVariant);
  ui.retrySaveButton.hidden = saveStatus !== 'error';
  ui.retrySaveButton.disabled = isBusy();
  setDataItem(ui.currentDataStatus, ui.saveStateText, currentLabel, currentState, saveDetail);

  if (originalRecognition) {
    const model = typeof originalRecognition.meta?.model === 'string' && originalRecognition.meta.model
      ? ` · ${originalRecognition.meta.model}`
      : '';
    setDataItem(
      ui.originalRecognitionStatus,
      ui.originalRecognitionMeta,
      '已保存',
      'ready',
      `识别于 ${formatTime(originalRecognition.recognizedAt)}${model}，不随编辑改变`
    );
  } else {
    setDataItem(ui.originalRecognitionStatus, ui.originalRecognitionMeta, '尚未生成', '', '识别后会原样保留，不随编辑改变');
  }

  if (confirmedProduct) {
    setDataItem(
      ui.confirmedProductStatus,
      ui.confirmedProductMeta,
      '已确认',
      'ready',
      `确认于 ${formatTime(confirmedProduct.confirmedAt)}`
    );
  } else if (confirmedInvalidated) {
    setDataItem(ui.confirmedProductStatus, ui.confirmedProductMeta, '待重新确认', 'pending', '确认后产品信息被修改，请重新确认');
  } else if (flaggedCount > 0) {
    setDataItem(ui.confirmedProductStatus, ui.confirmedProductMeta, '待确认', 'pending', `${flaggedCount} 个字段需确认`);
  } else if (emptyCount > 0) {
    setDataItem(
      ui.confirmedProductStatus,
      ui.confirmedProductMeta,
      hasAnyProduct ? '待补全' : '未确认',
      hasAnyProduct ? 'pending' : '',
      hasAnyProduct ? `${emptyCount} 个必要字段未填写` : '补全产品信息后可确认'
    );
  } else if (issues.length === 0 && hasAnyProduct) {
    setDataItem(
      ui.confirmedProductStatus,
      ui.confirmedProductMeta,
      '待确认',
      'pending',
      '字段已填写，点击“确认产品信息”完成'
    );
  } else {
    setDataItem(ui.confirmedProductStatus, ui.confirmedProductMeta, '未确认', '', '通过“确认产品信息”生成');
  }

  if (confirmedProduct) {
    setDataItem(
      ui.unifiedDataStatus,
      ui.unifiedDataMeta,
      '已生成',
      'ready',
      '包含已确认产品信息、当前宣传内容与图片摘要，供后续步骤与视频生成使用'
    );
  } else {
    setDataItem(ui.unifiedDataStatus, ui.unifiedDataMeta, '未生成', '', '确认产品信息后生成，供后续步骤与视频生成使用');
  }

  if (ui.dataPreviewDetails.open) {
    renderDataPreview();
  }
}

/* --------------------------------------------------------------------------
   产品信息状态、宣传内容状态
   -------------------------------------------------------------------------- */

function renderProductState() {
  updateProductFlagsUi();

  const product = getProductFieldsFromForm();
  const flaggedKeys = PRODUCT_KEYS.filter((key) => productNeedsReview[key]);
  const emptyKeys = PRODUCT_KEYS.filter((key) => !product[key].value.trim());
  const filledCount = PRODUCT_KEYS.filter((key) => product[key].value.trim()).length;
  const flaggedEmptyCount = flaggedKeys.filter((key) => !product[key].value.trim()).length;
  const unflaggedEmptyCount = emptyKeys.filter((key) => !productNeedsReview[key]).length;
  const emptyLabelList = emptyKeys.map((key) => PRODUCT_LABELS[key]).join('、');

  if (confirmedProduct) {
    setPill(ui.recognitionStatus, '已确认', 'ready');
    showRecognitionNotice(
      'success',
      '产品信息已确认',
      `产品信息已确认并保存（${formatTime(confirmedProduct.confirmedAt)}），统一产品数据已形成，可供后续步骤与视频生成使用。`
    );
  } else if (confirmedInvalidated) {
    setPill(ui.recognitionStatus, '待重新确认', 'pending');

    const parts = [];

    if (flaggedKeys.length > 0) {
      parts.push(`仍有 ${flaggedKeys.length} 个“需确认”字段`);
    }

    if (emptyKeys.length > 0) {
      parts.push(`还有 ${emptyKeys.length} 个必要字段未填写`);
    }

    showRecognitionNotice(
      'warning',
      '确认已失效',
      `产品信息在确认后发生了修改，之前的确认已失效${parts.length ? `；${parts.join('，')}` : ''}。请重新核对并点击“确认产品信息”。`
    );
  } else if (flaggedKeys.length > 0) {
    setPill(ui.recognitionStatus, '待人工确认', 'pending');

    const title = originalRecognition ? '识别完成，部分字段需确认' : '当前有字段需确认';
    const parts = [];

    if (originalRecognition) {
      parts.push(`已回填 ${filledCount} 个字段`);
    }

    parts.push(
      `${flaggedKeys.length} 个字段标记为“需确认”${flaggedEmptyCount > 0 ? `（其中 ${flaggedEmptyCount} 个为空）` : ''}`
    );

    if (unflaggedEmptyCount > 0) {
      parts.push(`另有 ${unflaggedEmptyCount} 个必要字段未填写`);
    }

    const prefix = originalRecognition ? `${parts[0]}，其中 ${parts.slice(1).join('；')}` : parts.join('；');
    const modelSuffix = originalRecognition ? ` 模型：${describeRecognitionModel(originalRecognition.meta)}。` : '';

    showRecognitionNotice(
      'warning',
      title,
      `${prefix}。点击字段旁的“需确认”可确认当前值，或直接修改字段；全部处理后再点击“确认产品信息”。${modelSuffix}`
    );
  } else if (emptyKeys.length > 0) {
    if (filledCount > 0 || originalRecognition) {
      setPill(ui.recognitionStatus, '待补全', 'pending');
      showRecognitionNotice(
        'warning',
        '产品信息待补全',
        `还有 ${emptyKeys.length} 个必要字段未填写：${emptyLabelList}。请补全后再点击“确认产品信息”。`
      );
    } else {
      setPill(ui.recognitionStatus, '未识别', 'neutral');
      hideRecognitionNotice();
    }
  } else if (originalRecognition) {
    setPill(ui.recognitionStatus, '待确认', 'pending');
    showRecognitionNotice(
      'info',
      '识别完成，待确认',
      `六个字段已回填，当前没有“需确认”标记。请核对后点击“确认产品信息”，确认后才会形成统一产品数据。模型：${describeRecognitionModel(originalRecognition.meta)}。`
    );
  } else if (filledCount > 0) {
    setPill(ui.recognitionStatus, '待确认', 'pending');
    showRecognitionNotice(
      'info',
      '产品信息待确认',
      '请核对全部字段后点击“确认产品信息”，确认后才会形成统一产品数据。'
    );
  } else {
    setPill(ui.recognitionStatus, '未识别', 'neutral');
    hideRecognitionNotice();
  }

  updateControlStates();
  renderDataPanel();
  renderPosterState();
}

function renderPromoState() {
  const promo = getPromoFieldsFromForm();
  const hasPromo = PROMO_KEYS.some((key) => promo[key].trim() !== '');
  const hasProduct = hasAnyProductValue();
  let text = '未生成';
  let variant = 'neutral';

  if (promoBusy) {
    text = '生成中…';
    variant = 'pending';
  } else if (!hasPromo) {
    text = '未生成';
    variant = 'neutral';
  } else if (promoOwnership === 'auto' && promoDraft) {
    text = 'AI 初稿';
    variant = 'ready';
  } else if (promoOwnership === 'auto') {
    text = '待更新';
    variant = 'pending';
  } else if (promoOwnership === 'user') {
    text = '已手动修改';
    variant = 'neutral';
  } else {
    text = '已填写';
    variant = 'neutral';
  }

  setPill(ui.promoStatus, text, variant);

  if (promoBusy) {
    ui.generatePromoButtonText.textContent = '正在生成…';
    ui.generatePromoButton.title = '正在生成宣传初稿…';
  } else {
    ui.generatePromoButtonText.textContent = hasPromo ? '重新生成宣传初稿' : '生成宣传初稿';
    ui.generatePromoButton.title = hasProduct
      ? '根据当前产品信息生成四个宣传字段（会覆盖现有宣传文案）'
      : '请先上传图片并识别产品信息，或先填写产品信息';
  }

  updateControlStates();
}

function getPosterStyleError(styleKey) {
  return normalizePosterErrorRecord(posterTransientErrors[styleKey])
    || normalizePosterErrorRecord(posterState?.styles?.[styleKey]?.error);
}

function collectPosterErrors() {
  const errors = [];

  for (const key of POSTER_STYLE_KEYS) {
    const error = getPosterStyleError(key);

    if (error) {
      errors.push({
        key,
        name: posterStyleName(key),
        error,
        hasBase: Boolean(posterState?.styles?.[key]?.base_image)
      });
    }
  }

  return errors;
}

function getPosterStyleTypesetError(styleKey) {
  return normalizePosterErrorRecord(posterTypesetTransientErrors[styleKey])
    || normalizePosterErrorRecord(posterState?.styles?.[styleKey]?.typeset?.error);
}

function collectPosterTypesetErrors() {
  const errors = [];

  for (const key of POSTER_STYLE_KEYS) {
    const error = getPosterStyleTypesetError(key);

    if (error) {
      errors.push({
        key,
        name: posterStyleName(key),
        error,
        hasPoster: Boolean(posterState?.styles?.[key]?.poster_image)
      });
    }
  }

  return errors;
}

function renderPosterTypographySettings() {
  const typography = posterGeneration?.typography;
  const signature = typography && typeof typography === 'object'
    ? JSON.stringify(typography)
    : '';

  if (signature === posterTypographySettingsSignature) {
    return;
  }

  posterTypographySettingsSignature = signature;
  ui.posterTypesetSettingsBody.replaceChildren();

  if (!typography || typography.available !== true) {
    ui.posterTypesetSettings.hidden = true;
    return;
  }

  const fonts = Array.isArray(typography.fonts) ? typography.fonts : [];
  const fontParagraph = document.createElement('p');

  fontParagraph.className = 'poster-typeset-settings__fonts';
  fontParagraph.textContent = `字体许可：${fonts.map((font) => `${font.family_zh || font.family}（${font.family}，${font.license || 'SIL OFL 1.1'}）`).join('；')}。以下为默认字号与位置，文案较长时会在顶部安全区内自动缩小。`;
  ui.posterTypesetSettingsBody.append(fontParagraph);

  const styles = typography.styles && typeof typography.styles === 'object' ? typography.styles : {};
  let hasAnyStyle = false;

  for (const key of POSTER_STYLE_KEYS) {
    const style = styles[key];

    if (!style || typeof style !== 'object') {
      continue;
    }

    hasAnyStyle = true;
    const section = document.createElement('section');
    section.className = 'poster-typeset-settings__style';
    const heading = document.createElement('h4');
    heading.textContent = `${style.label || posterStyleName(key)} · ${style.position || ''}`;
    section.append(heading);
    const list = document.createElement('ul');
    list.className = 'poster-typeset-settings__rows';
    const layers = Array.isArray(style.layers) ? style.layers : [];

    for (const layer of layers) {
      const item = document.createElement('li');
      item.className = 'poster-typeset-settings__row';
      const role = document.createElement('span');
      role.className = 'poster-typeset-settings__role';
      role.textContent = layer.role_label || layer.role || '';
      const detail = document.createElement('span');
      const weight = layer.font_weight !== null && layer.font_weight !== undefined
        ? ` · 字重 ${layer.font_weight}`
        : '';
      detail.textContent = `${layer.font_family_zh || layer.font_family}（${layer.font_family}${weight}） · ${layer.font_size_px}px · ${layer.color} · 行高 ${layer.line_height_ratio}`;
      item.append(role, detail);
      list.append(item);
    }

    section.append(list);
    ui.posterTypesetSettingsBody.append(section);
  }

  ui.posterTypesetSettings.hidden = !hasAnyStyle;
}

function renderPosterState() {
  const prerequisitesReady = isPosterPrerequisitesReady();
  const baseErrors = posterBusy ? [] : collectPosterErrors();
  const typesetErrors = posterBusy ? [] : collectPosterTypesetErrors();
  let baseCount = 0;
  let posterCount = 0;

  for (const key of POSTER_STYLE_KEYS) {
    const elements = posterCards[key];
    const styleState = posterState?.styles?.[key] || createEmptyPosterStyle(key);
    const base = normalizePosterImageRecord(styleState.base_image);
    const poster = normalizePosterImageRecord(styleState.poster_image);
    const preview = poster || base;
    const isBaseGenerating = posterBusy && posterBusyKind === 'base' && posterActiveStyle === key;
    const isTypesetGenerating = posterBusy && posterBusyKind === 'typeset' && posterActiveStyle === key;
    const isGenerating = isBaseGenerating || isTypesetGenerating;
    const baseError = posterBusy ? null : getPosterStyleError(key);
    const typesetError = posterBusy ? null : getPosterStyleTypesetError(key);

    if (base) {
      baseCount += 1;
    }

    if (poster) {
      posterCount += 1;
    }

    if (preview) {
      if (elements.image.getAttribute('src') !== preview.url) {
        elements.image.src = preview.url;
      }

      elements.image.alt = `${elements.meta.name}${poster ? '文字海报' : '海报底图'}${preview.width && preview.height ? `，${preview.width} × ${preview.height}` : ''}`;
      elements.image.hidden = false;
      elements.placeholder.hidden = true;
      elements.stage.classList.add('has-image');
    } else {
      elements.image.hidden = true;
      elements.image.removeAttribute('src');
      elements.placeholder.hidden = false;
      elements.stage.classList.remove('has-image');
    }

    elements.loading.hidden = !isGenerating;
    elements.loadingText.textContent = isTypesetGenerating ? '添加文字中…' : '生成底图中…';
    elements.card.classList.toggle('is-generating', isGenerating);
    elements.card.classList.toggle('is-ready', Boolean(preview));
    elements.card.classList.toggle('is-error', Boolean(baseError || typesetError));
    elements.stage.setAttribute(
      'aria-label',
      preview
        ? `${elements.meta.name}风格${poster ? '文字海报' : '海报底图'}预览`
        : `${elements.meta.name}风格海报底图${isGenerating ? '生成中' : '尚未生成'}`
    );

    let badgeText = '等待确认';

    if (isGenerating) {
      badgeText = isBaseGenerating ? '生成中…' : '排版中…';
    } else if (!prerequisitesReady) {
      badgeText = '等待确认';
    } else if (baseError && !base) {
      badgeText = '生成失败';
    } else if (base) {
      badgeText = '底图已生成';
    } else {
      badgeText = '等待生成';
    }

    elements.badge.textContent = badgeText;

    const errorParts = [];

    if (baseError) {
      errorParts.push(base
        ? `上次重新生成底图失败，已保留旧底图：${baseError.message}`
        : baseError.message);
    }

    if (typesetError) {
      errorParts.push(poster
        ? `文字排版失败，已保留旧版成品：${typesetError.message}`
        : `文字排版失败：${typesetError.message}`);
    }

    if (errorParts.length > 0) {
      elements.error.textContent = errorParts.join(' ');
      elements.error.hidden = false;
    } else {
      elements.error.textContent = '';
      elements.error.hidden = true;
    }

    elements.regenerate.textContent = isBaseGenerating ? '生成中…' : '重新生成';
    elements.regenerate.title = posterBusy
      ? '正在处理海报，请稍候'
      : !prerequisitesReady
        ? '请先确认产品信息并保留产品图片'
        : `重新生成「${elements.meta.name}」底图（会覆盖该风格旧的 base_image，并清除对应文字成品）`;
    elements.download.disabled = !poster || posterBusy;
    elements.download.title = poster
      ? `下载「${elements.meta.name}」文字海报（PNG）`
      : base
        ? '请先生成文字海报，当前仅保存底图'
        : '尚无海报可下载';
  }

  let statusText = '尚未生成';
  let statusVariant = 'neutral';

  if (posterBusy) {
    statusText = posterBusyKind === 'typeset' ? '文字排版中…' : '底图生成中…';
    statusVariant = 'pending';
  } else if (posterLoadError && !posterStateLoaded) {
    statusText = '读取失败';
    statusVariant = 'error';
  } else if (baseErrors.length > 0) {
    statusText = baseCount === 0 ? '生成失败' : baseCount === POSTER_STYLE_KEYS.length ? '有失败记录' : '部分失败';
    statusVariant = 'error';
  } else if (typesetErrors.length > 0) {
    statusText = '排版失败';
    statusVariant = 'error';
  } else if (posterCount === POSTER_STYLE_KEYS.length) {
    statusText = '三款已生成';
    statusVariant = 'ready';
  } else if (posterCount > 0) {
    statusText = '部分成品';
    statusVariant = 'pending';
  } else if (baseCount === POSTER_STYLE_KEYS.length) {
    statusText = '底图已生成';
    statusVariant = 'pending';
  } else if (baseCount > 0) {
    statusText = '部分底图';
    statusVariant = 'pending';
  }

  setPill(ui.posterStatus, statusText, statusVariant);

  if (posterBusy) {
    setPosterActionBadge(posterBusyKind === 'typeset' ? '排版中…' : '生成中…', 'checking');
  } else if (posterLoadError && !posterStateLoaded) {
    setPosterActionBadge('状态异常', 'muted');
  } else if (!prerequisitesReady) {
    setPosterActionBadge('待确认', 'muted');
  } else if (posterGeneration && posterGeneration.api_key_configured === false) {
    setPosterActionBadge('未配置 Key', 'muted');
  } else if (baseErrors.length > 0) {
    setPosterActionBadge('可重试', 'primary');
  } else if (baseCount === POSTER_STYLE_KEYS.length) {
    setPosterActionBadge('底图已生成', 'ready');
  } else {
    setPosterActionBadge('可生成', 'ready');
  }

  ui.posterActionButton.title = posterBusy
    ? posterBusyKind === 'typeset'
      ? '正在为海报添加中文文字…'
      : '正在生成海报底图…'
    : !prerequisitesReady
      ? '请先确认产品信息并保留产品图片，再生成三款海报底图'
      : posterGeneration && posterGeneration.api_key_configured === false
        ? '尚未配置 SILICONFLOW_API_KEY，请在项目根目录 .env 中配置后刷新页面'
        : '由后端调用硅基流动 Kwai-Kolors/Kolors，依次生成三款海报底图；重新生成底图会清除对应文字成品';
  ui.posterActionButton.classList.toggle('is-busy', posterBusyKind === 'base');
  ui.posterActionButton.setAttribute('aria-busy', posterBusy ? 'true' : 'false');
  posterActionSubtitle.textContent = posterBusyKind === 'base'
    ? posterActiveStyle
      ? `正在生成「${posterStyleName(posterActiveStyle)}」…`
      : '正在准备生成…'
    : 'Kolors · 依次生成三款底图';

  let typesetStatusText = '待排版';
  let typesetStatusVariant = 'pending';

  if (posterBusyKind === 'typeset') {
    typesetStatusText = '排版中…';
  } else if (!areAllPosterBasesReady()) {
    typesetStatusText = '等待底图';
    typesetStatusVariant = 'neutral';
  } else if (confirmedProduct === null) {
    typesetStatusText = '待确认';
    typesetStatusVariant = 'neutral';
  } else if (!isPosterTypographyAvailable()) {
    typesetStatusText = '依赖缺失';
    typesetStatusVariant = 'error';
  } else if (typesetErrors.length > 0) {
    typesetStatusText = '排版失败';
    typesetStatusVariant = 'error';
  } else if (posterCount === POSTER_STYLE_KEYS.length) {
    typesetStatusText = '文字已生成';
    typesetStatusVariant = 'ready';
  } else if (posterCount > 0) {
    typesetStatusText = '部分生成';
    typesetStatusVariant = 'pending';
  }

  setPill(ui.posterTypesetStatus, typesetStatusText, typesetStatusVariant);

  if (posterBusyKind === 'typeset') {
    ui.posterTypesetButtonText.textContent = '排版中…';
  } else if (!isPosterTypographyAvailable()) {
    ui.posterTypesetButtonText.textContent = '排版不可用';
  } else if (typesetErrors.length > 0) {
    ui.posterTypesetButtonText.textContent = '重试文字排版';
  } else if (posterCount > 0) {
    ui.posterTypesetButtonText.textContent = posterCount === POSTER_STYLE_KEYS.length
      ? '重新排版文字'
      : '继续文字排版';
  } else {
    ui.posterTypesetButtonText.textContent = '生成文字海报';
  }

  ui.posterTypesetButton.title = !isPosterTypographyAvailable()
    ? getPosterTypographyUnavailableMessage()
    : posterBusyKind === 'typeset'
      ? '正在为三款海报添加中文文字…'
      : posterBusy
        ? '正在处理海报，请稍候'
        : !areAllPosterBasesReady()
          ? '请先生成三款海报底图'
          : confirmedProduct === null
            ? '请先确认产品信息'
            : '使用已确认的宣传标题、宣传语和产品信息，生成三款文字海报';
  ui.posterTypesetButton.setAttribute('aria-busy', posterBusyKind === 'typeset' ? 'true' : 'false');

  if (posterBusy) {
    if (posterBusyKind === 'typeset') {
      if (posterActiveStyle) {
        const activeIndex = POSTER_STYLE_KEYS.indexOf(posterActiveStyle) + 1;
        showPosterNotice(
          'info',
          '正在为海报添加中文文字',
          `当前排版「${posterStyleName(posterActiveStyle)}」（${activeIndex}/3）。使用已保存的宣传标题、宣传语与产品信息；base_image 保持不变，完成后写入 poster_image。`
        );
      } else {
        showPosterNotice('info', '正在准备文字排版', '正在读取产品信息与宣传文案，请稍候。');
      }
    } else if (posterMode === 'single' && posterActiveStyle) {
      showPosterNotice(
        'info',
        `正在重新生成「${posterStyleName(posterActiveStyle)}」`,
        '后端正在调用硅基流动 Kolors；新图保存前会保留上一次成功结果。受每分钟 2 张限流影响，可能需要等待。'
      );
    } else if (posterActiveStyle) {
      const activeIndex = POSTER_STYLE_KEYS.indexOf(posterActiveStyle) + 1;
      showPosterNotice(
        'info',
        '正在依次生成三款海报底图',
        `当前生成「${posterStyleName(posterActiveStyle)}」（${activeIndex}/3）。每完成一款会先保存 base_image，再生成下一款；受每分钟最多 2 张限制，后续款式可能需要等待约 1 分钟，请保持页面打开。`
      );
    } else {
      showPosterNotice('info', '正在准备生成海报底图', '正在调用后端 Kolors 服务，请稍候。');
    }
  } else if (posterLoadError && !posterStateLoaded) {
    showPosterNotice('error', '读取海报状态失败', posterLoadError);
  } else if (baseErrors.length > 0) {
    const title = baseCount === 0
      ? '海报生成失败'
      : baseCount === POSTER_STYLE_KEYS.length
        ? '海报重新生成失败'
        : '部分海报生成失败';
    const detail = baseErrors.map((entry) => `${entry.name}：${entry.error.message}`).join('；');
    const parts = [`${detail}。`];

    if (baseCount > 0) {
      parts.push('已成功的海报底图已保留。');
    }

    parts.push('可在对应卡片上点击“重新生成”重试。');

    showPosterNotice(
      'error',
      title,
      parts.join(' ')
    );
  } else if (typesetErrors.length > 0) {
    const title = posterCount === 0
      ? '文字海报生成失败'
      : posterCount === POSTER_STYLE_KEYS.length
        ? '文字海报重新排版失败'
        : '部分文字海报生成失败';
    const detail = typesetErrors.map((entry) => `${entry.name}：${entry.error.message}`).join('；');
    const parts = [`${detail}。`];

    if (posterCount > 0) {
      parts.push('已成功的文字海报已保留。');
    } else if (baseCount > 0) {
      parts.push('base_image 已保留。');
    }

    parts.push('可修正文案或依赖后点击“重新排版文字”重试。');
    showPosterNotice('error', title, parts.join(' '));
  } else if (posterCount === POSTER_STYLE_KEYS.length) {
    showPosterNotice(
      'success',
      '三款文字海报已生成',
      '已保留 base_image，poster_image 可直接预览和下载；字体、字号、颜色与位置按当前风格预设。'
    );
  } else if (posterCount > 0) {
    showPosterNotice(
      'success',
      `已生成 ${posterCount}/3 款文字海报`,
      '可继续为其余底图添加文字；base_image 已保留。'
    );
  } else if (baseCount > 0) {
    if (baseCount < POSTER_STYLE_KEYS.length) {
      showPosterNotice(
        'success',
        `已生成 ${baseCount}/3 款海报底图`,
        '请先生成全部三款底图，再统一添加中文文字。'
      );
    } else if (!isPosterTypographyAvailable()) {
      showPosterNotice(
        'warning',
        '三款海报底图已生成',
        `底图已保存；文字排版依赖不可用：${getPosterTypographyUnavailableMessage()}`
      );
    } else {
      showPosterNotice(
        'success',
        '三款海报底图已生成',
        '已保存 base_image；点击“生成文字海报”添加标题、宣传语和产品信息，生成可预览、可下载的 poster_image。'
      );
    }
  } else if (posterStateLoaded && prerequisitesReady) {
    hidePosterNotice();
  } else {
    hidePosterNotice();
  }

  renderPosterTypographySettings();
  updateControlStates();
  renderVideoState();
}

function syncVideoPromptField({ force = false } = {}) {
  const prompt = typeof videoState.selection.prompt === 'string'
    ? videoState.selection.prompt
    : '';

  if (!force && (videoPromptDirty || document.activeElement === ui.videoPrompt)) {
    return;
  }

  if (ui.videoPrompt.value !== prompt) {
    ui.videoPrompt.value = prompt;
  }
}

function getVideoSpecLabel() {
  const model = typeof videoGeneration?.model === 'string' && videoGeneration.model
    ? videoGeneration.model.split('/').pop()
    : 'MiniMax-H3';
  const duration = videoGeneration?.duration ?? 5;
  const resolution = videoGeneration?.resolution || '480p';
  const ratio = videoGeneration?.ratio || '9:16';

  return `${model} · ${duration} 秒 · ${resolution} · ${ratio}`;
}

function shortenRequestId(value) {
  if (typeof value !== 'string' || !value) {
    return '';
  }

  return value.length > 12 ? `${value.slice(0, 8)}…` : value;
}

function renderVideoState() {
  const busy = isBusy();
  const selection = videoState.selection;
  const job = videoState.job;
  const output = videoState.output;
  const selectedStyle = selection.style;
  const selectedMeta = selectedStyle ? POSTER_STYLE_META[selectedStyle] : null;
  const activeJob = isVideoJobActive();
  const hasReference = Boolean(selection.reference_image?.url);
  const hasOutput = Boolean(output?.url);
  const stageHasVideo = hasOutput;
  const stageHasReference = hasReference && !hasOutput;
  const placeholderVisible = !stageHasVideo && !stageHasReference;
  const staleReasons = getVideoStaleReasons();

  syncVideoPromptField();

  for (const key of POSTER_STYLE_KEYS) {
    const elements = posterCards[key];
    const available = isVideoSourceAvailable(key);
    const selected = selectedStyle === key;
    const disabled = busy || !available;

    elements.card.classList.toggle('is-video-source', selected);
    elements.videoSource.classList.toggle('is-selected', selected);
    elements.videoSource.disabled = disabled;
    elements.videoSource.setAttribute('aria-pressed', selected ? 'true' : 'false');
    elements.videoSourceLabel.textContent = selected ? '重新选择素材' : '选作视频素材';

    if (disabled) {
      elements.videoSource.title = busy
        ? '正在处理当前操作，请稍候。'
        : getVideoSourceBlockReason(key) || '暂不可用。';
    } else if (selected) {
      elements.videoSource.title = `当前视频素材：「${posterStyleName(key)}」。点击可重新准备首帧与提示词。`;
    } else {
      elements.videoSource.title = `使用「${posterStyleName(key)}」的原始底图作为视频首帧。`;
    }
  }

  ui.videoPlaceholder.hidden = !placeholderVisible;
  ui.videoReferenceImage.hidden = !stageHasReference;
  ui.videoReferenceCaption.hidden = !stageHasReference;
  ui.resultVideo.hidden = !stageHasVideo;

  if (stageHasReference) {
    const referenceUrl = selection.reference_image.url;

    if (ui.videoReferenceImage.getAttribute('src') !== referenceUrl) {
      ui.videoReferenceImage.src = referenceUrl;
    }

    ui.videoReferenceImage.alt = `${selectedMeta?.name || '海报'}视频首帧参考图`;
    ui.videoReferenceName.textContent = selectedMeta?.name || selection.style_name || '视频素材';
  } else if (ui.videoReferenceImage.getAttribute('src')) {
    ui.videoReferenceImage.removeAttribute('src');
  }

  if (stageHasVideo) {
    if (ui.resultVideo.getAttribute('src') !== output.url) {
      ui.resultVideo.src = output.url;
      ui.resultVideo.load();
    }

    ui.resultVideo.setAttribute('aria-label', `${output.style_name || selectedMeta?.name || '产品'}宣传视频`);
  } else {
    if (!ui.resultVideo.hidden) {
      ui.resultVideo.pause();
    }

    if (ui.resultVideo.getAttribute('src')) {
      ui.resultVideo.pause();
      ui.resultVideo.removeAttribute('src');
      ui.resultVideo.load();
    }
  }

  if (placeholderVisible) {
    if (selectedStyle) {
      ui.videoPlaceholderTitle.textContent = '参考首帧缺失';
      ui.videoPlaceholderCopy.textContent = '请重新选择视频素材，重新生成 9:16 首帧';
      ui.videoPlaceholderBadge.textContent = '需重新选择';
      ui.videoPlaceholder.setAttribute('aria-label', '视频首帧参考图缺失');
    } else if (videoLoadError && !videoStateLoaded) {
      ui.videoPlaceholderTitle.textContent = '视频状态读取失败';
      ui.videoPlaceholderCopy.textContent = '请刷新页面后重试';
      ui.videoPlaceholderBadge.textContent = '读取失败';
      ui.videoPlaceholder.setAttribute('aria-label', '视频状态读取失败');
    } else if (!videoStateLoaded) {
      ui.videoPlaceholderTitle.textContent = '正在读取视频状态';
      ui.videoPlaceholderCopy.textContent = '正在恢复已有素材与视频任务';
      ui.videoPlaceholderBadge.textContent = '读取中';
      ui.videoPlaceholder.setAttribute('aria-label', '正在读取视频状态');
    } else {
      ui.videoPlaceholderTitle.textContent = '等待选择素材';
      ui.videoPlaceholderCopy.textContent = '点击海报上的“选作视频素材”，使用原始底图作为视频首帧';
      ui.videoPlaceholderBadge.textContent = '等待选择';
      ui.videoPlaceholder.setAttribute('aria-label', '宣传视频播放位，尚未选择素材');
    }
  }

  let loadingText = '';

  if (videoOperation === 'select') {
    loadingText = '正在准备首帧…';
  } else if (videoOperation === 'generate') {
    loadingText = '正在提交任务…';
  } else if (activeJob) {
    loadingText = job.status === 'queued' ? '排队中…' : '生成中…';
  }

  const loadingVisible = Boolean(loadingText);
  ui.videoLoading.hidden = !loadingVisible;

  if (loadingVisible) {
    ui.videoLoadingText.textContent = loadingText;
  }

  ui.videoStage.setAttribute('aria-busy', loadingVisible ? 'true' : 'false');
  ui.videoStage.setAttribute(
    'aria-label',
    stageHasVideo
      ? '宣传视频播放器'
      : stageHasReference
        ? '视频首帧参考图'
        : '宣传视频区域'
  );

  ui.videoFormatSummary.textContent = getVideoSpecLabel();
  ui.videoSourceSummary.textContent = selectedStyle
    ? `${selectedMeta?.name || selection.style_name || selectedStyle} · 原始底图${staleReasons.length > 0 ? '（需更新）' : ''}`
    : '尚未选择素材';

  ui.videoPromptMeta.textContent = !selectedStyle
    ? '选择素材后自动生成，可修改'
    : videoPromptDirty
      ? '正在编辑，将自动保存'
      : busy
        ? '当前操作进行中，暂时只读'
        : selection.prompt_source === 'user'
          ? '已手动修改，可继续编辑'
          : '自动生成，可修改';

  let statusText = '待选素材';
  let statusVariant = 'neutral';

  if (!videoStateLoaded && !videoLoadError) {
    statusText = '读取中…';
    statusVariant = 'pending';
  } else if (!videoStateLoaded && videoLoadError) {
    statusText = '读取失败';
    statusVariant = 'error';
  } else if (videoOperation === 'select') {
    statusText = '准备素材中…';
    statusVariant = 'pending';
  } else if (videoOperation === 'generate') {
    statusText = '提交中…';
    statusVariant = 'pending';
  } else if (activeJob) {
    statusText = job.status === 'queued' ? '排队中' : '生成中';
    statusVariant = 'pending';
  } else if (job.status === 'failed') {
    statusText = '生成失败';
    statusVariant = 'error';
  } else if (job.status === 'succeeded' && hasOutput) {
    statusText = '生成成功';
    statusVariant = 'ready';
  } else if (hasOutput) {
    statusText = '生成成功';
    statusVariant = 'ready';
  } else if (selectedStyle) {
    if (!isVideoModuleAvailable()) {
      statusText = '适配不可用';
      statusVariant = 'error';
    } else if (!isVideoKeyConfigured()) {
      statusText = '未配置 Key';
      statusVariant = 'error';
    } else if (staleReasons.length > 0) {
      statusText = '需重新选择';
      statusVariant = 'error';
    } else {
      statusText = '待生成';
      statusVariant = 'neutral';
    }
  }

  setPill(ui.videoStatus, statusText, statusVariant);

  if (!videoStateLoaded && videoLoadError) {
    showVideoNotice('error', '读取视频状态失败', videoLoadError);
  } else if (videoOperation === 'select') {
    showVideoNotice(
      'info',
      '正在准备视频素材',
      '正在读取所选海报的原始底图，适配 9:16 首帧并生成提示词。'
    );
  } else if (videoOperation === 'generate') {
    showVideoNotice(
      'info',
      '正在提交视频任务',
      '正在调用 SiliconFlow MiniMax-H3，请稍候。'
    );
  } else if (activeJob) {
    const requestId = job.request_id ? `任务编号：${job.request_id}。` : '';
    showVideoNotice(
      'info',
      job.status === 'queued' ? '视频任务排队中' : '视频正在生成中',
      `${requestId}任务完成后自动下载并保存到 outputs/videos。`
    );
  } else if (videoTransientError) {
    showVideoNotice('error', videoTransientError.title, videoTransientError.message);
  } else if (job.status === 'failed') {
    const reason = job.error?.message || job.provider_reason || '请稍后重新生成。';
    const previous = hasOutput ? ' 旧视频已保留，可继续播放。' : '';
    showVideoNotice('error', '视频生成失败', `${reason}${previous}`);
  } else if (staleReasons.length > 0) {
    const previous = hasOutput ? ' 当前旧视频仍可播放；重新生成前请更新素材。' : '';
    showVideoNotice(
      'error',
      '视频素材需要更新',
      `${staleReasons.map((reason) => reason.message).join(' ')}${previous}`
    );
  } else if (hasOutput) {
    showVideoNotice(
      'success',
      '视频生成成功',
      `已保存到 ${output.relative_path || `outputs/videos/${output.file || ''}`}；可播放、下载或重新生成。`
    );
  } else if (videoGeneration && videoGeneration.available === false) {
    showVideoNotice('error', '视频首帧适配不可用', getVideoModuleUnavailableMessage());
  } else if (videoStateLoaded && selectedStyle && !isVideoKeyConfigured()) {
    showVideoNotice(
      'error',
      '未配置 SILICONFLOW_API_KEY',
      '请在项目根目录 .env 中配置后刷新页面；选择素材不受影响。'
    );
  } else {
    hideVideoNotice();
  }

  let outputMeta = '生成后自动保存到 outputs/videos';

  if (hasOutput) {
    const size = output.bytes > 0 ? ` · ${formatFileSize(output.bytes)}` : '';
    outputMeta = `${output.relative_path || `outputs/videos/${output.file || ''}`}${size}`;
  } else if (activeJob) {
    outputMeta = `任务 ${shortenRequestId(job.request_id) || '创建中'} · ${job.status === 'queued' ? '排队中' : '生成中'}`;
  } else if (videoOperation === 'generate') {
    outputMeta = '正在提交视频任务';
  } else if (selectedStyle && staleReasons.length > 0) {
    outputMeta = '素材已更新，请重新选择';
  }

  ui.videoOutputMeta.textContent = outputMeta;
  ui.videoDownload.title = hasOutput
    ? busy
      ? '视频任务进行中，完成后可下载'
      : `下载 ${output.file || '宣传视频'}`
    : '生成视频后可下载';

  let generateText = '生成宣传视频';

  if (videoOperation === 'select') {
    generateText = '准备素材中…';
  } else if (videoOperation === 'generate') {
    generateText = '提交中…';
  } else if (activeJob) {
    generateText = job.status === 'queued' ? '排队中…' : '生成中…';
  } else if (hasOutput || job.status === 'failed') {
    generateText = '重新生成视频';
  }

  ui.videoGenerateButtonText.textContent = generateText;

  const generateBlockReason = getVideoGenerateBlockReason();
  ui.videoGenerateButton.title = generateBlockReason
    || (isBusy() ? '正在处理当前操作，请稍候。' : '提交真实视频生成任务；成功后自动下载到 outputs/videos。');

  let badgeText = '待选素材';
  let badgeVariant = '';

  if (videoOperation === 'select') {
    badgeText = '准备素材…';
    badgeVariant = 'checking';
  } else if (videoOperation === 'generate') {
    badgeText = '提交中…';
    badgeVariant = 'checking';
  } else if (activeJob) {
    badgeText = job.status === 'queued' ? '排队中…' : '生成中…';
    badgeVariant = 'checking';
  } else if (job.status === 'failed') {
    badgeText = '生成失败';
    badgeVariant = 'muted';
  } else if (hasOutput) {
    badgeText = '已生成';
    badgeVariant = 'ready';
  } else if (selectedStyle) {
    if (!isVideoModuleAvailable()) {
      badgeText = '适配不可用';
      badgeVariant = 'muted';
    } else if (!isVideoKeyConfigured()) {
      badgeText = '未配置 Key';
      badgeVariant = 'muted';
    } else if (staleReasons.length > 0) {
      badgeText = '需重选素材';
      badgeVariant = 'muted';
    } else {
      badgeText = '可生成';
      badgeVariant = 'primary';
    }
  } else if (!videoStateLoaded && videoLoadError) {
    badgeText = '读取失败';
    badgeVariant = 'muted';
  }

  setVideoActionBadge(badgeText, badgeVariant);
  ui.videoActionButton.title = busy
    ? (videoOperation || activeJob
      ? '视频任务处理中，请稍候。'
      : '正在处理当前操作，请稍候。')
    : generateBlockReason
      ? generateBlockReason
      : hasOutput
        ? '使用当前素材和提示词重新生成视频；成功后替换为最新成品。'
        : '使用所选海报原始底图作为首帧，提交真实视频生成任务。';
  ui.videoActionButton.classList.toggle('is-busy', videoOperation !== null || activeJob);
  ui.videoActionButton.setAttribute('aria-busy', videoOperation !== null || activeJob ? 'true' : 'false');

  updateControlStates();
}

/* --------------------------------------------------------------------------
   资料恢复、应用与自动保存
   -------------------------------------------------------------------------- */

function applyProfileDataToState(profile) {
  const nextProduct = normalizeProductShape(profile?.currentProduct);
  const nextPromo = normalizePromoShape(profile?.currentPromo);

  originalRecognition = normalizeOriginalRecognition(profile?.originalRecognition);
  confirmedProduct = normalizeConfirmedProduct(profile?.confirmedProduct);
  confirmedInvalidated = false;
  promoDraft = normalizePromoDraftRecord(profile?.promoDraft);

  const rawOwnership = profile?.promoOwnership;

  promoOwnership = ['empty', 'auto', 'user'].includes(rawOwnership) ? rawOwnership : 'empty';

  if (!hasAnyPromoValue(nextPromo)) {
    promoOwnership = 'empty';
  } else if (promoOwnership === 'empty') {
    promoOwnership = 'user';
  }

  for (const key of PRODUCT_KEYS) {
    productFieldInputs[key].value = nextProduct[key].value;
    productNeedsReview[key] = Boolean(nextProduct[key].needsReview);
    store.updateField('product', key, nextProduct[key].value);
  }

  for (const key of PROMO_KEYS) {
    promoFieldInputs[key].value = nextPromo[key];
    store.updateField('promo', key, nextPromo[key]);
  }
}

function applyProfileSaveMetadata(profile) {
  profileRevision = Number(profile?.revision) || 0;
  profileSavedAt = profile?.updatedAt || null;
  saveDirty = false;
  saveError = '';
  saveStatus = profileSavedAt ? 'saved' : 'idle';
  window.clearTimeout(saveTimer);
  saveTimer = null;
  renderDataPanel();
}

function scheduleProfileSave(delay = SAVE_DEBOUNCE_MS) {
  if (profileHydrating) {
    return;
  }

  saveDirty = true;

  if (saveStatus !== 'saving') {
    saveStatus = 'pending';
    saveError = '';
    renderDataPanel();
  }

  window.clearTimeout(saveTimer);
  saveTimer = window.setTimeout(() => {
    void startSaveLoop().catch(() => {});
  }, delay);
}

function startSaveLoop() {
  if (saveLoopPromise) {
    saveDirty = true;
    return saveLoopPromise;
  }

  saveLoopPromise = (async () => {
    while (saveDirty) {
      saveDirty = false;
      saveStatus = 'saving';
      saveError = '';
      renderDataPanel();

      try {
        const saved = await saveProductProfile(buildProfilePayload());
        profileRevision = Number(saved?.revision) || profileRevision;
        profileSavedAt = saved?.updatedAt || utcNowIso();
        saveStatus = saveDirty ? 'pending' : 'saved';
        renderDataPanel();
      } catch (error) {
        saveDirty = true;
        saveStatus = 'error';
        saveError = error instanceof Error ? error.message : '保存失败，请稍后重试。';
        renderDataPanel();
        throw error;
      }
    }
  })().finally(() => {
    saveLoopPromise = null;
  });

  return saveLoopPromise;
}

async function flushProfileSave() {
  if (profileHydrating) {
    return;
  }

  window.clearTimeout(saveTimer);
  saveTimer = null;
  saveDirty = true;
  await startSaveLoop();
}

async function waitForActiveSave() {
  window.clearTimeout(saveTimer);
  saveTimer = null;

  if (saveLoopPromise) {
    try {
      await saveLoopPromise;
    } catch {
      // 允许确认操作尝试覆盖保存；失败时由本次确认请求返回错误。
    }
  }
}

async function hydrateImageFromProfile(imageMeta) {
  const previousUrl = store.getState().image.objectUrl;

  if (previousUrl) {
    URL.revokeObjectURL(previousUrl);
  }

  if (!imageMeta) {
    store.clearImage();
    resetImageUi();
    return;
  }

  try {
    const blob = await fetchProfileImageBlob(imageMeta);
    const type = typeof imageMeta.mediaType === 'string' && imageMeta.mediaType ? imageMeta.mediaType : blob.type;
    const file = new File([blob], imageMeta.name || 'product-image', { type });
    const objectUrl = URL.createObjectURL(file);
    const image = {
      status: 'ready',
      file,
      objectUrl,
      name: imageMeta.name || '产品图片',
      size: Number(imageMeta.bytes) || blob.size,
      type,
      width: Number(imageMeta.width) || 0,
      height: Number(imageMeta.height) || 0,
      imageId: imageMeta.id || null,
      remoteUrl: imageMeta.url || null
    };

    store.setImage(image);
    renderImagePreview(image);
    clearUploadError();
  } catch (error) {
    store.clearImage();
    resetImageUi();
    showUploadError(error instanceof Error ? error.message : '已保存的产品图片无法读取，请重新上传。');
  }
}

async function hydrateWorkspace() {
  const profile = await fetchProductProfile();

  await hydrateImageFromProfile(profile?.image || null);
  applyProfileDataToState(profile);
  profileRevision = Number(profile?.revision) || 0;
  profileSavedAt = profile?.updatedAt || null;
  saveDirty = false;
  saveError = '';
  saveStatus = profileSavedAt ? 'saved' : 'idle';
  hidePromoNotice();
  hideRecognitionNotice();
  renderProductState();
  renderPromoState();
  renderDataPanel();
  profileLoaded = true;
}

async function hydratePosterState() {
  try {
    const data = await fetchPosterState();
    posterState = normalizePosterState(data.posters);
    posterGeneration = data.generation && typeof data.generation === 'object' ? data.generation : null;
    posterStateLoaded = true;
    posterLoadError = '';
    renderPosterState();
  } catch (error) {
    posterLoadError = error instanceof Error ? error.message : '读取本机海报状态失败，请稍后重试。';
    renderPosterState();
    throw error;
  }
}

/* --------------------------------------------------------------------------
   产品信息编辑、确认与人工复核
   -------------------------------------------------------------------------- */

function invalidateConfirmationIfNeeded() {
  if (confirmedProduct !== null) {
    confirmedProduct = null;
    confirmedInvalidated = true;
  }
}

function handleProductFieldInput(key, input) {
  if (isBusy()) {
    return;
  }

  store.updateField('product', key, input.value);
  invalidateConfirmationIfNeeded();

  if (!input.value.trim()) {
    productNeedsReview[key] = true;
  } else if (productNeedsReview[key]) {
    productNeedsReview[key] = false;
  }

  renderProductState();
  scheduleProfileSave();
}

function focusProductIssue(issue) {
  const input = productFieldInputs[issue.key];

  if (!input) {
    return;
  }

  const behavior = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
  input.scrollIntoView({ block: 'center', behavior });

  if (issue.type === 'empty') {
    input.focus({ preventScroll: true });
  } else if (!productReviewFlags[issue.key].hidden) {
    productReviewFlags[issue.key].focus({ preventScroll: true });
  } else {
    input.focus({ preventScroll: true });
  }
}

function handleReviewFlagClick(key) {
  if (isBusy()) {
    return;
  }

  const input = productFieldInputs[key];
  const label = PRODUCT_LABELS[key];

  if (!input.value.trim()) {
    input.focus();
    showRecognitionNotice(
      'warning',
      `请先填写“${label}”`,
      '该字段当前为空，不能仅凭点击确认消除“需确认”提示；请填写内容，或补充其他可靠信息。'
    );
    showToast('字段仍需填写', `请先填写“${label}”再做确认。`, 'warning');
    return;
  }

  if (!productNeedsReview[key]) {
    return;
  }

  productNeedsReview[key] = false;
  invalidateConfirmationIfNeeded();
  renderProductState();
  scheduleProfileSave();
}

async function handleConfirmProductClick() {
  if (isBusy() || confirmedProduct !== null) {
    return;
  }

  const product = getProductFieldsFromForm();
  const issues = getProductIssues(product);

  if (issues.length > 0) {
    const issueList = issues
      .map((issue) => `${issue.label}（${issue.type === 'empty' ? '未填写' : '需确认'}）`)
      .join('、');

    showRecognitionNotice(
      'warning',
      `还有 ${issues.length} 项产品信息待处理`,
      `以下必要信息尚未完成确认：${issueList}。请补全内容，或点击字段旁的“需确认”确认当前值，然后再点击“确认产品信息”。`
    );
    showToast('产品信息待完善', `还有 ${issues.length} 项信息未完成，请先处理。`, 'warning');
    focusProductIssue(issues[0]);
    renderDataPanel();
    return;
  }

  const now = utcNowIso();
  const resolvedFields = {};

  for (const key of PRODUCT_KEYS) {
    resolvedFields[key] = { value: product[key].value.trim(), needsReview: false };
  }

  const candidateConfirmed = {
    fields: cloneJson(resolvedFields),
    confirmedAt: now,
    imageId: store.getState().image.imageId || null
  };

  confirming = true;
  updateControlStates();
  hideRecognitionNotice();
  setRecognitionNoticeLoading();

  await waitForActiveSave();

  const snapshot = {
    ...buildProfilePayload(),
    currentProduct: cloneJson(resolvedFields),
    confirmedProduct: candidateConfirmed
  };

  try {
    const saved = await saveProductProfile(snapshot);
    const receivedConfirmed = normalizeConfirmedProduct(saved?.confirmedProduct) || candidateConfirmed;

    for (const key of PRODUCT_KEYS) {
      productFieldInputs[key].value = resolvedFields[key].value;
      store.updateField('product', key, resolvedFields[key].value);
      productNeedsReview[key] = false;
    }

    confirmedProduct = {
      ...receivedConfirmed,
      fields: cloneJson(resolvedFields)
    };
    confirmedInvalidated = false;
    profileRevision = Number(saved?.revision) || profileRevision;
    profileSavedAt = saved?.updatedAt || now;
    saveDirty = false;
    saveError = '';
    saveStatus = 'saved';
    window.clearTimeout(saveTimer);
    saveTimer = null;
    confirming = false;
    renderProductState();
    renderPromoState();
    renderDataPanel();
    updateControlStates();
    void refreshVideoState();
    showToast('产品信息已确认', '统一产品数据已生成并保存，可供后续步骤与视频生成使用。', 'success');
  } catch (error) {
    const message = error instanceof Error ? error.message : '保存产品信息失败，请稍后重试。';

    saveStatus = 'error';
    saveError = message;
    saveDirty = true;
    confirming = false;
    renderProductState();
    showRecognitionNotice('error', '产品信息确认失败', `${message} 请稍后重试。`);
    renderDataPanel();
    updateControlStates();
    showToast('产品信息确认失败', message, 'error');
  }
}

function setRecognitionNoticeLoading() {
  showRecognitionNotice('loading', '正在确认并保存产品信息…', '正在生成统一产品数据并保存到本机，请稍候。');
}

/* --------------------------------------------------------------------------
   宣传初稿生成与编辑
   -------------------------------------------------------------------------- */

function normalizePromoDraftFields(rawFields) {
  if (!rawFields || typeof rawFields !== 'object' || Array.isArray(rawFields)) {
    throw new Error('宣传初稿服务返回的数据格式不完整，请重试。');
  }

  const normalized = {};

  for (const key of PROMO_KEYS) {
    const raw = rawFields[key];
    const text = typeof raw === 'string'
      ? raw
      : raw && typeof raw === 'object' && typeof raw.value === 'string'
        ? raw.value
        : '';
    const input = promoFieldInputs[key];
    const maxLength = Number(input?.maxLength);
    let value = text.replace(/\s+/g, ' ').trim();

    if (Number.isFinite(maxLength) && maxLength > 0 && value.length > maxLength) {
      value = value.slice(0, maxLength);
    }

    if (!value) {
      throw new Error('宣传初稿服务返回的字段不完整，请重试。');
    }

    normalized[key] = value;
  }

  return normalized;
}

function setPromoFieldsToForm(fields) {
  for (const key of PROMO_KEYS) {
    promoFieldInputs[key].value = fields[key];
    store.updateField('promo', key, fields[key]);
  }
}

async function requestPromoDraft(productFields) {
  showPromoNotice(
    'loading',
    '正在生成宣传初稿…',
    '正在根据当前产品信息生成宣传标题、宣传语、目标受众和补充信息，请稍候。'
  );

  const controller = new AbortController();
  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, PROMO_GENERATION.clientTimeoutMs);

  let result;

  try {
    result = await generatePromoDraft({ product: productFields }, { signal: controller.signal });
  } catch (error) {
    console.error('宣传初稿生成出现异常：', error);
    result = {
      ok: false,
      aborted: false,
      code: 'UNEXPECTED_ERROR',
      message: '宣传初稿生成出现异常，请稍后重试。'
    };
  } finally {
    window.clearTimeout(timer);
  }

  if (result.aborted) {
    result = timedOut
      ? { ok: false, code: 'PROMO_TIMEOUT', message: '宣传初稿生成超时，请稍后重试。' }
      : { ok: false, code: 'PROMO_CANCELLED', message: '宣传初稿生成已取消，请重试。' };
  }

  if (!result.ok) {
    markAvailabilityError(result.code, result.message);

    if (result.code === 'NETWORK_ERROR') {
      renderRecognitionAvailability();
    }

    showPromoNotice('error', '宣传初稿生成失败', result.message || '宣传初稿生成失败，请稍后重试。');
    return { ok: false, message: result.message || '宣传初稿生成失败，请稍后重试。' };
  }

  let fields;

  try {
    fields = normalizePromoDraftFields(result.fields);
  } catch (error) {
    const message = error instanceof Error ? error.message : '宣传初稿服务返回的数据格式不完整，请重试。';
    showPromoNotice('error', '宣传初稿格式异常', message);
    return { ok: false, message };
  }

  promoDraft = {
    fields: cloneJson(fields),
    meta: result.meta && typeof result.meta === 'object' ? cloneJson(result.meta) : {},
    generatedAt: utcNowIso()
  };
  promoOwnership = 'auto';
  setPromoFieldsToForm(fields);
  showPromoNotice(
    'success',
    '宣传初稿已生成',
    `已根据当前产品信息填入四个宣传字段，请人工校对后使用。模型：${describeRecognitionModel(result.meta)}。`
  );
  renderPromoState();
  renderDataPanel();
  scheduleProfileSave();
  return { ok: true, fields, meta: result.meta };
}

async function handleGeneratePromoClick() {
  if (isBusy()) {
    return;
  }

  const product = getProductFieldsFromForm();

  if (!hasAnyProductValue(product)) {
    showPromoNotice(
      'warning',
      '暂无可用于生成的产品信息',
      '请先上传图片并识别产品信息，或先填写产品信息，再点击“生成宣传初稿”。'
    );
    showToast('暂无可生成的产品信息', '请先识别或填写产品信息，再生成宣传初稿。', 'warning');
    return;
  }

  promoBusy = true;
  renderPromoState();
  updateControlStates();

  let result;

  try {
    result = await requestPromoDraft(cloneJson(product));
  } catch (error) {
    const message = error instanceof Error ? error.message : '宣传初稿生成出现异常，请稍后重试。';
    console.error('宣传初稿生成出现异常：', error);
    showPromoNotice('error', '宣传初稿生成失败', message);
    result = { ok: false, message };
  } finally {
    promoBusy = false;
    renderPromoState();
    renderRecognitionAvailability();
    updateControlStates();
    renderDataPanel();
  }

  if (result.ok) {
    showToast('宣传初稿已生成', '已填入标题、宣传语、目标受众和补充信息，请核对后使用。', 'success');
  } else {
    showToast('宣传初稿生成失败', result.message || '请稍后重试。', 'error');
  }
}

function handlePromoFieldInput(key, input) {
  if (isBusy()) {
    return;
  }

  store.updateField('promo', key, input.value);

  if (hasAnyPromoValue()) {
    promoOwnership = 'user';
  } else {
    promoOwnership = 'empty';
    promoDraft = null;
  }

  hidePromoNotice();
  renderPromoState();
  renderDataPanel();
  scheduleProfileSave();
}

function getPosterGenerationBlockReason() {
  if (!confirmedProduct) {
    return '请先完成并确认产品信息，再生成三款海报底图。';
  }

  const image = store.getState().image;

  if (image.status !== 'ready' || !image.file) {
    return '请先上传并保留产品图片，再生成三款海报底图。';
  }

  if (posterGeneration && posterGeneration.api_key_configured === false) {
    return '尚未配置 SILICONFLOW_API_KEY。请在项目根目录 .env 中写入该变量后刷新页面重试。';
  }

  return '';
}

function absorbPosterGenerationResult(styleKey, result) {
  if (result && result.posters) {
    posterState = normalizePosterState(result.posters);
    posterStateLoaded = true;
    posterLoadError = '';
  } else if (result && result.ok === true && result.poster) {
    const partial = normalizePosterState({ styles: { [styleKey]: result.poster } });
    posterState.styles[styleKey] = partial.styles[styleKey];
    posterStateLoaded = true;
  }

  if (result && result.generation && typeof result.generation === 'object') {
    posterGeneration = result.generation;
  }

  if (!result || result.ok !== true) {
    const error = {
      code: typeof result?.code === 'string' && result.code ? result.code : 'POSTER_GENERATION_FAILED',
      message: typeof result?.message === 'string' && result.message
        ? result.message
        : '海报生成失败，请稍后重试。'
    };

    posterTransientErrors[styleKey] = error;
    return {
      ok: false,
      style: styleKey,
      code: error.code,
      message: error.message,
      fatal: POSTER_FATAL_ERROR_CODES.has(error.code)
    };
  }

  delete posterTransientErrors[styleKey];
  return { ok: true, style: styleKey };
}

async function handlePosterGeneration({ mode = 'all', styleKey = null } = {}) {
  if (isBusy()) {
    return;
  }

  if (mode === 'single' && !POSTER_STYLE_KEYS.includes(styleKey)) {
    return;
  }

  const targetStyles = mode === 'single' ? [styleKey] : [...POSTER_STYLE_KEYS];
  const blockReason = getPosterGenerationBlockReason();

  if (blockReason) {
    showPosterNotice('warning', '暂时无法生成海报底图', blockReason);
    showToast('暂时无法生成海报底图', blockReason, 'warning');
    return;
  }

  const hadPosterBefore = mode === 'single'
    ? Boolean(posterState?.styles?.[styleKey]?.poster_image)
    : getPosterImageCount('poster_image') > 0;

  posterBusy = true;
  posterBusyKind = 'base';
  posterMode = mode;
  posterActiveStyle = null;
  posterTransientErrors = {};
  posterTypesetTransientErrors = {};
  updateControlStates();
  renderPosterState();

  let targetOutcome = null;
  let stopped = false;
  let fatalMessage = '';

  try {
    for (const key of targetStyles) {
      if (stopped) {
        break;
      }

      posterActiveStyle = key;
      updateControlStates();
      renderPosterState();

      let result;

      try {
        result = await generatePosterBase(key);
      } catch (error) {
        console.error('海报生成出现异常：', error);
        result = {
          ok: false,
          style: key,
          code: 'UNEXPECTED_ERROR',
          message: error instanceof Error ? error.message : '海报生成出现异常，请稍后重试。'
        };
      }

      const outcome = absorbPosterGenerationResult(key, result);

      if (mode === 'single') {
        targetOutcome = outcome;
      }

      if (!outcome.ok) {
        if (outcome.fatal) {
          stopped = true;
          fatalMessage = outcome.message;
        } else {
          fatalMessage = '';
        }
      }

      renderPosterState();
      updateControlStates();
    }
  } catch (error) {
    console.error('海报生成流程出现异常：', error);

    if (posterActiveStyle) {
      posterTransientErrors[posterActiveStyle] = {
        code: 'UNEXPECTED_ERROR',
        message: error instanceof Error ? error.message : '海报生成流程出现异常，请稍后重试。'
      };
      fatalMessage = posterTransientErrors[posterActiveStyle].message;
    }
  } finally {
    posterBusy = false;
    posterBusyKind = null;
    posterActiveStyle = null;
    posterMode = null;
    updateControlStates();
    renderPosterState();
  }

  const errors = collectPosterErrors();
  const baseCount = POSTER_STYLE_KEYS.filter((key) => Boolean(posterState?.styles?.[key]?.base_image)).length;

  if (mode === 'single') {
    const name = posterStyleName(styleKey);

    if (targetOutcome && targetOutcome.ok) {
      showToast(
        `「${name}」底图生成成功`,
        hadPosterBefore
          ? '已保存 base_image；原文字海报已清除，可点击“生成文字海报”重新排版。'
          : '已保存 base_image；可点击“生成文字海报”添加中文文字并下载成品。',
        'success'
      );
    } else {
      const error = getPosterStyleError(styleKey);
      showToast(`「${name}」底图生成失败`, error?.message || '请稍后重试。', 'error');
    }

    return;
  }

  if (errors.length === 0 && baseCount === POSTER_STYLE_KEYS.length) {
    showToast(
      '三款海报底图已生成',
      hadPosterBefore
        ? '三款已依次调用后端 Kolors 并保存 base_image；原文字海报已清除，可重新排版。'
        : '三款已依次调用后端 Kolors 并保存 base_image；可以在创意生成区生成文字海报。',
      'success'
    );
    return;
  }

  if (errors.length > 0) {
    const names = errors.map((entry) => entry.name).join('、');
    const title = baseCount === 0 ? '海报生成失败' : '海报生成部分失败';
    let message = `${names} 生成失败；具体原因见创意生成区提示。`;

    if (baseCount > 0) {
      message += ' 已成功的海报底图已保留。';
    }

    if (stopped && fatalMessage) {
      message += ` 后续款式未继续生成：${fatalMessage}`;
    }

    showToast(title, message, 'error');
    return;
  }

  showToast('海报尚未全部生成', `当前已保存 ${baseCount}/3 款底图，请重试生成。`, 'warning');
}

function getPosterTypesetBlockReason() {
  if (!confirmedProduct) {
    return '请先完成并确认产品信息，再生成文字海报。';
  }

  const promo = store.getState().promo;

  if (typeof promo.title !== 'string' || !promo.title.trim()
    || typeof promo.slogan !== 'string' || !promo.slogan.trim()) {
    return '请先填写宣传标题和宣传语，再生成文字海报。';
  }

  if (!areAllPosterBasesReady()) {
    return '请先生成三款海报底图，再统一添加中文文字。';
  }

  if (!isPosterTypographyAvailable()) {
    return getPosterTypographyUnavailableMessage() || '海报文字排版依赖未安装。';
  }

  return '';
}

function absorbPosterTypesetResult(styleKey, result) {
  if (result && result.posters) {
    posterState = normalizePosterState(result.posters);
    posterStateLoaded = true;
    posterLoadError = '';
  } else if (result && result.ok === true && result.poster) {
    const partial = normalizePosterState({ styles: { [styleKey]: result.poster } });
    posterState.styles[styleKey] = partial.styles[styleKey];
    posterStateLoaded = true;
  }

  if (result && result.generation && typeof result.generation === 'object') {
    posterGeneration = result.generation;
  }

  if (!result || result.ok !== true) {
    const error = {
      code: typeof result?.code === 'string' && result.code ? result.code : 'POSTER_TYPESET_FAILED',
      message: typeof result?.message === 'string' && result.message
        ? result.message
        : '文字海报生成失败，请稍后重试。'
    };

    posterTypesetTransientErrors[styleKey] = error;
    return {
      ok: false,
      style: styleKey,
      code: error.code,
      message: error.message
    };
  }

  delete posterTypesetTransientErrors[styleKey];
  return { ok: true, style: styleKey };
}

async function handlePosterTypeset() {
  if (isBusy()) {
    return;
  }

  const initialReason = getPosterTypesetBlockReason();

  if (initialReason) {
    showPosterNotice('warning', '暂时无法生成文字海报', initialReason);
    showToast('暂时无法生成文字海报', initialReason, 'warning');
    return;
  }

  posterBusy = true;
  posterBusyKind = 'typeset';
  posterMode = 'all';
  posterActiveStyle = null;
  posterTypesetTransientErrors = {};
  updateControlStates();
  renderPosterState();

  try {
    await flushProfileSave();
  } catch (error) {
    const message = error instanceof Error ? error.message : '宣传文案保存失败，请稍后重试。';
    posterBusy = false;
    posterBusyKind = null;
    posterMode = null;
    posterActiveStyle = null;
    updateControlStates();
    renderPosterState();
    showPosterNotice('error', '保存宣传文案失败', message);
    showToast('保存宣传文案失败', message, 'error');
    return;
  }

  const reasonAfterSave = getPosterTypesetBlockReason();

  if (reasonAfterSave) {
    posterBusy = false;
    posterBusyKind = null;
    posterMode = null;
    posterActiveStyle = null;
    updateControlStates();
    renderPosterState();
    showPosterNotice('warning', '暂时无法生成文字海报', reasonAfterSave);
    showToast('暂时无法生成文字海报', reasonAfterSave, 'warning');
    return;
  }

  try {
    for (const key of POSTER_STYLE_KEYS) {
      posterActiveStyle = key;
      updateControlStates();
      renderPosterState();

      let result;

      try {
        result = await typesetPoster(key);
      } catch (error) {
        console.error('文字海报生成出现异常：', error);
        result = {
          ok: false,
          style: key,
          code: 'UNEXPECTED_ERROR',
          message: error instanceof Error ? error.message : '文字海报生成出现异常，请稍后重试。'
        };
      }

      absorbPosterTypesetResult(key, result);
      updateControlStates();
      renderPosterState();
    }
  } catch (error) {
    console.error('文字海报生成流程出现异常：', error);

    if (posterActiveStyle) {
      posterTypesetTransientErrors[posterActiveStyle] = {
        code: 'UNEXPECTED_ERROR',
        message: error instanceof Error ? error.message : '文字海报生成流程出现异常，请稍后重试。'
      };
    }
  } finally {
    posterBusy = false;
    posterBusyKind = null;
    posterActiveStyle = null;
    posterMode = null;
    updateControlStates();
    renderPosterState();
  }

  const errors = collectPosterTypesetErrors();
  const posterCount = getPosterImageCount('poster_image');

  if (errors.length === 0 && posterCount === POSTER_STYLE_KEYS.length) {
    showToast('三款文字海报已生成', 'base_image 保持不变，poster_image 可直接预览和下载。', 'success');
    return;
  }

  if (errors.length > 0) {
    const names = errors.map((entry) => entry.name).join('、');
    const title = posterCount === 0
      ? '文字海报生成失败'
      : posterCount === POSTER_STYLE_KEYS.length
        ? '文字海报重新排版失败'
        : '文字海报部分生成失败';
    let message = `${names} 生成失败；具体原因见创意生成区提示。`;

    if (posterCount > 0) {
      message += ' 已成功的文字海报已保留。';
    }

    showToast(title, message, 'error');
    return;
  }

  showToast('文字海报尚未全部生成', `当前已保存 ${posterCount}/3 款文字海报，请重试。`, 'warning');
}

async function handlePosterDownload(styleKey) {
  const poster = normalizePosterImageRecord(posterState?.styles?.[styleKey]?.poster_image);

  if (!poster) {
    showToast('暂无可下载的文字海报', '请先生成文字海报。', 'warning');
    return;
  }

  try {
    const response = await fetch(poster.url, { cache: 'no-store' });

    if (!response.ok) {
      throw new Error(`下载失败（HTTP ${response.status}）。`);
    }

    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = objectUrl;
    anchor.download = `${styleKey}-poster.png`;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  } catch (error) {
    showToast('下载海报失败', error instanceof Error ? error.message : '请稍后重试。', 'error');
  }
}

function clearVideoPromptSaveTimer() {
  if (videoPromptSaveTimer !== null) {
    window.clearTimeout(videoPromptSaveTimer);
    videoPromptSaveTimer = null;
  }
}

function applyVideoPayload(payload) {
  if (!payload || typeof payload !== 'object') {
    return;
  }

  if (payload.video && typeof payload.video === 'object') {
    videoState = normalizeVideoState(payload.video);
    videoStateLoaded = true;
    videoLoadError = '';

    if (isVideoJobActive()) {
      videoTransientError = null;
    }
  }

  if (payload.generation && typeof payload.generation === 'object') {
    videoGeneration = payload.generation;
  }
}

async function hydrateVideoState() {
  try {
    const data = await fetchVideoState();
    applyVideoPayload(data);
    renderVideoState();

    if (isVideoJobActive()) {
      scheduleVideoPoll(0);
    }
  } catch (error) {
    videoLoadError = error instanceof Error ? error.message : '读取本机视频状态失败，请稍后重试。';
    renderVideoState();
    throw error;
  }
}

async function refreshVideoState() {
  try {
    const data = await fetchVideoState();
    applyVideoPayload(data);
    renderVideoState();

    if (isVideoJobActive()) {
      scheduleVideoPoll(0);
    }
  } catch (error) {
    console.error('刷新视频状态失败：', error);
  }
}

function scheduleVideoPromptSave() {
  clearVideoPromptSaveTimer();

  if (!videoState.selection.style || videoOperation !== null || isVideoJobActive()) {
    return;
  }

  videoPromptSaveTimer = window.setTimeout(() => {
    videoPromptSaveTimer = null;
    void persistVideoPrompt();
  }, 650);
}

async function waitForVideoPromptSave() {
  if (!videoPromptSavePromise) {
    return;
  }

  try {
    await videoPromptSavePromise;
  } catch {
    // 具体错误已经由保存函数处理；后续操作仍使用当前输入框中的提示词。
  }
}

async function persistVideoPrompt() {
  if (videoPromptSavePromise || !videoPromptDirty || !videoState.selection.style) {
    return;
  }

  if (videoOperation !== null || isVideoJobActive()) {
    return;
  }

  const prompt = ui.videoPrompt.value;

  if (!prompt.trim()) {
    return;
  }

  const savePromise = (async () => {
    try {
      const result = await saveVideoPrompt(prompt);

      if (result.video || result.generation) {
        applyVideoPayload(result);
      }

      if (result.ok) {
        if (ui.videoPrompt.value.trim() === (videoState.selection.prompt || '').trim()) {
          videoPromptDirty = false;
        }
      } else if (result.code === 'VIDEO_JOB_ACTIVE') {
        if (isVideoJobActive()) {
          scheduleVideoPoll(0);
        }
      } else if (result.code !== 'ABORTED') {
        showToast('视频提示词保存失败', result.message || '请稍后重试。', 'error');
      }
    } catch (error) {
      showToast(
        '视频提示词保存失败',
        error instanceof Error ? error.message : '请稍后重试。',
        'error'
      );
    } finally {
      videoPromptSavePromise = null;

      if (videoPromptDirty && videoOperation === null && !isVideoJobActive()) {
        scheduleVideoPromptSave();
      }

      renderVideoState();
    }
  })();

  videoPromptSavePromise = savePromise;
  await savePromise;
}

function handleVideoPromptInput() {
  if (videoOperation !== null || isVideoJobActive() || !videoState.selection.style) {
    return;
  }

  videoPromptDirty = true;
  videoTransientError = null;
  scheduleVideoPromptSave();
  renderVideoState();
}

async function handleVideoSelect(styleKey) {
  if (isBusy()) {
    return;
  }

  const initialReason = getVideoSourceBlockReason(styleKey);

  if (initialReason) {
    showToast('暂时无法选择视频素材', initialReason, 'warning');
    return;
  }

  videoOperation = 'select';
  clearVideoPromptSaveTimer();
  videoTransientError = null;
  updateControlStates();
  renderVideoState();

  let succeeded = false;

  try {
    await waitForVideoPromptSave();

    const result = await selectVideoSource(styleKey);
    applyVideoPayload(result);

    if (result.ok) {
      succeeded = true;
      videoPromptDirty = false;
      videoTransientError = null;
      showToast(
        '视频素材已选择',
        `已使用「${posterStyleName(styleKey)}」的原始底图生成 9:16 首帧与视频提示词。`,
        'success'
      );
    } else {
      videoTransientError = {
        title: '选择视频素材失败',
        message: result.message || '请稍后重试。'
      };
      showToast('选择视频素材失败', result.message || '请稍后重试。', 'error');
    }
  } catch (error) {
    videoTransientError = {
      title: '选择视频素材失败',
      message: error instanceof Error ? error.message : '请稍后重试。'
    };
    showToast(
      '选择视频素材失败',
      error instanceof Error ? error.message : '请稍后重试。',
      'error'
    );
  } finally {
    videoOperation = null;

    if (!succeeded && videoPromptDirty) {
      scheduleVideoPromptSave();
    }

    updateControlStates();
    renderVideoState();
  }
}

async function handleVideoGenerate() {
  if (isBusy()) {
    return;
  }

  const initialReason = getVideoGenerateBlockReason();

  if (initialReason) {
    showVideoNotice('error', '暂时无法生成视频', initialReason);
    showToast('暂时无法生成视频', initialReason, 'warning');
    return;
  }

  videoOperation = 'generate';
  clearVideoPromptSaveTimer();
  videoTransientError = null;
  updateControlStates();
  renderVideoState();
  const prompt = ui.videoPrompt.value;

  try {
    await waitForVideoPromptSave();

    const result = await generateVideo(prompt);
    applyVideoPayload(result);

    if (result.video && videoState.selection.prompt.trim() === prompt.trim()) {
      videoPromptDirty = false;
    }

    if (result.ok) {
      const requestId = result.requestId || videoState.job.request_id || '';
      videoTransientError = null;
      showToast(
        '视频任务已提交',
        `任务编号：${requestId || '—'}。生成完成后会自动下载并保存到 outputs/videos。`,
        'success'
      );
    } else {
      if (result.code !== 'VIDEO_JOB_ACTIVE' && result.code !== 'ABORTED') {
        videoTransientError = {
          title: videoState.job.status === 'failed' ? '视频生成失败' : '提交视频生成任务失败',
          message: result.message || '请稍后重试。'
        };
      }
      showToast('提交视频生成任务失败', result.message || '请稍后重试。', 'error');
    }
  } catch (error) {
    videoTransientError = {
      title: '提交视频生成任务失败',
      message: error instanceof Error ? error.message : '请稍后重试。'
    };
    showToast(
      '提交视频生成任务失败',
      error instanceof Error ? error.message : '请稍后重试。',
      'error'
    );
  } finally {
    videoOperation = null;
    updateControlStates();
    renderVideoState();

    if (isVideoJobActive()) {
      scheduleVideoPoll(0);
    } else if (videoPromptDirty) {
      scheduleVideoPromptSave();
    }
  }
}

async function handleVideoDownload() {
  const output = videoState.output;

  if (!output || !output.url) {
    showToast('暂无可下载的宣传视频', '请先生成视频。', 'warning');
    return;
  }

  try {
    const response = await fetch(output.url, { cache: 'no-store' });

    if (!response.ok) {
      throw new Error(`下载失败（HTTP ${response.status}）。`);
    }

    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = objectUrl;
    anchor.download = output.file || 'promotion-video.mp4';
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  } catch (error) {
    showToast('下载视频失败', error instanceof Error ? error.message : '请稍后重试。', 'error');
  }
}

function scheduleVideoPoll(delay = getVideoPollIntervalMs()) {
  if (videoPollTimer !== null) {
    window.clearTimeout(videoPollTimer);
    videoPollTimer = null;
  }

  if (!isVideoJobActive()) {
    return;
  }

  videoPollTimer = window.setTimeout(() => {
    videoPollTimer = null;
    void pollVideoState();
  }, Math.max(0, Number(delay) || 0));
}

async function pollVideoState() {
  if (videoPollInFlight || !isVideoJobActive()) {
    return;
  }

  videoPollInFlight = true;

  try {
    const data = await fetchVideoState();
    applyVideoPayload(data);
  } catch (error) {
    console.error('查询视频任务状态失败：', error);
  } finally {
    videoPollInFlight = false;
    renderVideoState();

    if (isVideoJobActive()) {
      scheduleVideoPoll();
    } else if (videoPromptDirty && videoOperation === null) {
      scheduleVideoPromptSave();
    }
  }
}

/* --------------------------------------------------------------------------
   图片：预览、上传、移除与更换
   -------------------------------------------------------------------------- */

function waitForImage(url) {
  return new Promise((resolve, reject) => {
    const probe = new Image();
    probe.decoding = 'async';
    probe.onload = () => resolve(probe);
    probe.onerror = () => reject(new Error('无法解码图片。'));
    probe.src = url;
  });
}

function renderImagePreview(image) {
  ui.imagePreview.src = image.objectUrl;
  ui.imagePreview.alt = `${image.name} 产品图片预览`;
  ui.previewPane.hidden = false;
  ui.previewMeta.hidden = false;
  ui.uploadSamples.hidden = true;
  ui.uploadTrigger.hidden = true;

  ui.imageName.textContent = image.name;
  ui.imageName.title = image.name;
  ui.imageInfo.textContent = `${getImageFormatLabel(image)} · ${image.width} × ${image.height} px · ${formatFileSize(image.size)}`;
  setPill(ui.imageStatus, '已上传', 'ready');
}

function resetImageUi() {
  ui.imagePreview.removeAttribute('src');
  ui.imagePreview.alt = '';
  ui.previewPane.hidden = true;
  ui.previewMeta.hidden = true;
  ui.uploadSamples.hidden = false;
  ui.uploadTrigger.hidden = false;
  ui.imageName.textContent = '';
  ui.imageName.removeAttribute('title');
  ui.imageInfo.textContent = '';
  setPill(ui.imageStatus, '未上传', 'neutral');
}

function revokeCurrentImageUrl() {
  const currentUrl = store.getState().image.objectUrl;

  if (currentUrl) {
    URL.revokeObjectURL(currentUrl);
  }
}

function renderAfterImageChange() {
  renderProductState();

  if (!confirmedProduct && !originalRecognition) {
    const product = getProductFieldsFromForm();
    const imagePresent = store.getState().image.status === 'ready';

    if (hasAnyProductValue(product)) {
      setPill(ui.recognitionStatus, '未识别', 'neutral');
      showRecognitionNotice(
        'info',
        imagePresent ? '图片已更换' : '图片已移除',
        imagePresent
          ? '旧的识别结果已经清除。请重新点击“识别产品信息”，或核对并确认当前保留的产品信息。'
          : '产品图片已移除，旧的识别结果也已清除。请重新上传图片并识别，或核对并确认当前保留的产品信息。'
      );
    } else {
      setPill(ui.recognitionStatus, '未识别', 'neutral');
      hideRecognitionNotice();
    }
  }

  hidePromoNotice();
  renderPromoState();
  renderDataPanel();
  updateControlStates();
}

function acceptImageFile(file) {
  void handleImageFile(file).catch((error) => {
    imageBusy = false;
    updateControlStates();
    restoreImageStatus();
    showUploadError(error instanceof Error ? error.message : '图片处理失败，请重新选择图片后重试。');
    resetImageInput();
  });
}

async function handleImageFile(file) {
  const validation = validateImageFile(file);

  if (!validation.ok) {
    showUploadError(validation.message);
    resetImageInput();
    return;
  }

  if (imageBusy) {
    return;
  }

  imageBusy = true;
  clearUploadError();
  setPill(ui.imageStatus, '读取中', 'pending');
  updateControlStates();

  let objectUrl = null;
  let uploaded = false;

  try {
    objectUrl = URL.createObjectURL(file);
    const probe = await waitForImage(objectUrl);

    if (!probe.naturalWidth || !probe.naturalHeight) {
      throw new Error('图片尺寸无效，请更换图片后重试。');
    }

    clearUploadError();
    setPill(ui.imageStatus, '保存中…', 'pending');

    await flushProfileSave();
    const profile = await uploadProfileImage(file, probe.naturalWidth, probe.naturalHeight);
    uploaded = true;

    revokeCurrentImageUrl();

    const remote = profile.image && typeof profile.image === 'object' ? profile.image : {};

    const nextImage = {
      status: 'ready',
      file,
      objectUrl,
      name: file.name || '未命名图片',
      size: file.size,
      type: file.type || '',
      width: probe.naturalWidth,
      height: probe.naturalHeight,
      imageId: remote.id || null,
      remoteUrl: remote.url || null
    };

    store.setImage(nextImage);
    renderImagePreview(nextImage);
    clearUploadError();
    resetImageInput();

    applyProfileDataToState(profile);
    applyProfileSaveMetadata(profile);
    renderAfterImageChange();
  } catch (error) {
    if (objectUrl && !uploaded) {
      URL.revokeObjectURL(objectUrl);
    }

    showUploadError(error instanceof Error ? error.message : '图片保存失败，请稍后重试。');
    restoreImageStatus();
    resetImageInput();
  } finally {
    imageBusy = false;
    updateControlStates();
  }
}

async function handleRemoveImageClick() {
  if (isBusy()) {
    return;
  }

  imageBusy = true;
  updateControlStates();

  try {
    await flushProfileSave();
    const profile = await deleteProfileImage();

    revokeCurrentImageUrl();
    store.clearImage();
    resetImageUi();
    clearUploadError();
    resetImageInput();

    applyProfileDataToState(profile);
    applyProfileSaveMetadata(profile);
    renderAfterImageChange();
  } catch (error) {
    const message = error instanceof Error ? error.message : '移除图片失败，请稍后重试。';
    showUploadError(message);
    showToast('移除图片失败', message, 'error');
  } finally {
    imageBusy = false;
    updateControlStates();
  }
}

async function loadSampleImage() {
  if (sampleLoading || isBusy()) {
    return;
  }

  sampleLoading = true;
  const originalLabel = ui.sampleButton.textContent;
  ui.sampleButton.textContent = '载入中…';
  updateControlStates();

  try {
    const response = await fetch(SAMPLE_IMAGE_URL, { cache: 'no-store' });

    if (!response.ok) {
      throw new Error(`示例图片请求失败：HTTP ${response.status}`);
    }

    const blob = await response.blob();

    if (!blob.size) {
      throw new Error('示例图片为空。');
    }

    const file = new File([blob], '示例产品图-青花瓷茶杯.jpg', {
      type: blob.type || 'image/jpeg'
    });

    await handleImageFile(file);
  } catch {
    showUploadError('示例图片载入失败，请直接选择本地图片上传。');
  } finally {
    sampleLoading = false;
    ui.sampleButton.textContent = originalLabel;
    updateControlStates();
  }
}

/* --------------------------------------------------------------------------
   图片识别：产品信息 + 宣传初稿初稿生成
   -------------------------------------------------------------------------- */

function normalizeRecognitionFields(rawFields) {
  if (!rawFields || typeof rawFields !== 'object' || Array.isArray(rawFields)) {
    throw new Error('识别服务返回的数据格式不完整，请重试。');
  }

  const normalized = {};

  for (const key of PRODUCT_KEYS) {
    const item = rawFields[key];
    const value = item && typeof item.value === 'string'
      ? item.value.replace(/\s+/g, ' ').trim()
      : '';
    const needsReview = !value || item?.needsReview !== false;

    normalized[key] = { value, needsReview };
  }

  return normalized;
}

function applyProductFieldsToForm(fields) {
  for (const key of PRODUCT_KEYS) {
    const input = productFieldInputs[key];
    const item = fields[key];
    const maxLength = Number(input.maxLength);
    let value = item.value;

    if (Number.isFinite(maxLength) && maxLength > 0 && value.length > maxLength) {
      value = value.slice(0, maxLength);
      item.value = value;
      item.needsReview = true;
    }

    input.value = value;
    productNeedsReview[key] = Boolean(item.needsReview) || !value;
    store.updateField('product', key, value);
  }
}

function finishRecognitionFlow() {
  recognitionBusy = false;
  promoBusy = false;
  setRecognitionButtonStage('idle');
  renderRecognitionAvailability();
  updateControlStates();
}

function handleRecognitionFailure(message, code) {
  markAvailabilityError(code, message);
  recognitionBusy = false;
  promoBusy = false;
  setRecognitionButtonStage('idle');
  renderRecognitionAvailability();
  updateControlStates();
  setPill(ui.recognitionStatus, '识别失败', 'error');
  showRecognitionNotice('error', '识别失败', message);
  showToast('识别失败', message, 'error');
}

async function requestProductRecognition() {
  const controller = new AbortController();
  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, RECOGNITION.clientTimeoutMs);

  let result;

  try {
    result = await recognizeProductImage(store.snapshot(), { signal: controller.signal });
  } catch (error) {
    console.error('识别操作出现异常：', error);
    result = {
      ok: false,
      aborted: false,
      code: 'UNEXPECTED_ERROR',
      message: '识别过程出现异常，请稍后重试。'
    };
  } finally {
    window.clearTimeout(timer);
  }

  if (result.aborted) {
    return timedOut
      ? { ok: false, code: 'RECOGNITION_TIMEOUT', message: '识别超时，请稍后重试。' }
      : { ok: false, code: 'RECOGNITION_CANCELLED', message: '识别已取消，请重试。' };
  }

  return result;
}

function buildRecognitionSuccessToast(stats, promoOutcome) {
  const reviewPart = stats.reviewCount > 0
    ? `其中 ${stats.reviewCount} 个需人工确认`
    : '当前没有需确认字段';

  if (promoOutcome === 'success') {
    if (stats.reviewCount > 0) {
      return {
        title: '识别完成，待人工确认',
        message: `已回填 ${stats.filledCount} 个字段，${reviewPart}；宣传初稿已生成。`,
        tone: 'warning'
      };
    }

    return {
      title: '识别完成',
      message: `已回填 ${stats.filledCount} 个字段，并已生成宣传初稿。`,
      tone: 'success'
    };
  }

  if (promoOutcome === 'failed') {
    return {
      title: '识别完成，初稿生成失败',
      message: `产品信息已回填，${reviewPart}；宣传初稿生成失败，可在“宣传内容”区域重试。`,
      tone: 'warning'
    };
  }

  if (promoOutcome === 'insufficient') {
    return {
      title: '识别完成，待人工确认',
      message: `已回填 ${stats.filledCount} 个字段，${reviewPart}；识别结果中没有足够的产品信息，暂未生成宣传初稿。`,
      tone: 'warning'
    };
  }

  if (stats.reviewCount > 0) {
    return {
      title: '识别完成，待人工确认',
      message: `已回填 ${stats.filledCount} 个字段，${reviewPart}；已保留手动编辑的宣传内容。`,
      tone: 'warning'
    };
  }

  return {
    title: '识别完成',
    message: `已回填 ${stats.filledCount} 个字段；已保留手动编辑的宣传内容。`,
    tone: 'success'
  };
}

async function handleRecognitionClick() {
  if (isBusy()) {
    return;
  }

  const currentImage = store.getState().image;

  if (currentImage.status !== 'ready' || !currentImage.file) {
    showRecognitionNotice('warning', '请先上传产品图片', '上传产品图片后，再点击“识别产品信息”。');
    showToast('识别产品信息', '请先上传产品图片后再识别。', 'warning');
    return;
  }

  recognitionBusy = true;
  setRecognitionButtonStage('recognize');
  updateControlStates();
  setPill(ui.recognitionStatus, '识别中…', 'pending');
  showRecognitionNotice('loading', '正在识别…', '正在调用 DeepSeek 多模态模型理解图片，请稍候。');

  let result;

  try {
    result = await requestProductRecognition();
  } catch (error) {
    result = {
      ok: false,
      aborted: false,
      code: 'UNEXPECTED_ERROR',
      message: error instanceof Error ? error.message : '识别过程出现异常，请稍后重试。'
    };
  }

  if (!result.ok) {
    handleRecognitionFailure(result.message || '识别失败，请稍后重试。', result.code);
    return;
  }

  let rawFields;

  try {
    rawFields = normalizeRecognitionFields(result.fields);
  } catch (error) {
    handleRecognitionFailure(
      error instanceof Error ? error.message : '识别服务返回的数据格式不完整，请重试。',
      'RECOGNITION_INVALID_RESULT'
    );
    return;
  }

  const recognizedAt = utcNowIso();
  const recognitionMeta = result.meta && typeof result.meta === 'object' ? cloneJson(result.meta) : {};

  originalRecognition = {
    fields: cloneJson(rawFields),
    meta: recognitionMeta,
    recognizedAt,
    imageId: store.getState().image.imageId || null
  };
  confirmedProduct = null;
  confirmedInvalidated = false;
  recognitionAvailable = true;
  recognitionAvailabilityMessage = '';

  if (recognitionMeta.provider || recognitionMeta.model) {
    recognitionServiceInfo = {
      provider: typeof recognitionMeta.provider === 'string' ? recognitionMeta.provider : '',
      model: typeof recognitionMeta.model === 'string' ? recognitionMeta.model : ''
    };
  }

  applyProductFieldsToForm(rawFields);
  renderProductState();
  scheduleProfileSave(0);

  let promoOutcome = 'skipped';

  try {
    if (promoOwnership === 'auto' || promoOwnership === 'empty') {
      const productFields = getProductFieldsFromForm();

      if (!hasAnyProductValue(productFields)) {
        promoOutcome = 'insufficient';
        showPromoNotice(
          'warning',
          '暂未生成宣传初稿',
          '识别结果中没有可用的产品信息，请先人工确认或填写产品信息，再点击“重新生成宣传初稿”。'
        );
        renderPromoState();
      } else {
        promoBusy = true;
        setRecognitionButtonStage('promo');
        updateControlStates();
        renderPromoState();

        const promoResult = await requestPromoDraft(cloneJson(productFields));

        promoBusy = false;
        promoOutcome = promoResult.ok ? 'success' : 'failed';
      }
    } else {
      showPromoNotice(
        'info',
        '已保留手动编辑的宣传内容',
        '检测到您修改过宣传字段，本次识别没有覆盖现有文案；如需按最新产品信息生成初稿，请点击“重新生成宣传初稿”。'
      );
      renderPromoState();
    }
  } catch (error) {
    console.error('识别后的宣传初稿阶段出现异常：', error);
    promoOutcome = 'failed';
    promoBusy = false;
    showPromoNotice(
      'error',
      '宣传初稿生成失败',
      error instanceof Error ? error.message : '宣传初稿生成出现异常，请稍后重试。'
    );
  }

  finishRecognitionFlow();
  renderProductState();
  renderPromoState();
  renderDataPanel();

  const fields = getProductFieldsFromForm();
  const stats = {
    filledCount: PRODUCT_KEYS.filter((key) => fields[key].value.trim()).length,
    reviewCount: PRODUCT_KEYS.filter((key) => productNeedsReview[key]).length
  };
  const toast = buildRecognitionSuccessToast(stats, promoOutcome);

  showToast(toast.title, toast.message, toast.tone);
}

/* --------------------------------------------------------------------------
   事件绑定与初始化
   -------------------------------------------------------------------------- */

function isFileDrag(event) {
  const types = event.dataTransfer?.types;

  return Boolean(types && Array.from(types).includes('Files'));
}

function bindUploadEvents() {
  ui.uploadTrigger.addEventListener('click', openImagePicker);
  ui.reuploadButton.addEventListener('click', openImagePicker);
  ui.removeImageButton.addEventListener('click', () => {
    void handleRemoveImageClick();
  });
  ui.sampleButton.addEventListener('click', () => {
    void loadSampleImage();
  });

  ui.imageInput.addEventListener('change', () => {
    if (isBusy()) {
      return;
    }

    const file = ui.imageInput.files?.[0];

    if (file) {
      acceptImageFile(file);
    }
  });

  ui.uploadArea.addEventListener('dragenter', (event) => {
    if (isBusy() || !isFileDrag(event)) {
      return;
    }

    event.preventDefault();
    dragDepth += 1;
    ui.uploadArea.classList.add('is-dragging');
  });

  ui.uploadArea.addEventListener('dragover', (event) => {
    if (isBusy() || !isFileDrag(event)) {
      return;
    }

    event.preventDefault();

    if (event.dataTransfer) {
      event.dataTransfer.dropEffect = 'copy';
    }
  });

  ui.uploadArea.addEventListener('dragleave', (event) => {
    if (isBusy() || !isFileDrag(event)) {
      return;
    }

    dragDepth = Math.max(0, dragDepth - 1);

    if (dragDepth === 0) {
      ui.uploadArea.classList.remove('is-dragging');
    }
  });

  ui.uploadArea.addEventListener('drop', (event) => {
    if (isBusy() || !isFileDrag(event)) {
      return;
    }

    event.preventDefault();
    dragDepth = 0;
    ui.uploadArea.classList.remove('is-dragging');

    const file = event.dataTransfer?.files?.[0];

    if (file) {
      acceptImageFile(file);
    }
  });
}

function bindFieldInputs() {
  for (const [group, fields] of Object.entries(FIELD_BINDINGS)) {
    for (const [field, elementId] of Object.entries(fields)) {
      const input = getElement(elementId);

      input.addEventListener('input', () => {
        if (group === 'product') {
          handleProductFieldInput(field, input);
        } else {
          handlePromoFieldInput(field, input);
        }
      });
    }
  }

  for (const key of PRODUCT_KEYS) {
    productReviewFlags[key].addEventListener('click', () => {
      handleReviewFlagClick(key);
    });
  }
}

async function handleActionClick(button) {
  if (button.disabled) {
    return;
  }

  const actionId = button.dataset.action;

  if (actionId === 'recognition') {
    await handleRecognitionClick();
    return;
  }

  if (actionId === 'poster') {
    await handlePosterGeneration({ mode: 'all' });
    return;
  }

  if (actionId === 'video') {
    await handleVideoGenerate();
    return;
  }
}

function bindActionEvents() {
  document.querySelectorAll('[data-action]').forEach((button) => {
    button.addEventListener('click', () => {
      void handleActionClick(button);
    });
  });

  ui.productForm.addEventListener('submit', (event) => {
    event.preventDefault();
  });
}

function bindPromoEvents() {
  ui.generatePromoButton.addEventListener('click', () => {
    void handleGeneratePromoClick();
  });
}

function bindPosterEvents() {
  for (const key of POSTER_STYLE_KEYS) {
    posterCards[key].regenerate.addEventListener('click', () => {
      void handlePosterGeneration({ mode: 'single', styleKey: key });
    });

    posterCards[key].download.addEventListener('click', () => {
      void handlePosterDownload(key);
    });

    posterCards[key].videoSource.addEventListener('click', () => {
      void handleVideoSelect(key);
    });
  }

  ui.posterTypesetButton.addEventListener('click', () => {
    void handlePosterTypeset();
  });
}

function bindVideoEvents() {
  ui.videoPrompt.addEventListener('input', handleVideoPromptInput);
  ui.videoGenerateButton.addEventListener('click', () => {
    void handleVideoGenerate();
  });
  ui.videoDownload.addEventListener('click', () => {
    void handleVideoDownload();
  });
  ui.resultVideo.addEventListener('error', () => {
    if (videoState.output?.url && ui.resultVideo.getAttribute('src')) {
      showToast(
        '视频播放失败',
        '视频文件可能不存在或格式暂不受支持，请尝试重新生成。',
        'error'
      );
    }
  });
}

function bindConfirmEvents() {
  ui.confirmProductButton.addEventListener('click', () => {
    void handleConfirmProductClick();
  });
}

function bindDataEvents() {
  ui.retrySaveButton.addEventListener('click', () => {
    void (async () => {
      if (isBusy()) {
        return;
      }

      try {
        await flushProfileSave();
        showToast('保存成功', '产品资料已保存到本机。', 'success');
      } catch (error) {
        showToast('保存失败', error instanceof Error ? error.message : '请稍后重试。', 'error');
      }
    })();
  });

  ui.dataPreviewDetails.addEventListener('toggle', () => {
    if (ui.dataPreviewDetails.open) {
      renderDataPreview();
    }
  });
}

function bindRecognitionAvailabilityEvents() {
  window.addEventListener('focus', () => {
    if (!isBusy()) {
      void refreshRecognitionAvailability();
    }
  });

  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && !isBusy()) {
      void refreshRecognitionAvailability();
    }
  });
}

async function initialize() {
  bindUploadEvents();
  bindFieldInputs();
  bindActionEvents();
  bindPromoEvents();
  bindPosterEvents();
  bindVideoEvents();
  bindConfirmEvents();
  bindDataEvents();
  bindRecognitionAvailabilityEvents();

  renderRecognitionAvailability();
  renderProductState();
  renderPromoState();
  renderPosterState();
  renderDataPanel();
  updateControlStates();

  try {
    try {
      await hydrateWorkspace();
    } catch (error) {
      console.error('读取本机产品资料失败：', error);
      showToast(
        '读取本机产品资料失败',
        error instanceof Error ? error.message : '当前继续使用空白工作台。',
        'error'
      );
    }

    try {
      await hydratePosterState();
    } catch (error) {
      console.error('读取本机海报状态失败：', error);
      showToast(
        '读取本机海报状态失败',
        error instanceof Error ? error.message : '海报状态暂时不可用，仍可尝试生成海报。',
        'error'
      );
    }

    try {
      await hydrateVideoState();
    } catch (error) {
      console.error('读取本机视频状态失败：', error);
      showToast(
        '读取本机视频状态失败',
        error instanceof Error ? error.message : '视频状态暂时不可用，仍可编辑产品与海报。',
        'error'
      );
    }
  } finally {
    profileHydrating = false;
    if (!profileLoaded) {
      profileSavedAt = null;
      saveStatus = 'idle';
      saveDirty = false;
    }

    renderProductState();
    renderPromoState();
    renderPosterState();
    renderVideoState();
    renderDataPanel();
    updateControlStates();
    void refreshRecognitionAvailability();
  }
}

void initialize();
