import { IMAGE_LIMITS } from '../config.js';

const FORMAT_LABELS = Object.freeze({
  'image/jpeg': 'JPG',
  'image/png': 'PNG',
  'image/webp': 'WebP'
});

export function getFileExtension(fileName) {
  const name = String(fileName || '');
  const dotIndex = name.lastIndexOf('.');
  return dotIndex >= 0 ? name.slice(dotIndex).toLowerCase() : '';
}

/**
 * 校验用户选择或拖入的图片文件。
 * 仅做本地格式、大小校验；是否可解码由界面在读取预览时验证。
 *
 * @param {File | null | undefined} file
 * @returns {{ ok: true } | { ok: false, message: string }}
 */
export function validateImageFile(file) {
  if (!file || typeof file.size !== 'number' || file.size <= 0) {
    return { ok: false, message: '未选择有效的图片文件，请重新选择。' };
  }

  const type = String(file.type || '').toLowerCase();
  const extension = getFileExtension(file.name);
  const typeAllowed = IMAGE_LIMITS.types.includes(type);
  const extensionAllowed = IMAGE_LIMITS.extensions.includes(extension);
  const formatAllowed = type ? typeAllowed : extensionAllowed;

  if (!formatAllowed) {
    return { ok: false, message: '仅支持 JPG、PNG 或 WebP 格式的图片。' };
  }

  if (file.size > IMAGE_LIMITS.maxBytes) {
    return {
      ok: false,
      message: `图片大小不能超过 ${formatFileSize(IMAGE_LIMITS.maxBytes)}，请压缩后重新上传。`
    };
  }

  return { ok: true };
}

export function formatFileSize(bytes) {
  if (!Number.isFinite(bytes) || bytes < 0) {
    return '0 B';
  }

  if (bytes < 1024) {
    return `${bytes} B`;
  }

  if (bytes < 1024 * 1024) {
    return `${Math.round(bytes / 1024)} KB`;
  }

  return `${(bytes / (1024 * 1024)).toFixed(1).replace(/\.0$/, '')} MB`;
}

export function getImageFormatLabel(file) {
  const type = String(file?.type || '').toLowerCase();
  const labelFromType = FORMAT_LABELS[type];

  if (labelFromType) {
    return labelFromType;
  }

  const labelFromExtension = getFileExtension(file?.name).replace('.', '').toUpperCase();
  return labelFromExtension || '图片';
}
