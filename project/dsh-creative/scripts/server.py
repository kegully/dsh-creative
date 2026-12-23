#!/usr/bin/env python3
"""AI创意坊——多模态内容生成工作台的本地开发服务器。

接口、持久化与本地服务使用 Python 标准库；海报文字排版与视频首帧适配
使用项目 requirements.txt 中声明的 Pillow。默认只监听本机 127.0.0.1。

识别与初稿流程：
  browser -> POST /api/recognize / api/promo-draft -> 本文件
          -> DSH 识别桥接插件 -> DSH 当前默认 DeepSeek 多模态模型

海报流程：
  browser -> POST /api/posters/generate -> 本文件
          -> POST https://api.siliconflow.cn/v1/images/generations
          -> 下载生成的图片并保存为 .runtime/posters/<style>-base.<ext>

产品资料通过 /api/product-profile 保存在本机 .runtime/product-profile.json；
原始识别结果、当前产品资料、已确认产品信息与统一产品数据分别存放。

海报状态保存在 .runtime/posters/state.json；每款保留 base_image 与 poster_image。
视频状态保存在 .runtime/video/state.json；真实生成的视频下载到 outputs/videos。
API Key 只从环境变量或项目根目录 .env 读取，不写入前端或日志。

DSH 桥接插件会把本机识别路由、随机访问令牌写入 .runtime/dsh-bridge.json。
本服务器每次请求都会重新读取发现文件，因此 DSH 重启或更换端口后不需要重启本服务。
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import os
import posixpath
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent

if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from paths import DATA_ROOT, STATIC_ROOT  # noqa: E402 - 共享路径与首次使用准备

# ROOT 指用户数据目录（AI-Creative\\data）；静态网页资源仍从组合包安装目录提供。
ROOT = DATA_ROOT

import workbench_service  # noqa: E402 - 共用服务入口，需在 ROOT 确定后导入

RUNTIME_DIR = ROOT / ".runtime"
APP_VERSION = "0.6.0"
PRODUCT_PROFILE_FILE = RUNTIME_DIR / "product-profile.json"
PRODUCT_IMAGE_FILE = RUNTIME_DIR / "product-image.bin"
PROFILE_LOCK = threading.Lock()
PROFILE_VERSION = 1

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_RECOGNITION_BODY_BYTES = 16 * 1024 * 1024
MAX_PROFILE_BODY_BYTES = 256 * 1024
RECOGNITION_TIMEOUT_SECONDS = 150.0
BRIDGE_HEALTH_TIMEOUT_SECONDS = 2.5

SILICONFLOW_IMAGES_URL = "https://api.siliconflow.cn/v1/images/generations"
SILICONFLOW_MODEL = "Kwai-Kolors/Kolors"
SILICONFLOW_IMAGE_SIZE = "960x1280"
SILICONFLOW_NUM_INFERENCE_STEPS = 30
SILICONFLOW_GUIDANCE_SCALE = 9.0
SILICONFLOW_MAX_PER_MINUTE = 2
SILICONFLOW_MAX_PER_DAY = 400
SILICONFLOW_REQUEST_TIMEOUT_SECONDS = 180.0
SILICONFLOW_DOWNLOAD_TIMEOUT_SECONDS = 60.0
SILICONFLOW_MAX_DOWNLOAD_BYTES = 30 * 1024 * 1024
SILICONFLOW_RATE_FILE = RUNTIME_DIR / "siliconflow-rate.json"
POSTER_STATE_DIR = RUNTIME_DIR / "posters"
POSTER_STATE_FILE = POSTER_STATE_DIR / "state.json"
VIDEO_STATE_DIR = RUNTIME_DIR / "video"
VIDEO_STATE_FILE = VIDEO_STATE_DIR / "state.json"
VIDEO_REFERENCE_DIR = VIDEO_STATE_DIR / "references"
OUTPUT_VIDEO_DIR = ROOT / "outputs" / "videos"
POSTER_GENERATION_LOCK = threading.Lock()
POSTER_STATE_LOCK = threading.Lock()
SILICONFLOW_RATE_LOCK = threading.Lock()
VIDEO_STATE_LOCK = threading.Lock()
VIDEO_SUBMIT_LOCK = threading.Lock()
VIDEO_POLLER_LOCK = threading.Lock()
VIDEO_POLLERS: dict[str, threading.Thread] = {}
BEIJING_TIMEZONE = timezone(timedelta(hours=8))

SILICONFLOW_VIDEO_SUBMIT_URL = "https://api.siliconflow.cn/v1/video/submit"
SILICONFLOW_VIDEO_STATUS_URL = "https://api.siliconflow.cn/v1/video/status"
SILICONFLOW_VIDEO_MODEL = "MiniMaxAI/MiniMax-H3"
SILICONFLOW_VIDEO_DURATION = 5
SILICONFLOW_VIDEO_RESOLUTION = "480p"
SILICONFLOW_VIDEO_RATIO = "9:16"
SILICONFLOW_VIDEO_POLL_INTERVAL_SECONDS = 5.0
SILICONFLOW_VIDEO_POLL_TIMEOUT_SECONDS = 30 * 60.0
SILICONFLOW_VIDEO_STATUS_MAX_ERRORS = 5
SILICONFLOW_VIDEO_SUBMIT_TIMEOUT_SECONDS = 120.0
SILICONFLOW_VIDEO_STATUS_TIMEOUT_SECONDS = 30.0
SILICONFLOW_VIDEO_DOWNLOAD_TIMEOUT_SECONDS = 180.0
SILICONFLOW_VIDEO_MAX_DOWNLOAD_BYTES = 256 * 1024 * 1024
VIDEO_PROMPT_MAX_LENGTH = 2000
VIDEO_PRODUCT_FIELD_KEYS = (
    "name",
    "category",
    "appearance",
    "colors",
    "culture",
    "sellingPoints",
)

POSTER_STYLE_ORDER = ("guofeng", "youth", "minimal")
POSTER_STYLES = {
    "guofeng": {
        "name": "国风典雅",
        "chip": "传统国风",
        "description": "传统纹样与留白，适合礼赠与收藏",
        "style_line": "国风典雅，宋代茶室静物摄影，东方美学，温润含蓄，有收藏感。Song-dynasty Chinese tea room still life, elegant, warm window light.",
        "background": "宋代风格茶室：深色木格栅窗、淡墨山水屏风、米色宣纸墙、深胡桃木茶台。不要沿用参考图的浅色墙面和原木桩。",
        "placement": "产品居中偏下，占画面约 30%，完整呈现，周围保留茶室空间。",
        "decorations": "左侧一枝白梅插入青瓷小瓶，右侧一把半合折扇、暗红印章，台面少量散茶；装饰位于背景层，不遮挡产品。",
        "lighting": "柔和暖光从左上方木窗照入，温润轮廓光，低对比，暖金与墨绿色调，胶片质感。",
        "negative_extra": "现代霓虹灯, 赛博朋克, 塑料质感, 涂鸦, 极端高饱和撞色, 潮流贴纸, 极简白棚, 空白背景",
    },
    "youth": {
        "name": "年轻潮流",
        "chip": "活力现代",
        "description": "高饱和配色与几何装饰，适合年轻社交传播",
        "style_line": "年轻潮流，neo-pop 撞色摄影棚海报，活力、现代、高饱和。Neo-pop color-block studio, vibrant youth culture, bold editorial.",
        "background": "珊瑚橙与青蓝大色块拼接的几何摄影棚背景，棋盘格地台，透明亚克力台阶。必须彻底替换参考图背景，不要木桌、木桩、浅色墙面或枯枝。",
        "placement": "产品偏右下，约占画面 50%，斜向动感构图，产品本身完整、稳固。",
        "decorations": "漂浮透明气泡、铬银色小球、几何纸片与黄蓝纸屑，位于画面边缘，不遮挡产品。",
        "lighting": "硬朗彩色逆光从右下方打来，青色与橙色轮廓光，清晰投影，高光明快。",
        "negative_extra": "木桌, 木桩, 原木底座, 米色墙面, 浅灰背景, 枯枝, 花枝, 古典家具, 水墨画, 低饱和, 昏暗, 做旧, 传统书法",
    },
    "minimal": {
        "name": "极简高级",
        "chip": "克制留白",
        "description": "大面积留白与柔光，突出产品质感",
        "style_line": "极简高级，现代静物摄影，克制、纯净，强调材质与留白。Minimalist editorial still life, refined, lots of negative space.",
        "background": "浅暖灰与米白无缝背景，极简圆拱阴影，低矮浅色石材圆台。必须替换原图背景，不要木桌、木桩、枯枝或额外道具。",
        "placement": "产品端正居中偏下，约占画面 36%，四周大面积留白，柔和倒影。",
        "decorations": "无花枝、无字画、无折扇，只保留一条极细金属线在背景边缘。",
        "lighting": "大面积柔光自右上方漫射，干净浅灰投影，中性偏暖。",
        "negative_extra": "木桌, 木桩, 枯枝, 花枝, 多余道具, 复杂花纹背景, 鲜艳撞色, 拥挤构图, 强烈霓虹光",
    },
}
POSTER_SHARED_NEGATIVE = (
    "文字, 汉字, 字母, 数字, 品牌标志, logo, 价格标签, 包装文字, 海报标题, 排版, 边框, "
    "低质量, 模糊, 过曝, 欠曝, 变形, 扭曲, 产品比例失调, 多余产品, 重复主体, 产品残缺, 不完整产品, "
    "产品材质改变, 产品颜色改变, 产品纹样改变, 产品器型改变, 产品变成其他器物, 产品被替换"
)

ACCEPTED_IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
RECOGNITION_FIELD_KEYS = (
    "name",
    "category",
    "appearance",
    "colors",
    "culture",
    "sellingPoints",
)
PRODUCT_FIELD_LIMITS = {
    "name": 40,
    "category": 30,
    "appearance": 200,
    "colors": 40,
    "culture": 80,
    "sellingPoints": 160,
}
PROMO_FIELD_KEYS = ("title", "slogan", "audience", "extra")
PROMO_FIELD_LIMITS = {
    "title": 40,
    "slogan": 100,
    "audience": 60,
    "extra": 200,
}

BRIDGE_MISSING_MESSAGE = (
    "识别服务尚未连接。请确认 DSH 正在运行，并已安装并启用“AI创意坊识别桥接”插件。"
)
BRIDGE_UNREACHABLE_MESSAGE = (
    "无法连接本机 DSH 识别服务。请确认 DSH 正在运行，并已启用“AI创意坊识别桥接”插件。"
)
BRIDGE_UNAUTHORIZED_MESSAGE = (
    "识别桥接凭据已失效，请重启 DSH 或重新加载“AI创意坊识别桥接”插件后重试。"
)

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' blob: data:; "
    "media-src 'self' blob:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


class ApiError(Exception):
    """带 HTTP 状态码与稳定错误码的接口错误。"""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        provider_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status = int(status)
        self.code = code
        self.message = message
        self.provider_status = provider_status


# ---------------------------------------------------------------------------
# DSH 识别桥接：发现、请求与校验
# ---------------------------------------------------------------------------


def _default_data_bridge_discovery_path() -> Path:
    configured_data = os.environ.get("AI_CREATIVE_DATA_DIR", "").strip()
    if configured_data:
        return Path(configured_data).expanduser() / ".runtime" / "dsh-bridge.json"

    home_override = os.environ.get("AI_CREATIVE_HOME", "").strip()
    if home_override:
        ai_home = Path(home_override).expanduser()
    else:
        try:
            home = Path.home()
        except RuntimeError:
            raw = os.environ.get("USERPROFILE") or os.environ.get("HOME") or os.path.expanduser("~")
            home = Path(raw)
        ai_home = home.expanduser() / "AI-Creative"

    return ai_home / "data" / ".runtime" / "dsh-bridge.json"


def _bridge_discovery_path() -> Path:
    configured = os.environ.get("AI_CREATIVE_BRIDGE_FILE", "").strip()
    if configured:
        return Path(configured).expanduser()
    primary = ROOT / ".runtime" / "dsh-bridge.json"
    if primary.is_file():
        return primary
    fallback = _default_data_bridge_discovery_path()
    if fallback.is_file():
        return fallback
    return primary


def _is_loopback_host(hostname: str | None) -> bool:
    if not hostname:
        return False
    host = hostname.lower().strip("[]")
    return host in {"127.0.0.1", "localhost", "::1"} or host.startswith("127.")


def _is_usable_bridge_base_url(value: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError:
        return False

    return (
        parsed.scheme in {"http", "https"}
        and bool(parsed.netloc)
        and parsed.username is None
        and parsed.password is None
        and _is_loopback_host(parsed.hostname)
    )


def _load_bridge_config() -> tuple[str, str] | None:
    """读取本机 DSH 识别桥接的 base URL 与访问令牌。

    优先使用环境变量 AI_CREATIVE_BRIDGE_URL / AI_CREATIVE_BRIDGE_TOKEN；
    两者未同时提供时，读取工作区 .runtime/dsh-bridge.json（每次请求重新读取）。
    """
    env_url = os.environ.get("AI_CREATIVE_BRIDGE_URL", "").strip()
    env_token = os.environ.get("AI_CREATIVE_BRIDGE_TOKEN", "").strip()

    if env_url and env_token and _is_usable_bridge_base_url(env_url):
        return env_url.rstrip("/"), env_token

    discovery_path = _bridge_discovery_path()

    try:
        discovery = json.loads(discovery_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None

    if not isinstance(discovery, dict):
        return None

    base_url = discovery.get("baseUrl")
    token = discovery.get("token")

    if (
        isinstance(base_url, str)
        and isinstance(token, str)
        and token
        and _is_usable_bridge_base_url(base_url)
    ):
        return base_url.rstrip("/"), token

    return None


def _timeout_from_reason(reason: object) -> bool:
    return isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower()


def _bridge_json_request(endpoint: str, payload: dict | None, timeout: float) -> tuple[int, dict]:
    """请求 DSH 桥接路由并返回 (HTTP 状态码, JSON 对象)。"""
    config = _load_bridge_config()

    if config is None:
        raise ApiError(503, "RECOGNITION_UNAVAILABLE", BRIDGE_MISSING_MESSAGE)

    base_url, token = config
    url = f"{base_url}/{endpoint.lstrip('/')}"
    headers = {
        "Accept": "application/json",
        "X-AI-Creative-Token": token,
    }
    body = None
    method = "GET"

    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"

    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    try:
        with opener.open(request, timeout=timeout) as response:
            status = response.status
            raw_body = response.read()
    except urllib.error.HTTPError as error:
        status = error.code
        try:
            raw_body = error.read()
        except Exception:  # noqa: BLE001 - 读取桥接错误体失败时继续给出统一错误
            raw_body = b""
    except (TimeoutError, socket.timeout):
        if payload is not None:
            raise ApiError(504, "RECOGNITION_TIMEOUT", "识别服务响应超时，请稍后重试。") from None
        raise ApiError(504, "RECOGNITION_STATUS_TIMEOUT", "检查识别服务超时，请稍后重试。") from None
    except urllib.error.URLError as error:
        if _timeout_from_reason(error.reason):
            if payload is not None:
                raise ApiError(504, "RECOGNITION_TIMEOUT", "识别服务响应超时，请稍后重试。") from None
            raise ApiError(504, "RECOGNITION_STATUS_TIMEOUT", "检查识别服务超时，请稍后重试。") from None
        raise ApiError(503, "RECOGNITION_UNAVAILABLE", BRIDGE_UNREACHABLE_MESSAGE) from None
    except OSError:
        raise ApiError(503, "RECOGNITION_UNAVAILABLE", BRIDGE_UNREACHABLE_MESSAGE) from None

    parsed = None

    if raw_body:
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed = None

    if status in {401, 403}:
        raise ApiError(503, "RECOGNITION_BRIDGE_UNAUTHORIZED", BRIDGE_UNAUTHORIZED_MESSAGE)

    if not isinstance(parsed, dict):
        if status >= 400:
            raise ApiError(502, "RECOGNITION_BAD_RESPONSE", f"识别服务返回了无法解析的响应（HTTP {status}）。")
        raise ApiError(502, "RECOGNITION_BAD_RESPONSE", "识别服务返回了无法解析的响应。")

    return status, parsed


def _normalize_recognition_fields(raw_fields: object) -> dict:
    if not isinstance(raw_fields, dict):
        raise ApiError(502, "RECOGNITION_BAD_RESPONSE", "识别服务返回的字段格式不符合约定。")

    normalized = {}

    for key in RECOGNITION_FIELD_KEYS:
        item = raw_fields.get(key)

        if not isinstance(item, dict):
            raise ApiError(502, "RECOGNITION_BAD_RESPONSE", "识别服务返回的字段格式不符合约定。")

        value = item.get("value")
        needs_review = item.get("needsReview")

        if not isinstance(value, str) or not isinstance(needs_review, bool):
            raise ApiError(502, "RECOGNITION_BAD_RESPONSE", "识别服务返回的字段格式不符合约定。")

        value = value.strip()
        normalized[key] = {
            "value": value,
            "needsReview": needs_review or not value,
        }

    return normalized


def _request_recognition(image: dict) -> dict:
    payload = {
        "image": {
            "base64": base64.b64encode(image["bytes"]).decode("ascii"),
            "mediaType": image["mediaType"],
            "fileName": image["fileName"],
        }
    }
    status, data = _bridge_json_request("recognize", payload, RECOGNITION_TIMEOUT_SECONDS)

    if status >= 400 or data.get("ok") is not True:
        error = data.get("error") if isinstance(data.get("error"), dict) else {}
        code = str(error.get("code") or "RECOGNITION_FAILED")
        message = str(error.get("message") or "识别失败，请稍后重试。")
        status = status if 400 <= status <= 599 else 502
        raise ApiError(status, code, message)

    fields = _normalize_recognition_fields(data.get("fields"))
    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}

    return {"ok": True, "fields": fields, "meta": meta}


def _normalize_promo_fields(raw_fields: object) -> dict:
    if not isinstance(raw_fields, dict):
        raise ApiError(502, "PROMO_BAD_RESPONSE", "宣传初稿服务返回的字段格式不符合约定。")

    normalized = {}

    for key in PROMO_FIELD_KEYS:
        value = raw_fields.get(key)

        if not isinstance(value, str):
            raise ApiError(502, "PROMO_BAD_RESPONSE", "宣传初稿服务返回的字段格式不符合约定。")

        value = " ".join(value.split()).strip()

        if not value:
            raise ApiError(502, "PROMO_BAD_RESPONSE", "宣传初稿服务返回了空字段，请重试。")

        normalized[key] = value[: PROMO_FIELD_LIMITS[key]]

    return normalized


def _request_promo_draft(product: dict) -> dict:
    status, data = _bridge_json_request("promo-draft", {"product": product}, RECOGNITION_TIMEOUT_SECONDS)

    if status >= 400 or data.get("ok") is not True:
        error = data.get("error") if isinstance(data.get("error"), dict) else {}
        code = str(error.get("code") or "PROMO_DRAFT_FAILED")
        message = str(error.get("message") or "宣传初稿生成失败，请稍后重试。")
        status = status if 400 <= status <= 599 else 502
        raise ApiError(status, code, message)

    fields = _normalize_promo_fields(data.get("fields"))
    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}

    return {"ok": True, "fields": fields, "meta": meta}


def _recognition_status() -> dict:
    try:
        status, data = _bridge_json_request("health", None, BRIDGE_HEALTH_TIMEOUT_SECONDS)
    except ApiError as error:
        return {
            "ok": True,
            "connected": False,
            "code": error.code,
            "message": error.message,
        }

    if status == 200 and data.get("ok") is True:
        return {
            "ok": True,
            "connected": True,
            "provider": data.get("provider"),
            "model": data.get("model"),
            "pluginVersion": data.get("pluginVersion"),
        }

    error = data.get("error") if isinstance(data.get("error"), dict) else {}
    return {
        "ok": True,
        "connected": False,
        "code": str(error.get("code") or "RECOGNITION_UNAVAILABLE"),
        "message": str(error.get("message") or "识别服务返回异常，请检查 DSH 与识别桥接插件。"),
    }


def _detect_image_media_type(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _sanitize_file_name(value: object) -> str:
    if not isinstance(value, str):
        return "product-image"

    base_name = value.replace("\\", "/").split("/")[-1].strip()
    cleaned = "".join(character for character in base_name if character >= " ")
    return cleaned[:120] or "product-image"


def _validate_image_payload(payload: object) -> dict:
    if not isinstance(payload, dict):
        raise ApiError(400, "INVALID_REQUEST", "请求体必须是 JSON 对象。")

    image = payload.get("image")

    if not isinstance(image, dict):
        raise ApiError(400, "INVALID_REQUEST", "请求缺少图片数据。")

    media_type = image.get("mediaType")
    media_type = media_type.lower() if isinstance(media_type, str) else ""

    if media_type not in ACCEPTED_IMAGE_TYPES:
        raise ApiError(415, "UNSUPPORTED_IMAGE_TYPE", "仅支持 JPG、PNG 或 WebP 格式的图片。")

    raw_base64 = image.get("base64")

    if not isinstance(raw_base64, str):
        raise ApiError(400, "INVALID_REQUEST", "请求缺少图片数据。")

    raw_base64 = raw_base64.strip()

    if raw_base64.startswith("data:"):
        header, separator, encoded = raw_base64.partition(",")
        if not separator or ";base64" not in header.lower():
            raise ApiError(400, "INVALID_IMAGE_DATA", "图片数据不是有效的 Base64 编码。")
        raw_base64 = encoded

    compact_base64 = "".join(raw_base64.split())

    if not compact_base64:
        raise ApiError(400, "INVALID_REQUEST", "请求缺少图片数据。")

    if len(compact_base64) > ((MAX_IMAGE_BYTES + 2) // 3) * 4 + 4:
        raise ApiError(413, "IMAGE_TOO_LARGE", "图片大小不能超过 10 MB。")

    try:
        image_bytes = base64.b64decode(compact_base64, validate=True)
    except (binascii.Error, ValueError):
        raise ApiError(400, "INVALID_IMAGE_DATA", "图片数据不是有效的 Base64 编码。") from None

    if not image_bytes:
        raise ApiError(400, "INVALID_IMAGE_DATA", "图片内容为空。")

    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise ApiError(413, "IMAGE_TOO_LARGE", "图片大小不能超过 10 MB。")

    detected_type = _detect_image_media_type(image_bytes)

    if detected_type is None:
        raise ApiError(400, "INVALID_IMAGE_DATA", "图片内容无法识别，请选择有效的 JPG、PNG 或 WebP 图片。")

    if detected_type != media_type:
        raise ApiError(400, "IMAGE_TYPE_MISMATCH", "图片内容与声明的格式不一致，请重新选择图片。")

    return {
        "bytes": image_bytes,
        "mediaType": detected_type,
        "fileName": _sanitize_file_name(image.get("fileName")),
    }


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _empty_product_fields() -> dict:
    return {key: {"value": "", "needsReview": False} for key in RECOGNITION_FIELD_KEYS}


def _empty_promo_fields() -> dict:
    return {key: "" for key in PROMO_FIELD_KEYS}


def _empty_profile() -> dict:
    return {
        "version": PROFILE_VERSION,
        "revision": 0,
        "updatedAt": None,
        "image": None,
        "originalRecognition": None,
        "currentProduct": _empty_product_fields(),
        "currentPromo": _empty_promo_fields(),
        "promoDraft": None,
        "promoOwnership": "empty",
        "confirmedProduct": None,
        "unified": None,
    }


def _normalize_profile_product_fields(raw: object, *, confirmed: bool) -> dict:
    if not isinstance(raw, dict):
        raise ApiError(400, "INVALID_PROFILE", "产品信息格式无效。")

    if set(raw.keys()) != set(RECOGNITION_FIELD_KEYS):
        raise ApiError(400, "INVALID_PROFILE", "产品信息必须且只能包含六个产品字段。")

    normalized = {}

    for key in RECOGNITION_FIELD_KEYS:
        item = raw.get(key)

        if not isinstance(item, dict):
            raise ApiError(400, "INVALID_PROFILE", f"产品字段 {key} 格式无效。")

        value = item.get("value")
        needs_review = item.get("needsReview")

        if not isinstance(value, str) or not isinstance(needs_review, bool):
            raise ApiError(400, "INVALID_PROFILE", f"产品字段 {key} 必须包含字符串 value 与布尔 needsReview。")

        value = value.strip()

        if len(value) > PRODUCT_FIELD_LIMITS[key]:
            raise ApiError(400, "INVALID_PROFILE", f"产品字段 {key} 超过最大长度 {PRODUCT_FIELD_LIMITS[key]}。")

        if confirmed:
            if not value:
                raise ApiError(400, "INVALID_PROFILE", "确认后的产品信息不能包含空字段。")
            if needs_review:
                raise ApiError(400, "INVALID_PROFILE", "确认后的产品信息不能包含“需确认”字段。")
            needs_review = False

        normalized[key] = {"value": value, "needsReview": needs_review}

    return normalized


def _normalize_profile_promo_fields(raw: object, *, for_draft: bool = False) -> dict:
    if not isinstance(raw, dict):
        raise ApiError(400, "INVALID_PROFILE", "宣传内容格式无效。")

    if set(raw.keys()) != set(PROMO_FIELD_KEYS):
        raise ApiError(400, "INVALID_PROFILE", "宣传内容必须且只能包含四个字段。")

    normalized = {}

    for key in PROMO_FIELD_KEYS:
        value = raw.get(key)

        if not isinstance(value, str):
            raise ApiError(400, "INVALID_PROFILE", f"宣传字段 {key} 必须是字符串。")

        value = " ".join(value.split()).strip()

        if for_draft and not value:
            raise ApiError(400, "INVALID_PROFILE", "宣传初稿字段不能为空。")

        if len(value) > PROMO_FIELD_LIMITS[key]:
            raise ApiError(400, "INVALID_PROFILE", f"宣传字段 {key} 超过最大长度 {PROMO_FIELD_LIMITS[key]}。")

        normalized[key] = value

    return normalized


def _normalize_original_recognition(raw: object) -> dict | None:
    if raw is None:
        return None

    if not isinstance(raw, dict):
        raise ApiError(400, "INVALID_PROFILE", "原始识别结果格式无效。")

    allowed = {"fields", "meta", "recognizedAt", "imageId"}

    if set(raw.keys()) - allowed:
        raise ApiError(400, "INVALID_PROFILE", "原始识别结果包含未知字段。")

    fields = _normalize_profile_product_fields(raw.get("fields"), confirmed=False)
    meta = raw.get("meta", {})

    if not isinstance(meta, dict):
        raise ApiError(400, "INVALID_PROFILE", "原始识别结果的 meta 必须是对象。")

    recognized_at = raw.get("recognizedAt")

    if not isinstance(recognized_at, str) or not recognized_at.strip():
        recognized_at = _utc_now_iso()

    image_id = raw.get("imageId")

    if image_id is not None and not isinstance(image_id, str):
        raise ApiError(400, "INVALID_PROFILE", "原始识别结果的 imageId 格式无效。")

    return {
        "fields": fields,
        "meta": meta,
        "recognizedAt": recognized_at,
        "imageId": image_id,
    }


def _normalize_promo_draft_record(raw: object) -> dict | None:
    if raw is None:
        return None

    if not isinstance(raw, dict):
        raise ApiError(400, "INVALID_PROFILE", "宣传初稿记录格式无效。")

    allowed = {"fields", "meta", "generatedAt"}

    if set(raw.keys()) - allowed:
        raise ApiError(400, "INVALID_PROFILE", "宣传初稿记录包含未知字段。")

    fields = _normalize_profile_promo_fields(raw.get("fields"), for_draft=True)
    meta = raw.get("meta", {})

    if not isinstance(meta, dict):
        raise ApiError(400, "INVALID_PROFILE", "宣传初稿记录的 meta 必须是对象。")

    generated_at = raw.get("generatedAt")

    if not isinstance(generated_at, str) or not generated_at.strip():
        generated_at = _utc_now_iso()

    return {"fields": fields, "meta": meta, "generatedAt": generated_at}


def _normalize_confirmed_product(raw: object, current_image: dict | None) -> dict | None:
    if raw is None:
        return None

    if not isinstance(raw, dict):
        raise ApiError(400, "INVALID_PROFILE", "已确认产品信息格式无效。")

    allowed = {"fields", "confirmedAt", "imageId"}

    if set(raw.keys()) - allowed:
        raise ApiError(400, "INVALID_PROFILE", "已确认产品信息包含未知字段。")

    fields = _normalize_profile_product_fields(raw.get("fields"), confirmed=True)
    confirmed_at = raw.get("confirmedAt")

    if not isinstance(confirmed_at, str) or not confirmed_at.strip():
        confirmed_at = _utc_now_iso()

    current_image_id = current_image.get("id") if isinstance(current_image, dict) else None
    image_id = raw.get("imageId")

    if image_id is None:
        image_id = current_image_id

    if image_id is not None and not isinstance(image_id, str):
        raise ApiError(400, "INVALID_PROFILE", "已确认产品信息的 imageId 格式无效。")

    if image_id != current_image_id:
        raise ApiError(409, "PROFILE_CONFLICT", "产品确认所对应的图片与当前图片不一致，请重新确认产品信息。")

    return {
        "fields": fields,
        "confirmedAt": confirmed_at,
        "imageId": image_id,
    }


def _build_unified(confirmed: dict | None, current_promo: dict, image: dict | None, original: dict | None, now: str) -> dict | None:
    if confirmed is None:
        return None

    recognition_source = None

    if original is not None:
        meta = original.get("meta") if isinstance(original.get("meta"), dict) else {}
        recognition_source = {
            "provider": meta.get("provider"),
            "model": meta.get("model"),
            "recognizedAt": original.get("recognizedAt"),
        }

    image_summary = None

    if isinstance(image, dict):
        image_summary = {
            key: image.get(key)
            for key in ("id", "name", "mediaType", "width", "height", "bytes", "url")
        }

    return {
        "version": PROFILE_VERSION,
        "product": {key: confirmed["fields"][key]["value"] for key in RECOGNITION_FIELD_KEYS},
        "promo": {key: current_promo[key] for key in PROMO_FIELD_KEYS},
        "image": image_summary,
        "source": {
            "recognition": recognition_source,
            "confirmedAt": confirmed["confirmedAt"],
        },
        "generatedAt": now,
    }


def _load_profile_unlocked() -> dict:
    fallback = _empty_profile()

    try:
        raw = PRODUCT_PROFILE_FILE.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):
        return fallback

    if not isinstance(data, dict):
        return fallback

    return {**fallback, **data}


def _write_profile_unlocked(profile: dict) -> None:
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    temporary = PRODUCT_PROFILE_FILE.with_name(f"{PRODUCT_PROFILE_FILE.name}.{os.getpid()}.tmp")

    try:
        temporary.write_text(json.dumps(profile, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, PRODUCT_PROFILE_FILE)
    except OSError as error:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise ApiError(500, "PROFILE_IO_ERROR", f"保存产品资料失败：{error}") from None

    try:
        os.chmod(PRODUCT_PROFILE_FILE, 0o600)
    except OSError:
        pass


def _normalize_profile_update(payload: object, current_profile: dict, now: str) -> dict:
    if not isinstance(payload, dict):
        raise ApiError(400, "INVALID_PROFILE", "请求体必须是 JSON 对象。")

    required = {
        "originalRecognition",
        "currentProduct",
        "currentPromo",
        "promoDraft",
        "promoOwnership",
        "confirmedProduct",
    }
    missing = required - set(payload.keys())
    extra = set(payload.keys()) - required

    if missing:
        raise ApiError(400, "INVALID_PROFILE", "请求缺少产品资料字段：" + "、".join(sorted(missing)))
    if extra:
        raise ApiError(400, "INVALID_PROFILE", "请求包含未知产品资料字段：" + "、".join(sorted(extra)))

    original = _normalize_original_recognition(payload.get("originalRecognition"))
    current_product = _normalize_profile_product_fields(payload.get("currentProduct"), confirmed=False)
    current_promo = _normalize_profile_promo_fields(payload.get("currentPromo"))
    promo_draft = _normalize_promo_draft_record(payload.get("promoDraft"))
    ownership = payload.get("promoOwnership")

    if ownership not in {"empty", "auto", "user"}:
        raise ApiError(400, "INVALID_PROFILE", "promoOwnership 必须是 empty、auto 或 user。")

    if not any(current_promo.values()):
        ownership = "empty"
    elif ownership == "empty":
        ownership = "user"

    current_image = current_profile.get("image") if isinstance(current_profile.get("image"), dict) else None
    confirmed = _normalize_confirmed_product(payload.get("confirmedProduct"), current_image)

    if confirmed is not None:
        for key in RECOGNITION_FIELD_KEYS:
            if (
                current_product[key]["needsReview"]
                or current_product[key]["value"] != confirmed["fields"][key]["value"]
            ):
                raise ApiError(
                    409,
                    "PROFILE_CONFLICT",
                    "当前产品信息与已确认版本不一致，请重新确认产品信息。",
                )

    unified = _build_unified(confirmed, current_promo, current_image, original, now)

    return {
        "originalRecognition": original,
        "currentProduct": current_product,
        "currentPromo": current_promo,
        "promoDraft": promo_draft,
        "promoOwnership": ownership,
        "confirmedProduct": confirmed,
        "unified": unified,
    }


def _health_payload() -> dict:
    bridge_configured = _load_bridge_config() is not None
    poster_generation = _poster_generation_summary()
    video_generation = _video_generation_summary()
    typography_available = bool((poster_generation.get("typography") or {}).get("available"))

    return {
        "status": "ok",
        "app": "AI创意坊——多模态内容生成工作台",
        "version": APP_VERSION,
        "capabilities": {
            "recognition": True,
            "promoDraft": True,
            "poster": True,
            "posterTypography": typography_available,
            "video": bool(video_generation.get("available")),
        },
        "recognition": {
            "mode": "dsh-deepseek-multimodal",
            "bridgeConfigured": bridge_configured,
            "statusEndpoint": "/api/recognition/status",
        },
        "posterGeneration": poster_generation,
        "videoGeneration": video_generation,
        "note": "DeepSeek 图片识别与宣传初稿生成已接入；三款海报底图与中文文字排版已接入；宣传视频由后端调用硅基流动 MiniMaxAI/MiniMax-H3 生成并保存到 outputs/videos。",
    }


def _image_dimensions_from_payload(payload: dict) -> tuple[int, int]:
    image = payload.get("image") if isinstance(payload.get("image"), dict) else {}
    width = image.get("width")
    height = image.get("height")

    if (
        type(width) is not int
        or type(height) is not int
        or not 1 <= width <= 20000
        or not 1 <= height <= 20000
    ):
        raise ApiError(400, "INVALID_IMAGE_DIMENSIONS", "图片尺寸无效，请重新选择图片。")

    return width, height


# ---------------------------------------------------------------------------
# 宣传海报底图：SiliconFlow Kolors、限流、状态与文件保存
# ---------------------------------------------------------------------------


def _read_dotenv_values() -> dict:
    """读取数据目录 .env（只支持简单的 KEY=VALUE 行）。"""
    path = ROOT / ".env"

    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return {}

    values = {}

    for raw_line in lines:
        line = raw_line.strip()

        if not line or line.startswith("#"):
            continue

        if line.startswith("export "):
            line = line[7:].lstrip()

        if "=" not in line:
            continue

        name, raw_value = line.split("=", 1)
        name = name.strip()

        if not name:
            continue

        value = raw_value.strip()

        if value[:1] in {"'", '"'}:
            quote = value[0]
            closing = value.rfind(quote)
            value = value[1:closing] if closing > 0 else value[1:]
        else:
            for separator in (" #", "\t#"):
                position = value.find(separator)
                if position >= 0:
                    value = value[:position].rstrip()
                    break

        values[name] = value.strip()

    return values


def _siliconflow_api_key() -> str:
    """只从环境变量或项目根目录 .env 读取 API Key，绝不写入前端或日志。"""
    environment_value = os.environ.get("SILICONFLOW_API_KEY", "").strip()

    if environment_value:
        return environment_value

    return str(_read_dotenv_values().get("SILICONFLOW_API_KEY", "")).strip()


def _normalize_typeset_state(raw: object, has_poster: bool) -> dict:
    if isinstance(raw, dict):
        status = raw.get("status")

        if status not in {"idle", "ready", "error"}:
            status = "ready" if has_poster else "idle"

        return {
            "status": status,
            "error": raw.get("error") if isinstance(raw.get("error"), dict) else None,
            "last_attempt": raw.get("last_attempt") if isinstance(raw.get("last_attempt"), dict) else None,
        }

    return {
        "status": "ready" if has_poster else "idle",
        "error": None,
        "last_attempt": None,
    }


def _poster_style_default(style_key: str) -> dict:
    style = POSTER_STYLES[style_key]

    return {
        "key": style_key,
        "name": style["name"],
        "chip": style["chip"],
        "description": style["description"],
        "base_image": None,
        "poster_image": None,
        "status": "idle",
        "error": None,
        "last_attempt": None,
        "typeset": _normalize_typeset_state(None, False),
    }


def _empty_poster_state() -> dict:
    return {
        "version": 1,
        "updatedAt": None,
        "styles": {style_key: _poster_style_default(style_key) for style_key in POSTER_STYLE_ORDER},
    }


def _normalize_poster_style_state(style_key: str, raw: object) -> dict:
    default = _poster_style_default(style_key)

    if not isinstance(raw, dict):
        return default

    status = raw.get("status")

    if status not in {"idle", "ready", "error"}:
        status = "ready" if isinstance(raw.get("base_image"), dict) else "idle"

    return {
        **default,
        "base_image": raw.get("base_image") if isinstance(raw.get("base_image"), dict) else None,
        "poster_image": raw.get("poster_image") if isinstance(raw.get("poster_image"), dict) else None,
        "status": status,
        "error": raw.get("error") if isinstance(raw.get("error"), dict) else None,
        "last_attempt": raw.get("last_attempt") if isinstance(raw.get("last_attempt"), dict) else None,
        "typeset": _normalize_typeset_state(
            raw.get("typeset"),
            isinstance(raw.get("poster_image"), dict),
        ),
    }


def _load_poster_state_unlocked() -> dict:
    fallback = _empty_poster_state()

    try:
        raw = POSTER_STATE_FILE.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):
        return fallback

    if not isinstance(data, dict):
        return fallback

    raw_styles = data.get("styles") if isinstance(data.get("styles"), dict) else {}
    updated_at = data.get("updatedAt") if isinstance(data.get("updatedAt"), str) else None

    return {
        "version": 1,
        "updatedAt": updated_at,
        "styles": {
            style_key: _normalize_poster_style_state(style_key, raw_styles.get(style_key))
            for style_key in POSTER_STYLE_ORDER
        },
    }


def _load_poster_state() -> dict:
    with POSTER_STATE_LOCK:
        return _load_poster_state_unlocked()


def _write_poster_state_unlocked(state: dict) -> None:
    POSTER_STATE_DIR.mkdir(parents=True, exist_ok=True)
    temporary = POSTER_STATE_FILE.with_name(f"{POSTER_STATE_FILE.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")

    try:
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, POSTER_STATE_FILE)
    except OSError as error:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise ApiError(500, "POSTER_STATE_IO_ERROR", f"保存海报生成记录失败：{error}") from None

    try:
        os.chmod(POSTER_STATE_FILE, 0o600)
    except OSError:
        pass


def _beijing_date(now_epoch: float) -> str:
    return datetime.fromtimestamp(now_epoch, BEIJING_TIMEZONE).strftime("%Y-%m-%d")


def _empty_rate_state() -> dict:
    now = time.time()
    return {"date": _beijing_date(now), "generated_today": 0, "request_starts": []}


def _load_rate_state_unlocked() -> dict:
    fallback = _empty_rate_state()

    try:
        data = json.loads(SILICONFLOW_RATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback

    if not isinstance(data, dict):
        return fallback

    starts = []

    if isinstance(data.get("request_starts"), list):
        for value in data["request_starts"]:
            if isinstance(value, (int, float)) and value > 0:
                starts.append(float(value))

    generated = data.get("generated_today")

    if type(generated) is not int or generated < 0:
        generated = 0

    date_value = data.get("date") if isinstance(data.get("date"), str) else fallback["date"]

    return {"date": date_value, "generated_today": generated, "request_starts": starts}


def _write_rate_state_unlocked(state: dict) -> None:
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    temporary = SILICONFLOW_RATE_FILE.with_name(f"{SILICONFLOW_RATE_FILE.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")

    try:
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, SILICONFLOW_RATE_FILE)
    except OSError as error:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise ApiError(500, "SILICONFLOW_RATE_STATE_ERROR", f"保存 SiliconFlow 限流记录失败：{error}") from None

    try:
        os.chmod(SILICONFLOW_RATE_FILE, 0o600)
    except OSError:
        pass


def _reserve_siliconflow_slot() -> None:
    """在调用生图接口前占用一个请求位置。

    请求开始时间用于滚动 60 秒内最多 2 次的本地限流；每日 400 张按
    实际收到图片 URL 的成功张数计数。规则按北京时间自然日切换。
    """
    while True:
        with SILICONFLOW_RATE_LOCK:
            state = _load_rate_state_unlocked()
            now = time.time()
            today = _beijing_date(now)

            if state.get("date") != today:
                state["date"] = today
                state["generated_today"] = 0

            if state["generated_today"] >= SILICONFLOW_MAX_PER_DAY:
                raise ApiError(
                    429,
                    "SILICONFLOW_DAILY_LIMIT",
                    f"今日已生成 {state['generated_today']} 张海报，达到每 Key 每天 {SILICONFLOW_MAX_PER_DAY} 张的本地限额，请明天再试。",
                )

            starts = [
                value
                for value in state.get("request_starts", [])
                if isinstance(value, (int, float)) and 0 <= now - float(value) < 60.0
            ]
            starts.sort()

            if len(starts) < SILICONFLOW_MAX_PER_MINUTE:
                starts.append(now)
                state["request_starts"] = starts
                _write_rate_state_unlocked(state)
                return

            wait_until = starts[len(starts) - SILICONFLOW_MAX_PER_MINUTE] + 60.0

        time.sleep(max(0.05, wait_until - time.time() + 0.05))


def _record_siliconflow_generated_image() -> None:
    with SILICONFLOW_RATE_LOCK:
        state = _load_rate_state_unlocked()
        now = time.time()
        today = _beijing_date(now)

        if state.get("date") != today:
            state["date"] = today
            state["generated_today"] = 0

        state["generated_today"] = int(state.get("generated_today") or 0) + 1
        _write_rate_state_unlocked(state)


def _siliconflow_rate_summary() -> dict:
    now = time.time()
    today = _beijing_date(now)

    with SILICONFLOW_RATE_LOCK:
        state = _load_rate_state_unlocked()

    recent = 0

    if state.get("date") == today and isinstance(state.get("request_starts"), list):
        recent = sum(
            1
            for value in state["request_starts"]
            if isinstance(value, (int, float)) and 0 <= now - float(value) < 60.0
        )

    used_today = int(state["generated_today"]) if state.get("date") == today else 0

    return {
        "used_today": used_today,
        "remaining_today": max(0, SILICONFLOW_MAX_PER_DAY - used_today),
        "requests_last_minute": recent,
        "max_per_minute": SILICONFLOW_MAX_PER_MINUTE,
        "max_per_day": SILICONFLOW_MAX_PER_DAY,
        "date": today,
    }


def _load_typography_module():
    """延后导入 Pillow/字体依赖，缺失时只影响文字排版能力。"""
    try:
        import poster_typography

        return poster_typography
    except ImportError:
        raise ApiError(
            503,
            "POSTER_TYPESET_UNAVAILABLE",
            "海报文字排版依赖未安装。请先执行 python -m pip install -r requirements.txt，再重启工作台。",
        ) from None
    except Exception as error:  # noqa: BLE001 - 初始化错误转换为可展示提示
        raise ApiError(
            500,
            "POSTER_TYPESET_UNAVAILABLE",
            f"海报文字排版模块初始化失败：{error}",
        ) from None


def _poster_typography_summary() -> dict:
    try:
        typography = _load_typography_module()
        return {
            "available": True,
            "engine": "Pillow + FreeType",
            "fonts": typography.describe_fonts(),
            "styles": typography.describe_styles(),
        }
    except ApiError as error:
        return {"available": False, "code": error.code, "message": error.message}
    except Exception as error:  # noqa: BLE001 - 不影响状态读取
        return {"available": False, "code": "POSTER_TYPESET_UNAVAILABLE", "message": str(error)}


def _poster_generation_summary() -> dict:
    return {
        "provider": "siliconflow",
        "model": SILICONFLOW_MODEL,
        "endpoint": SILICONFLOW_IMAGES_URL,
        "api_key_configured": bool(_siliconflow_api_key()),
        "image_size": SILICONFLOW_IMAGE_SIZE,
        "num_inference_steps": SILICONFLOW_NUM_INFERENCE_STEPS,
        "guidance_scale": SILICONFLOW_GUIDANCE_SCALE,
        "max_per_minute": SILICONFLOW_MAX_PER_MINUTE,
        "max_per_day": SILICONFLOW_MAX_PER_DAY,
        "rate_limit": _siliconflow_rate_summary(),
        "typography": _poster_typography_summary(),
        "styles": [
            {"key": style_key, "name": POSTER_STYLES[style_key]["name"]}
            for style_key in POSTER_STYLE_ORDER
        ],
    }


def _poster_style_prompt_text(style_key: str) -> dict:
    style = POSTER_STYLES[style_key]

    return {
        "key": style_key,
        "name": style["name"],
        "style_line": style["style_line"],
        "background": style["background"],
        "placement": style["placement"],
        "decorations": style["decorations"],
        "lighting": style["lighting"],
        "negative_extra": style["negative_extra"],
    }


def _poster_text_value(values: dict, key: str) -> str:
    value = values.get(key)

    if not isinstance(value, str) or not value.strip():
        raise ApiError(
            409,
            "POSTER_PREREQUISITES_MISSING",
            "确认的产品信息不完整，请重新确认产品信息后再生成海报。",
        )

    return " ".join(value.split()).strip()


def _build_poster_prompt(style_key: str, product: dict) -> tuple[str, str]:
    """把已确认产品信息写入三套风格提示词；三套在背景、占比、装饰、光线四方面都不同。"""
    style = _poster_style_prompt_text(style_key)
    name = _poster_text_value(product, "name")
    colors = _poster_text_value(product, "colors")
    appearance = _poster_text_value(product, "appearance")
    appearance_text = appearance.rstrip("。")

    prompt = (
        "竖版 3:4 产品宣传海报摄影级无字底图，只生成一张完整画面。\n"
        "【产品事实】参考图中的同一件产品，必须以此为主要依据；"
        "不要编造不存在的品牌、产地、历史、工艺、认证或功效。"
        f"名称：{name}；主要颜色：{colors}；核心外观：{appearance_text}。\n"
        f"【本款风格】{style['style_line']}\n"
        f"【背景】{style['background']}\n"
        f"【产品占比与位置】{style['placement']}\n"
        f"【装饰】{style['decorations']}\n"
        f"【光线方向】{style['lighting']}\n\n"
        "【参考图规则】只保留参考图中的同一件产品主体，器型、结构、比例、纹样、颜色和材质须与参考图一致；"
        "背景按上方风格完全重做，不照搬原图中的桌面、墙面、木桩或枝条。"
        "不要改变产品形状、替换产品或添加不存在的品牌、产地、历史、工艺、认证或功效。\n"
        "【文字要求】不要出现任何可读文字、标题、文案、价格、品牌标志、logo、边框或排版。"
    )
    negative_prompt = f"{POSTER_SHARED_NEGATIVE}, {style['negative_extra']}"

    return prompt, negative_prompt


def _image_dimensions_from_bytes(data: bytes, media_type: str) -> tuple[int | None, int | None]:
    if media_type == "image/png" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")

    if media_type == "image/jpeg":
        index = 2

        while index + 3 < len(data):
            if data[index] != 0xFF:
                index += 1
                continue

            while index < len(data) and data[index] == 0xFF:
                index += 1

            if index >= len(data):
                break

            marker = data[index]
            index += 1

            if marker in {0xD8, 0xD9}:
                continue

            if index + 2 > len(data):
                break

            length = int.from_bytes(data[index:index + 2], "big")

            if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
                if index + 7 > len(data):
                    break
                return (
                    int.from_bytes(data[index + 5:index + 7], "big"),
                    int.from_bytes(data[index + 3:index + 5], "big"),
                )

            if length <= 0:
                break

            index += length

    return None, None


def _capture_poster_prerequisites() -> dict:
    with PROFILE_LOCK:
        profile = _load_profile_unlocked()
        confirmed = profile.get("confirmedProduct")

        if not isinstance(confirmed, dict):
            raise ApiError(409, "POSTER_PREREQUISITES_MISSING", "请先完成并确认产品信息，再生成海报。")

        raw_fields = confirmed.get("fields")

        if not isinstance(raw_fields, dict):
            raise ApiError(409, "POSTER_PREREQUISITES_MISSING", "确认的产品信息不完整，请重新确认产品信息。")

        product = {}

        for key in RECOGNITION_FIELD_KEYS:
            item = raw_fields.get(key)
            value = item.get("value") if isinstance(item, dict) else None

            if not isinstance(value, str) or not value.strip() or item.get("needsReview") is True:
                raise ApiError(409, "POSTER_PREREQUISITES_MISSING", "确认的产品信息不完整，请重新确认产品信息。")

            product[key] = " ".join(value.split()).strip()

        image = profile.get("image")

        if not isinstance(image, dict):
            raise ApiError(409, "POSTER_PREREQUISITES_MISSING", "请先上传并保留产品图片，再生成海报。")

        if not PRODUCT_IMAGE_FILE.is_file():
            raise ApiError(409, "POSTER_PREREQUISITES_MISSING", "本机产品图片文件缺失，请重新上传产品图片。")

        try:
            image_bytes = PRODUCT_IMAGE_FILE.read_bytes()
        except OSError as error:
            raise ApiError(500, "POSTER_STATE_IO_ERROR", f"读取产品图片失败：{error}") from None

        detected_type = _detect_image_media_type(image_bytes)

        if detected_type is None:
            raise ApiError(409, "POSTER_PREREQUISITES_MISSING", "本机产品图片无法识别，请重新上传产品图片。")

        return {
            "product": product,
            "confirmed_at": confirmed.get("confirmedAt"),
            "product_revision": profile.get("revision"),
            "image_bytes": image_bytes,
            "image": {
                "id": image.get("id"),
                "name": image.get("name"),
                "media_type": detected_type,
                "width": image.get("width") if type(image.get("width")) is int else None,
                "height": image.get("height") if type(image.get("height")) is int else None,
                "bytes": len(image_bytes),
            },
        }


def _siliconflow_provider_error(status: int, data: object, meta: dict) -> ApiError:
    detail = ""
    provider_code = ""

    if isinstance(data, dict):
        error_data = data.get("error")

        if isinstance(error_data, dict):
            detail = str(error_data.get("message") or error_data.get("code") or "")
            provider_code = str(error_data.get("code") or "")
        else:
            detail = str(data.get("message") or data.get("data") or data.get("code") or "")
            provider_code = str(data.get("code") or "")
    elif isinstance(data, str):
        detail = data

    detail = " ".join(detail.split())[:600]
    trace_id = meta.get("trace_id") or ""
    retry_after = meta.get("retry_after") or ""
    suffix = ""

    if retry_after:
        suffix += f"（服务端建议稍后重试，Retry-After: {retry_after}）"

    if trace_id:
        suffix += f"（trace: {trace_id}）"

    if status in {401, 403}:
        return ApiError(
            502,
            "SILICONFLOW_AUTH_FAILED",
            f"SiliconFlow 鉴权失败（HTTP {status}）{('：' + detail) if detail else ''}。请检查 SILICONFLOW_API_KEY。{suffix}",
            provider_status=status,
        )

    if status == 429:
        return ApiError(
            429,
            "SILICONFLOW_PROVIDER_RATE_LIMITED",
            f"SiliconFlow 触发限流（HTTP 429）{('：' + detail) if detail else ''}。{suffix}",
            provider_status=status,
        )

    if status >= 500:
        return ApiError(
            502,
            "SILICONFLOW_SERVICE_ERROR",
            f"SiliconFlow 服务异常（HTTP {status}）{('：' + detail) if detail else ''}。{suffix}",
            provider_status=status,
        )

    return ApiError(
        502,
        "SILICONFLOW_REQUEST_REJECTED",
        f"SiliconFlow 拒绝了本次请求（HTTP {status}）{('：' + detail) if detail else ''}。{suffix}",
        provider_status=status,
    )


def _call_siliconflow_images(api_key: str, payload: dict) -> tuple[int, object, dict]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        SILICONFLOW_IMAGES_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "ai-creative-workbench/0.6",
        },
        method="POST",
    )

    try:
        with urllib.request.build_opener().open(request, timeout=SILICONFLOW_REQUEST_TIMEOUT_SECONDS) as response:
            status = response.status
            headers = response.headers
            raw_body = response.read()
    except urllib.error.HTTPError as error:
        status = error.code
        headers = error.headers
        try:
            raw_body = error.read()
        except Exception:  # noqa: BLE001
            raw_body = b""
    except (TimeoutError, socket.timeout):
        raise ApiError(504, "SILICONFLOW_TIMEOUT", "调用 SiliconFlow 生图接口超时，请稍后重试。") from None
    except urllib.error.URLError as error:
        if _timeout_from_reason(error.reason):
            raise ApiError(504, "SILICONFLOW_TIMEOUT", "调用 SiliconFlow 生图接口超时，请稍后重试。") from None
        raise ApiError(503, "SILICONFLOW_UNAVAILABLE", "无法连接 SiliconFlow 生图服务，请检查本机网络后重试。") from None
    except OSError:
        raise ApiError(503, "SILICONFLOW_UNAVAILABLE", "无法连接 SiliconFlow 生图服务，请检查本机网络后重试。") from None

    parsed = None

    if raw_body:
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed = raw_body.decode("utf-8", errors="replace")

    meta = {
        "trace_id": headers.get("x-siliconcloud-trace-id") or headers.get("x-siliconflow-trace-id") or "",
        "retry_after": headers.get("Retry-After") or "",
    }

    return status, parsed, meta


def _download_generated_poster_image(url: str) -> tuple[bytes, str, str]:
    if not isinstance(url, str) or not url.startswith("https://"):
        raise ApiError(502, "POSTER_IMAGE_DOWNLOAD_FAILED", "SiliconFlow 返回的图片地址无效。")

    request = urllib.request.Request(
        url,
        headers={
            "Accept": "image/png,image/jpeg,image/webp,image/*;q=0.8",
            "User-Agent": "ai-creative-workbench/0.6",
        },
        method="GET",
    )

    try:
        with urllib.request.build_opener().open(request, timeout=SILICONFLOW_DOWNLOAD_TIMEOUT_SECONDS) as response:
            content_type = response.headers.get_content_type() or ""
            image_bytes = response.read(SILICONFLOW_MAX_DOWNLOAD_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise ApiError(502, "POSTER_IMAGE_DOWNLOAD_FAILED", f"下载 SiliconFlow 生成的图片失败（HTTP {error.code}）。") from None
    except (TimeoutError, socket.timeout):
        raise ApiError(504, "POSTER_IMAGE_DOWNLOAD_FAILED", "下载 SiliconFlow 生成的图片超时，请重试。") from None
    except (urllib.error.URLError, OSError):
        raise ApiError(502, "POSTER_IMAGE_DOWNLOAD_FAILED", "无法下载 SiliconFlow 生成的图片，请检查网络后重试。") from None

    if len(image_bytes) > SILICONFLOW_MAX_DOWNLOAD_BYTES:
        raise ApiError(502, "POSTER_IMAGE_DOWNLOAD_FAILED", "SiliconFlow 生成的图片超过本地大小限制。")

    media_type = _detect_image_media_type(image_bytes)

    if media_type is None:
        raise ApiError(502, "POSTER_IMAGE_DOWNLOAD_FAILED", "SiliconFlow 生成的图片不是有效的 PNG/JPG/WebP 文件。")

    return image_bytes, media_type, content_type


def _save_poster_kind_file(style_key: str, kind: str, image_bytes: bytes, media_type: str) -> tuple[str, str]:
    extension = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(media_type)

    if extension is None:
        error_code = "POSTER_SAVE_FAILED" if kind == "base" else "POSTER_TYPESET_SAVE_FAILED"
        raise ApiError(502, error_code, "海报图片格式不受支持。")

    POSTER_STATE_DIR.mkdir(parents=True, exist_ok=True)
    file_name = f"{style_key}-{kind}{extension}"
    file_path = POSTER_STATE_DIR / file_name
    temporary = file_path.with_name(f".{file_name}.{uuid.uuid4().hex}.tmp")
    label = "底图" if kind == "base" else "文字海报"
    error_code = "POSTER_SAVE_FAILED" if kind == "base" else "POSTER_TYPESET_SAVE_FAILED"

    try:
        temporary.write_bytes(image_bytes)
        os.replace(temporary, file_path)
        os.chmod(file_path, 0o600)
    except OSError as error:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise ApiError(500, error_code, f"保存海报{label}失败：{error}") from None

    for old_extension in (".png", ".jpg", ".jpeg", ".webp"):
        old_path = POSTER_STATE_DIR / f"{style_key}-{kind}{old_extension}"

        if old_path != file_path and old_path.exists():
            try:
                old_path.unlink()
            except OSError:
                pass

    relative_path = file_path.relative_to(ROOT).as_posix()
    return file_name, relative_path


def _save_poster_base_file(style_key: str, image_bytes: bytes, media_type: str) -> tuple[str, str]:
    return _save_poster_kind_file(style_key, "base", image_bytes, media_type)


def _save_poster_image_file(style_key: str, image_bytes: bytes, media_type: str) -> tuple[str, str]:
    return _save_poster_kind_file(style_key, "poster", image_bytes, media_type)


def _delete_poster_image_file(record: object) -> None:
    if not isinstance(record, dict):
        return

    file_name = record.get("file")

    if not isinstance(file_name, str) or not file_name or Path(file_name).name != file_name:
        return

    file_path = POSTER_STATE_DIR / file_name

    try:
        resolved_dir = POSTER_STATE_DIR.resolve()
        resolved_file = file_path.resolve()

        if resolved_dir in resolved_file.parents and resolved_file.is_file():
            resolved_file.unlink()
    except OSError:
        pass


def _poster_attempt_request_summary(prompt: str, negative_prompt: str, reference: dict) -> dict:
    return {
        "model": SILICONFLOW_MODEL,
        "prompt": prompt,
        "negative_prompt": negative_prompt,
        "image_size": SILICONFLOW_IMAGE_SIZE,
        "num_inference_steps": SILICONFLOW_NUM_INFERENCE_STEPS,
        "guidance_scale": SILICONFLOW_GUIDANCE_SCALE,
        "images": [
            {
                "url": f"data:{reference['media_type']};base64,<参考图已作为 Base64 data URL 随请求发送；{reference['bytes']} 字节>"
            }
        ],
    }


def _poster_reference_summary(reference: dict) -> dict:
    return {
        "source": "uploaded_product_image",
        "media_type": reference["media_type"],
        "width": reference["width"],
        "height": reference["height"],
        "bytes": reference["bytes"],
        "image_id": reference.get("id"),
    }


def _record_poster_failure(
    style_key: str,
    error: ApiError,
    request_summary: dict,
    reference_summary: dict,
    started_at: str,
    finished_at: str,
    provider_status: int | None,
) -> None:
    with POSTER_STATE_LOCK:
        state = _load_poster_state_unlocked()
        style_state = state["styles"][style_key]
        error_record = {
            "code": error.code,
            "message": error.message,
            "at": finished_at,
        }
        style_state["status"] = "error"
        style_state["error"] = error_record
        style_state["last_attempt"] = {
            "status": "error",
            "started_at": started_at,
            "finished_at": finished_at,
            "provider_status": provider_status,
            "request_parameters": request_summary,
            "reference_image": reference_summary,
            "error": error_record,
        }
        state["updatedAt"] = finished_at
        _write_poster_state_unlocked(state)


def _record_poster_success(
    style_key: str,
    base_image: dict,
    attempt: dict,
    finished_at: str,
) -> dict:
    with POSTER_STATE_LOCK:
        state = _load_poster_state_unlocked()
        style_state = state["styles"][style_key]
        style_state["base_image"] = base_image
        style_state["status"] = "ready"
        style_state["error"] = None
        style_state["last_attempt"] = attempt
        old_poster = style_state.get("poster_image") if isinstance(style_state.get("poster_image"), dict) else None
        # 底图更新后旧文字海报不再与当前 base_image 对应，清除旧成品与排版记录。
        style_state["poster_image"] = None
        style_state["typeset"] = _normalize_typeset_state(None, False)
        state["updatedAt"] = finished_at
        _write_poster_state_unlocked(state)

        if isinstance(old_poster, dict):
            _delete_poster_image_file(old_poster)

        return json.loads(json.dumps(state, ensure_ascii=False))


def _generate_poster_for_style(style_key: str) -> dict:
    if style_key not in POSTER_STYLES:
        raise ApiError(400, "INVALID_POSTER_STYLE", "未知的海报风格。")

    api_key = _siliconflow_api_key()

    if not api_key:
        raise ApiError(
            503,
            "SILICONFLOW_API_KEY_MISSING",
            "尚未配置 SILICONFLOW_API_KEY。请在项目根目录 .env 中配置后重试。",
        )

    with POSTER_GENERATION_LOCK:
        prerequisites = _capture_poster_prerequisites()
        prompt, negative_prompt = _build_poster_prompt(style_key, prerequisites["product"])
        reference = prerequisites["image"]
        reference_data_url = (
            f"data:{reference['media_type']};base64,"
            + base64.b64encode(prerequisites["image_bytes"]).decode("ascii")
        )
        payload = {
            "model": SILICONFLOW_MODEL,
            "prompt": prompt,
            "negative_prompt": negative_prompt,
            "image_size": SILICONFLOW_IMAGE_SIZE,
            "num_inference_steps": SILICONFLOW_NUM_INFERENCE_STEPS,
            "guidance_scale": SILICONFLOW_GUIDANCE_SCALE,
            "images": [{"url": reference_data_url}],
        }
        request_summary = _poster_attempt_request_summary(prompt, negative_prompt, reference)
        reference_summary = _poster_reference_summary(reference)
        started_at = _utc_now_iso()
        started_clock = time.monotonic()

        try:
            _reserve_siliconflow_slot()
        except ApiError:
            raise

        try:
            provider_status, provider_data, provider_meta = _call_siliconflow_images(api_key, payload)
        except ApiError as error:
            _record_poster_failure(
                style_key,
                error,
                request_summary,
                reference_summary,
                started_at,
                _utc_now_iso(),
                provider_status=None,
            )
            raise

        if provider_status >= 400 or not isinstance(provider_data, dict):
            error = (
                _siliconflow_provider_error(provider_status, provider_data, provider_meta)
                if provider_status >= 400
                else ApiError(
                    502,
                    "SILICONFLOW_INVALID_RESPONSE",
                    "SiliconFlow 返回了无法解析的生图响应。",
                    provider_status=provider_status,
                )
            )
            _record_poster_failure(
                style_key,
                error,
                request_summary,
                reference_summary,
                started_at,
                _utc_now_iso(),
                provider_status=provider_status,
            )
            raise error

        images = provider_data.get("images")
        image_entry = images[0] if isinstance(images, list) and images else None
        generated_url = image_entry.get("url") if isinstance(image_entry, dict) else None

        if not isinstance(generated_url, str) or not generated_url.strip():
            error = ApiError(
                502,
                "SILICONFLOW_INVALID_RESPONSE",
                "SiliconFlow 响应中没有返回图片地址。",
                provider_status=provider_status,
            )
            _record_poster_failure(
                style_key,
                error,
                request_summary,
                reference_summary,
                started_at,
                _utc_now_iso(),
                provider_status=provider_status,
            )
            raise error

        _record_siliconflow_generated_image()

        try:
            image_bytes, media_type, _content_type = _download_generated_poster_image(generated_url)
        except ApiError as error:
            _record_poster_failure(
                style_key,
                error,
                request_summary,
                reference_summary,
                started_at,
                _utc_now_iso(),
                provider_status=provider_status,
            )
            raise

        parsed_width, parsed_height = _image_dimensions_from_bytes(image_bytes, media_type)
        width = parsed_width or (image_entry.get("width") if type(image_entry.get("width")) is int else None)
        height = parsed_height or (image_entry.get("height") if type(image_entry.get("height")) is int else None)
        width = width or 960
        height = height or 1280

        try:
            file_name, relative_path = _save_poster_base_file(style_key, image_bytes, media_type)
        except ApiError as error:
            _record_poster_failure(
                style_key,
                error,
                request_summary,
                reference_summary,
                started_at,
                _utc_now_iso(),
                provider_status=provider_status,
            )
            raise

        finished_at = _utc_now_iso()
        version = str(int(time.time() * 1000))
        base_image = {
            "file": file_name,
            "relative_path": relative_path,
            "url": f"/api/posters/image?style={style_key}&kind=base&v={version}",
            "media_type": media_type,
            "width": width,
            "height": height,
            "bytes": len(image_bytes),
            "saved_at": finished_at,
            "seed": provider_data.get("seed"),
            "model": SILICONFLOW_MODEL,
        }
        attempt = {
            "status": "success",
            "started_at": started_at,
            "finished_at": finished_at,
            "duration_ms": int(round((time.monotonic() - started_clock) * 1000)),
            "provider_status": provider_status,
            "request_parameters": request_summary,
            "reference_image": reference_summary,
            "provider_response": {
                "seed": provider_data.get("seed"),
                "timings": provider_data.get("timings") if isinstance(provider_data.get("timings"), dict) else {},
                "trace_id": provider_meta.get("trace_id") or "",
            },
            "saved_path": relative_path,
            "media_type": media_type,
            "width": width,
            "height": height,
        }
        state = _record_poster_success(style_key, base_image, attempt, finished_at)
        return {
            "ok": True,
            "style": style_key,
            "poster": state["styles"][style_key],
            "posters": state,
            "generation": _poster_generation_summary(),
            "provider_status": provider_status,
        }


def _capture_typeset_prerequisites(title_override: str | None = None) -> dict:
    with PROFILE_LOCK:
        profile = _load_profile_unlocked()
        confirmed = profile.get("confirmedProduct")

        if not isinstance(confirmed, dict):
            raise ApiError(
                409,
                "POSTER_TYPESET_PREREQUISITES_MISSING",
                "请先完成并确认产品信息，再生成文字海报。",
            )

        raw_fields = confirmed.get("fields")

        if not isinstance(raw_fields, dict):
            raise ApiError(
                409,
                "POSTER_TYPESET_PREREQUISITES_MISSING",
                "确认的产品信息不完整，请重新确认产品信息。",
            )

        product = {}

        for key in RECOGNITION_FIELD_KEYS:
            item = raw_fields.get(key)
            value = item.get("value") if isinstance(item, dict) else None

            if not isinstance(value, str) or not value.strip() or item.get("needsReview") is True:
                raise ApiError(
                    409,
                    "POSTER_TYPESET_PREREQUISITES_MISSING",
                    "确认的产品信息不完整，请重新确认产品信息。",
                )

            product[key] = " ".join(value.split()).strip()

        promo = profile.get("currentPromo")

        if not isinstance(promo, dict):
            raise ApiError(
                409,
                "POSTER_TYPESET_PREREQUISITES_MISSING",
                "请先填写并保存宣传标题和宣传语，再生成文字海报。",
            )

        title = promo.get("title")
        slogan = promo.get("slogan")
        title = title.strip() if isinstance(title, str) else ""
        slogan = slogan.strip() if isinstance(slogan, str) else ""

        if title_override is not None:
            if not isinstance(title_override, str):
                raise ApiError(400, "INVALID_POSTER_TITLE", "海报标题必须是文本。")

            title = title_override.strip()

            if not title:
                raise ApiError(400, "INVALID_POSTER_TITLE", "海报标题不能为空。")

        if not title or not slogan:
            raise ApiError(
                409,
                "POSTER_TYPESET_PREREQUISITES_MISSING",
                "请先填写并保存宣传标题和宣传语，再生成文字海报。",
            )

        return {
            "product": product,
            "copy": {"title": title, "slogan": slogan},
        }


def _poster_base_for_typeset(style_key: str) -> tuple[dict, bytes]:
    with POSTER_STATE_LOCK:
        state = _load_poster_state_unlocked()
        style_state = state["styles"].get(style_key) or {}
        base_record = style_state.get("base_image")

    if not isinstance(base_record, dict):
        raise ApiError(
            409,
            "POSTER_TYPESET_PREREQUISITES_MISSING",
            "请先生成该风格的海报底图 base_image，再添加中文文字。",
        )

    try:
        image_bytes, _media_type = _resolve_poster_image(style_key, "base")
    except ApiError as error:
        if error.code == "POSTER_IMAGE_NOT_FOUND":
            raise ApiError(
                409,
                "POSTER_TYPESET_PREREQUISITES_MISSING",
                "该风格的底图文件不存在，请先重新生成 base_image。",
            ) from None
        raise

    reference = {
        "file": base_record.get("file"),
        "relative_path": base_record.get("relative_path"),
        "saved_at": base_record.get("saved_at"),
        "sha256": hashlib.sha256(image_bytes).hexdigest(),
    }
    return reference, image_bytes


def _poster_image_reference(record: object) -> dict | None:
    if not isinstance(record, dict):
        return None

    return {
        "file": record.get("file"),
        "relative_path": record.get("relative_path"),
        "saved_at": record.get("saved_at"),
        "sha256": record.get("sha256"),
    }


def _record_typeset_success(
    style_key: str,
    poster_record: dict,
    attempt: dict,
    finished_at: str,
) -> dict:
    with POSTER_STATE_LOCK:
        state = _load_poster_state_unlocked()
        style_state = state["styles"][style_key]
        style_state["poster_image"] = poster_record
        style_state["typeset"] = {
            "status": "ready",
            "error": None,
            "last_attempt": attempt,
        }
        state["updatedAt"] = finished_at
        _write_poster_state_unlocked(state)
        return json.loads(json.dumps(state, ensure_ascii=False))


def _record_typeset_failure(
    style_key: str,
    base_reference: dict,
    error: ApiError,
    started_at: str,
    finished_at: str,
    duration_ms: int,
) -> None:
    with POSTER_STATE_LOCK:
        state = _load_poster_state_unlocked()
        style_state = state["styles"][style_key]
        error_record = {
            "code": error.code,
            "message": error.message,
            "at": finished_at,
        }
        existing_poster = style_state.get("poster_image")
        style_state["typeset"] = {
            "status": "error",
            "error": error_record,
            "last_attempt": {
                "status": "error",
                "started_at": started_at,
                "finished_at": finished_at,
                "duration_ms": duration_ms,
                "base_image": base_reference,
                "poster_image": _poster_image_reference(existing_poster),
                "error": error_record,
            },
        }
        state["updatedAt"] = finished_at
        _write_poster_state_unlocked(state)


def _typeset_poster_for_style(style_key: str) -> dict:
    if style_key not in POSTER_STYLES:
        raise ApiError(400, "INVALID_POSTER_STYLE", "未知的海报风格。")

    with POSTER_GENERATION_LOCK:
        started_at = _utc_now_iso()
        started_clock = time.monotonic()
        base_reference = None

        try:
            base_reference, base_bytes = _poster_base_for_typeset(style_key)
            prerequisites = _capture_typeset_prerequisites()
            typography = _load_typography_module()

            try:
                rendered = typography.render_poster(
                    base_bytes,
                    style_key=style_key,
                    copy=prerequisites["copy"],
                    product=prerequisites["product"],
                )
            except typography.TypographyError as error:
                raise ApiError(error.status, error.code, error.message) from None

            if (
                not isinstance(rendered, dict)
                or not isinstance(rendered.get("image_bytes"), (bytes, bytearray))
                or rendered.get("media_type") != "image/png"
                or not isinstance(rendered.get("layout"), dict)
            ):
                raise ApiError(
                    500,
                    "POSTER_TYPESET_RENDER_FAILED",
                    "文字排版模块返回了无效结果。",
                )

            image_bytes = bytes(rendered["image_bytes"])

            try:
                file_name, relative_path = _save_poster_image_file(style_key, image_bytes, "image/png")
            except ApiError:
                raise

            finished_at = _utc_now_iso()
            duration_ms = int(round((time.monotonic() - started_clock) * 1000))
            layout = rendered["layout"]
            layout_checks = layout.get("checks") if isinstance(layout.get("checks"), dict) else {}
            poster_sha256 = hashlib.sha256(image_bytes).hexdigest()
            version = str(int(time.time() * 1000))
            poster_record = {
                "file": file_name,
                "relative_path": relative_path,
                "url": f"/api/posters/image?style={style_key}&kind=poster&v={version}",
                "media_type": "image/png",
                "width": rendered["width"],
                "height": rendered["height"],
                "bytes": len(image_bytes),
                "saved_at": finished_at,
                "sha256": poster_sha256,
                "base_image": base_reference,
                "renderer": layout.get("engine") or "Pillow + FreeType",
                "typography": {
                    "engine": layout.get("engine") or "Pillow + FreeType",
                    "fit_scale": layout.get("fit_scale"),
                    "min_contrast": layout_checks.get("min_contrast"),
                    "all_contrast_passed": bool(layout_checks.get("all_contrast_passed")),
                    "all_text_supported": bool(layout_checks.get("all_text_supported")),
                },
            }
            attempt = {
                "status": "success",
                "started_at": started_at,
                "finished_at": finished_at,
                "duration_ms": duration_ms,
                "base_image": base_reference,
                "poster_image": _poster_image_reference(poster_record),
                "typography": layout,
            }
            state = _record_typeset_success(style_key, poster_record, attempt, finished_at)
            return {
                "ok": True,
                "style": style_key,
                "poster": state["styles"][style_key],
                "posters": state,
                "generation": _poster_generation_summary(),
                "typography": layout,
            }
        except ApiError as error:
            finished_at = _utc_now_iso()
            duration_ms = int(round((time.monotonic() - started_clock) * 1000))

            if base_reference is not None:
                try:
                    _record_typeset_failure(
                        style_key,
                        base_reference,
                        error,
                        started_at,
                        finished_at,
                        duration_ms,
                    )
                except Exception:  # noqa: BLE001 - 记录失败不应覆盖原始错误
                    pass

            raise
        except Exception as error:  # noqa: BLE001 - 转换为稳定接口错误
            internal = ApiError(
                500,
                "POSTER_TYPESET_RENDER_FAILED",
                f"海报文字排版出现内部错误：{error}",
            )
            finished_at = _utc_now_iso()
            duration_ms = int(round((time.monotonic() - started_clock) * 1000))

            if base_reference is not None:
                try:
                    _record_typeset_failure(
                        style_key,
                        base_reference,
                        internal,
                        started_at,
                        finished_at,
                        duration_ms,
                    )
                except Exception:  # noqa: BLE001
                    pass

            raise internal from None


def _delete_poster_files() -> None:
    for style_key in POSTER_STYLE_ORDER:
        for kind in ("base", "poster"):
            for extension in (".png", ".jpg", ".jpeg", ".webp"):
                file_path = POSTER_STATE_DIR / f"{style_key}-{kind}{extension}"

                if file_path.is_file():
                    try:
                        file_path.unlink()
                    except OSError as error:
                        raise ApiError(500, "POSTER_STATE_IO_ERROR", f"删除海报文件失败：{error}") from None

    try:
        POSTER_STATE_FILE.unlink(missing_ok=True)
    except OSError as error:
        raise ApiError(500, "POSTER_STATE_IO_ERROR", f"清空海报记录失败：{error}") from None


def _resolve_poster_image(style_key: str, kind: str) -> tuple[bytes, str]:
    with POSTER_STATE_LOCK:
        state = _load_poster_state_unlocked()
        style_state = state["styles"].get(style_key)

        if not isinstance(style_state, dict):
            raise ApiError(404, "POSTER_IMAGE_NOT_FOUND", "没有找到对应风格的海报。")

        record = style_state.get("base_image" if kind == "base" else "poster_image")

        if not isinstance(record, dict):
            raise ApiError(404, "POSTER_IMAGE_NOT_FOUND", "该风格还没有对应图片。")

        file_name = record.get("file")

        if not isinstance(file_name, str) or Path(file_name).name != file_name:
            raise ApiError(404, "POSTER_IMAGE_NOT_FOUND", "海报图片记录无效。")

        file_path = POSTER_STATE_DIR / file_name

        try:
            resolved_dir = POSTER_STATE_DIR.resolve()
            resolved_file = file_path.resolve()
        except OSError:
            raise ApiError(404, "POSTER_IMAGE_NOT_FOUND", "海报图片记录无效。") from None

        if resolved_dir not in resolved_file.parents or not resolved_file.is_file():
            raise ApiError(404, "POSTER_IMAGE_NOT_FOUND", "海报图片文件不存在。")

        try:
            image_bytes = resolved_file.read_bytes()
        except OSError as error:
            raise ApiError(500, "POSTER_STATE_IO_ERROR", f"读取海报图片失败：{error}") from None

        return image_bytes, str(record.get("media_type") or "application/octet-stream")


def _load_video_module():
    try:
        import video_generation
    except ImportError:
        raise ApiError(
            503,
            "VIDEO_PREPROCESS_UNAVAILABLE",
            "视频首帧适配模块不可用，请确认项目文件完整后重试。",
        ) from None

    return video_generation


def _video_generation_summary() -> dict:
    available = True
    message = ""
    reference_width = None
    reference_height = None

    try:
        module = _load_video_module()
        reference_width = module.VIDEO_REFERENCE_WIDTH
        reference_height = module.VIDEO_REFERENCE_HEIGHT

        try:
            import PIL  # noqa: F401
        except Exception:  # noqa: BLE001
            available = False
            message = "视频首帧适配依赖 Pillow，请先执行 python -m pip install -r requirements.txt。"
    except ApiError as error:
        available = False
        message = error.message

    return {
        "available": available,
        "message": message,
        "provider": "siliconflow",
        "model": SILICONFLOW_VIDEO_MODEL,
        "duration": SILICONFLOW_VIDEO_DURATION,
        "resolution": SILICONFLOW_VIDEO_RESOLUTION,
        "ratio": SILICONFLOW_VIDEO_RATIO,
        "api_key_configured": bool(_siliconflow_api_key()),
        "prompt_max_length": VIDEO_PROMPT_MAX_LENGTH,
        "output_directory": "outputs/videos",
        "reference_width": reference_width,
        "reference_height": reference_height,
        "poll_interval_seconds": SILICONFLOW_VIDEO_POLL_INTERVAL_SECONDS,
        "max_wait_seconds": SILICONFLOW_VIDEO_POLL_TIMEOUT_SECONDS,
    }


def _empty_video_selection() -> dict:
    return {
        "style": None,
        "style_name": None,
        "selected_at": None,
        "base_image": None,
        "reference_image": None,
        "prompt": "",
        "prompt_source": "auto",
        "prompt_updated_at": None,
        "product_digest": None,
    }


def _empty_video_job() -> dict:
    return {
        "status": "idle",
        "request_id": None,
        "provider_status": None,
        "provider_reason": "",
        "error": None,
        "style": None,
        "style_name": None,
        "prompt": None,
        "base_image": None,
        "reference_image": None,
        "params": None,
        "submitted_at": None,
        "last_checked_at": None,
        "finished_at": None,
        "provider": None,
        "poll": {
            "attempts": 0,
            "consecutive_errors": 0,
            "last_error": None,
        },
    }


def _empty_video_state() -> dict:
    return {
        "version": 1,
        "updatedAt": None,
        "selection": _empty_video_selection(),
        "job": _empty_video_job(),
        "output": None,
    }


def _normalize_video_selection(raw: object) -> dict:
    default = _empty_video_selection()

    if not isinstance(raw, dict):
        return default

    style_key = raw.get("style")

    if style_key not in POSTER_STYLES:
        return default

    return {
        "style": style_key,
        "style_name": POSTER_STYLES[style_key]["name"],
        "selected_at": raw.get("selected_at") if isinstance(raw.get("selected_at"), str) else None,
        "base_image": raw.get("base_image") if isinstance(raw.get("base_image"), dict) else None,
        "reference_image": raw.get("reference_image") if isinstance(raw.get("reference_image"), dict) else None,
        "prompt": raw.get("prompt") if isinstance(raw.get("prompt"), str) else "",
        "prompt_source": raw.get("prompt_source") if raw.get("prompt_source") in {"auto", "user"} else "auto",
        "prompt_updated_at": raw.get("prompt_updated_at") if isinstance(raw.get("prompt_updated_at"), str) else None,
        "product_digest": raw.get("product_digest") if isinstance(raw.get("product_digest"), str) else None,
    }


def _safe_non_negative_int(value: object) -> int:
    return value if type(value) is int and value >= 0 else 0


def _normalize_video_job(raw: object) -> dict:
    default = _empty_video_job()

    if not isinstance(raw, dict):
        return default

    status = raw.get("status")

    if status not in {"idle", "queued", "processing", "succeeded", "failed"}:
        status = "idle"

    poll_raw = raw.get("poll") if isinstance(raw.get("poll"), dict) else {}
    style_key = raw.get("style")

    return {
        "status": status,
        "request_id": raw.get("request_id") if isinstance(raw.get("request_id"), str) else None,
        "provider_status": raw.get("provider_status") if isinstance(raw.get("provider_status"), str) else None,
        "provider_reason": raw.get("provider_reason") if isinstance(raw.get("provider_reason"), str) else "",
        "error": raw.get("error") if isinstance(raw.get("error"), dict) else None,
        "style": style_key if style_key in POSTER_STYLES else None,
        "style_name": POSTER_STYLES[style_key]["name"] if style_key in POSTER_STYLES else None,
        "prompt": raw.get("prompt") if isinstance(raw.get("prompt"), str) else None,
        "base_image": raw.get("base_image") if isinstance(raw.get("base_image"), dict) else None,
        "reference_image": raw.get("reference_image") if isinstance(raw.get("reference_image"), dict) else None,
        "params": raw.get("params") if isinstance(raw.get("params"), dict) else None,
        "submitted_at": raw.get("submitted_at") if isinstance(raw.get("submitted_at"), str) else None,
        "last_checked_at": raw.get("last_checked_at") if isinstance(raw.get("last_checked_at"), str) else None,
        "finished_at": raw.get("finished_at") if isinstance(raw.get("finished_at"), str) else None,
        "provider": raw.get("provider") if isinstance(raw.get("provider"), dict) else None,
        "poll": {
            "attempts": _safe_non_negative_int(poll_raw.get("attempts")),
            "consecutive_errors": _safe_non_negative_int(poll_raw.get("consecutive_errors")),
            "last_error": poll_raw.get("last_error") if isinstance(poll_raw.get("last_error"), dict) else None,
        },
    }


def _normalize_video_output(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None

    return {
        "request_id": raw.get("request_id") if isinstance(raw.get("request_id"), str) else None,
        "style": raw.get("style") if raw.get("style") in POSTER_STYLES else None,
        "style_name": raw.get("style_name") if isinstance(raw.get("style_name"), str) else None,
        "file": raw.get("file") if isinstance(raw.get("file"), str) else None,
        "relative_path": raw.get("relative_path") if isinstance(raw.get("relative_path"), str) else None,
        "url": raw.get("url") if isinstance(raw.get("url"), str) else None,
        "media_type": raw.get("media_type") if isinstance(raw.get("media_type"), str) else None,
        "bytes": _safe_non_negative_int(raw.get("bytes")),
        "sha256": raw.get("sha256") if isinstance(raw.get("sha256"), str) else None,
        "saved_at": raw.get("saved_at") if isinstance(raw.get("saved_at"), str) else None,
        "provider_status": raw.get("provider_status") if isinstance(raw.get("provider_status"), str) else None,
        "params": raw.get("params") if isinstance(raw.get("params"), dict) else None,
        "provider": raw.get("provider") if isinstance(raw.get("provider"), dict) else None,
    }


def _normalize_video_state(raw: object) -> dict:
    if not isinstance(raw, dict):
        return _empty_video_state()

    return {
        "version": 1,
        "updatedAt": raw.get("updatedAt") if isinstance(raw.get("updatedAt"), str) else None,
        "selection": _normalize_video_selection(raw.get("selection")),
        "job": _normalize_video_job(raw.get("job")),
        "output": _normalize_video_output(raw.get("output")),
    }


def _load_video_state_unlocked() -> dict:
    try:
        raw = VIDEO_STATE_FILE.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):
        return _empty_video_state()

    return _normalize_video_state(data)


def _load_video_state() -> dict:
    with VIDEO_STATE_LOCK:
        return _load_video_state_unlocked()


def _write_video_state_unlocked(state: dict) -> None:
    VIDEO_STATE_DIR.mkdir(parents=True, exist_ok=True)
    temporary = VIDEO_STATE_FILE.with_name(f"{VIDEO_STATE_FILE.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")

    try:
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, VIDEO_STATE_FILE)
    except OSError as error:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise ApiError(500, "VIDEO_STATE_IO_ERROR", f"保存视频状态失败：{error}") from None

    try:
        os.chmod(VIDEO_STATE_FILE, 0o600)
    except OSError:
        pass


def _video_job_is_active(job: object) -> bool:
    return isinstance(job, dict) and job.get("status") in {"queued", "processing"}


def _capture_video_product() -> tuple[dict, str]:
    with PROFILE_LOCK:
        profile = _load_profile_unlocked()
    confirmed = profile.get("confirmedProduct")

    if not isinstance(confirmed, dict):
        raise ApiError(
            409,
            "VIDEO_PREREQUISITES_MISSING",
            "请先完成并确认产品信息，再选择视频素材。",
        )

    raw_fields = confirmed.get("fields")

    if not isinstance(raw_fields, dict):
        raise ApiError(
            409,
            "VIDEO_PREREQUISITES_MISSING",
            "已确认的产品信息不完整，请重新确认产品信息。",
        )

    product = {}

    for key in VIDEO_PRODUCT_FIELD_KEYS:
        item = raw_fields.get(key)
        value = item.get("value") if isinstance(item, dict) else None

        if not isinstance(value, str) or not value.strip() or item.get("needsReview") is True:
            raise ApiError(
                409,
                "VIDEO_PREREQUISITES_MISSING",
                "已确认的产品信息不完整，请重新确认产品信息。",
            )

        product[key] = " ".join(value.split()).strip()

    digest = hashlib.sha256(
        json.dumps(product, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return product, digest


def _video_base_snapshot(style_key: str) -> tuple[dict, bytes]:
    with POSTER_STATE_LOCK:
        poster_state = _load_poster_state_unlocked()
        style_state = poster_state["styles"].get(style_key) or {}
        base_record = style_state.get("base_image") if isinstance(style_state, dict) else None

    if not isinstance(base_record, dict):
        raise ApiError(
            409,
            "VIDEO_PREREQUISITES_MISSING",
            "请先生成该风格的海报底图 base_image，再选择视频素材。",
        )

    try:
        image_bytes, media_type = _resolve_poster_image(style_key, "base")
    except ApiError as error:
        if error.code == "POSTER_IMAGE_NOT_FOUND":
            raise ApiError(
                409,
                "VIDEO_PREREQUISITES_MISSING",
                "该风格的底图文件不存在，请先生成或重新生成 base_image。",
            ) from None
        raise

    snapshot = {
        "style": style_key,
        "file": base_record.get("file"),
        "relative_path": base_record.get("relative_path"),
        "url": base_record.get("url"),
        "media_type": media_type or base_record.get("media_type"),
        "width": base_record.get("width") if type(base_record.get("width")) is int else None,
        "height": base_record.get("height") if type(base_record.get("height")) is int else None,
        "bytes": len(image_bytes),
        "saved_at": base_record.get("saved_at"),
        "seed": base_record.get("seed") if type(base_record.get("seed")) is int else None,
        "model": base_record.get("model") if isinstance(base_record.get("model"), str) else None,
        "sha256": hashlib.sha256(image_bytes).hexdigest(),
    }
    return snapshot, image_bytes


def _video_selection_reasons(state: dict, *, verify_base_hash: bool = False) -> list[dict]:
    selection = state.get("selection") if isinstance(state.get("selection"), dict) else {}
    style_key = selection.get("style")

    if style_key not in POSTER_STYLES:
        return []

    reasons = []

    with POSTER_STATE_LOCK:
        poster_state = _load_poster_state_unlocked()
        style_state = poster_state["styles"].get(style_key) or {}
        current_base = style_state.get("base_image") if isinstance(style_state, dict) else None

    stored_base = selection.get("base_image") if isinstance(selection.get("base_image"), dict) else {}

    if not isinstance(current_base, dict):
        reasons.append({
            "code": "BASE_MISSING",
            "message": "所选海报的原始底图已不存在，请重新选择视频素材。",
        })
    else:
        current_file = current_base.get("file")
        current_path = POSTER_STATE_DIR / current_file if isinstance(current_file, str) and Path(current_file).name == current_file else None
        current_saved_at = current_base.get("saved_at")

        if not isinstance(current_path, Path) or not current_path.is_file():
            reasons.append({
                "code": "BASE_FILE_MISSING",
                "message": "所选海报的原始底图文件缺失，请重新生成底图后选择视频素材。",
            })

        if (
            stored_base.get("file") != current_file
            or stored_base.get("relative_path") != current_base.get("relative_path")
            or stored_base.get("saved_at") != current_saved_at
        ):
            reasons.append({
                "code": "BASE_CHANGED",
                "message": "所选海报的原始底图已经更新，请重新选择视频素材。",
            })

    try:
        _, product_digest = _capture_video_product()
    except ApiError:
        reasons.append({
            "code": "PRODUCT_UNCONFIRMED",
            "message": "产品信息已变更或待重新确认，请重新确认后选择视频素材。",
        })
    else:
        if selection.get("product_digest") != product_digest:
            reasons.append({
                "code": "PRODUCT_CHANGED",
                "message": "产品信息已更新，请重新选择视频素材以刷新提示词。",
            })

    reference = selection.get("reference_image") if isinstance(selection.get("reference_image"), dict) else {}
    reference_path = _resolve_video_reference_path(reference)

    if reference_path is None or not reference_path.is_file():
        reasons.append({
            "code": "REFERENCE_MISSING",
            "message": "视频首帧参考图文件缺失，请重新选择视频素材。",
        })

    if verify_base_hash and isinstance(current_base, dict):
        try:
            base_snapshot, _ = _video_base_snapshot(style_key)
        except ApiError:
            reasons.append({
                "code": "BASE_FILE_MISSING",
                "message": "所选海报的原始底图无法读取，请重新生成底图后选择视频素材。",
            })
        else:
            if base_snapshot.get("sha256") != stored_base.get("sha256"):
                reasons.append({
                    "code": "BASE_CHANGED",
                    "message": "所选海报的原始底图内容已经变化，请重新选择视频素材。",
                })

    # 同一原因可能被保存时间检查和哈希检查同时命中，去重后保持稳定顺序。
    deduped = []
    seen_codes = set()

    for reason in reasons:
        code = reason.get("code")

        if code in seen_codes:
            continue

        seen_codes.add(code)
        deduped.append(reason)

    return deduped


def _resolve_video_reference_path(record: object) -> Path | None:
    if not isinstance(record, dict):
        return None

    file_name = record.get("file")

    if not isinstance(file_name, str) or Path(file_name).name != file_name:
        return None

    file_path = VIDEO_REFERENCE_DIR / file_name

    try:
        resolved_dir = VIDEO_REFERENCE_DIR.resolve()
        resolved_file = file_path.resolve()
    except OSError:
        return None

    if resolved_dir not in resolved_file.parents:
        return None

    return resolved_file


def _video_state_for_api(state: dict | None = None) -> dict:
    current = state if isinstance(state, dict) else _load_video_state()
    payload = json.loads(json.dumps(current, ensure_ascii=False))
    reasons = _video_selection_reasons(payload, verify_base_hash=False)
    payload["selection"]["stale"] = bool(reasons)
    payload["selection"]["stale_reasons"] = reasons
    return payload


def _video_reference_record(
    style_key: str,
    base_snapshot: dict,
    prepared: dict,
    saved_at: str,
) -> dict:
    image_bytes = prepared.get("image_bytes")

    if not isinstance(image_bytes, (bytes, bytearray)):
        raise ApiError(500, "VIDEO_REFERENCE_RENDER_FAILED", "视频首帧参考图生成结果无效。")

    image_bytes = bytes(image_bytes)
    file_name = (
        f"{style_key}-{str(base_snapshot.get('sha256') or '')[:12]}-"
        f"{prepared.get('width')}x{prepared.get('height')}.png"
    )
    VIDEO_REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
    file_path = VIDEO_REFERENCE_DIR / file_name
    temporary = file_path.with_name(f"{file_path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")

    try:
        temporary.write_bytes(image_bytes)
        os.replace(temporary, file_path)
    except OSError as error:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise ApiError(500, "VIDEO_REFERENCE_SAVE_FAILED", f"保存视频首帧参考图失败：{error}") from None

    reference_sha256 = hashlib.sha256(image_bytes).hexdigest()

    return {
        "file": file_name,
        "relative_path": (VIDEO_REFERENCE_DIR / file_name).relative_to(ROOT).as_posix(),
        "url": f"/api/video/reference?v={reference_sha256[:16]}",
        "media_type": prepared.get("media_type") or "image/png",
        "width": prepared.get("width"),
        "height": prepared.get("height"),
        "bytes": len(image_bytes),
        "saved_at": saved_at,
        "sha256": reference_sha256,
        "source_base_image": {
            "file": base_snapshot.get("file"),
            "relative_path": base_snapshot.get("relative_path"),
            "saved_at": base_snapshot.get("saved_at"),
            "sha256": base_snapshot.get("sha256"),
        },
        "source_width": prepared.get("source_width"),
        "source_height": prepared.get("source_height"),
        "source_ratio": prepared.get("source_ratio"),
        "target_ratio": prepared.get("target_ratio"),
        "adaptation": prepared.get("adaptation"),
    }


def _clean_video_prompt(value: object) -> str:
    if not isinstance(value, str):
        raise ApiError(400, "INVALID_VIDEO_PROMPT", "视频提示词必须是文本。")

    prompt = value.replace("\r\n", "\n").replace("\r", "\n").strip()

    if not prompt:
        raise ApiError(400, "INVALID_VIDEO_PROMPT", "请填写视频提示词。")

    if len(prompt) > VIDEO_PROMPT_MAX_LENGTH:
        raise ApiError(
            400,
            "INVALID_VIDEO_PROMPT",
            f"视频提示词不能超过 {VIDEO_PROMPT_MAX_LENGTH} 个字符。",
        )

    return prompt


def _select_video_source(style_key: str) -> dict:
    if style_key not in POSTER_STYLES:
        raise ApiError(400, "INVALID_POSTER_STYLE", "未知的海报风格。")

    with VIDEO_SUBMIT_LOCK:
        with VIDEO_STATE_LOCK:
            state = _load_video_state_unlocked()

            if _video_job_is_active(state.get("job")):
                raise ApiError(
                    409,
                    "VIDEO_JOB_ACTIVE",
                    "当前视频任务正在生成中，请等待完成后再更换素材。",
                )

        product, product_digest = _capture_video_product()
        base_snapshot, base_bytes = _video_base_snapshot(style_key)
        module = _load_video_module()

        try:
            prepared = module.prepare_reference_frame(base_bytes)
            prompt = module.build_video_prompt(product, style_key)
        except module.VideoGenerationError as error:
            raise ApiError(error.status, error.code, error.message) from None

        now = _utc_now_iso()
        reference = _video_reference_record(style_key, base_snapshot, prepared, now)
        selection = {
            "style": style_key,
            "style_name": POSTER_STYLES[style_key]["name"],
            "selected_at": now,
            "base_image": base_snapshot,
            "reference_image": reference,
            "prompt": prompt,
            "prompt_source": "auto",
            "prompt_updated_at": None,
            "product_digest": product_digest,
        }

        with VIDEO_STATE_LOCK:
            fresh_state = _load_video_state_unlocked()

            if _video_job_is_active(fresh_state.get("job")):
                raise ApiError(
                    409,
                    "VIDEO_JOB_ACTIVE",
                    "当前视频任务正在生成中，请等待完成后再更换素材。",
                )

            fresh_state["selection"] = selection
            fresh_state["job"] = _empty_video_job()
            fresh_state["output"] = None
            fresh_state["updatedAt"] = now
            _write_video_state_unlocked(fresh_state)

        return fresh_state


def _save_video_prompt(prompt_value: object) -> dict:
    prompt = _clean_video_prompt(prompt_value)

    with VIDEO_SUBMIT_LOCK:
        with VIDEO_STATE_LOCK:
            state = _load_video_state_unlocked()
            job = state.get("job")
            selection = state.get("selection") if isinstance(state.get("selection"), dict) else {}

            if _video_job_is_active(job):
                raise ApiError(409, "VIDEO_JOB_ACTIVE", "视频正在生成中，暂时不能修改提示词。")

            if selection.get("style") not in POSTER_STYLES:
                raise ApiError(409, "VIDEO_PREREQUISITES_MISSING", "请先选择视频素材，再修改提示词。")

            now = _utc_now_iso()
            selection["prompt"] = prompt
            selection["prompt_source"] = "user"
            selection["prompt_updated_at"] = now
            state["selection"] = selection
            state["updatedAt"] = now
            _write_video_state_unlocked(state)

    return state


def _reset_video_state() -> dict:
    with VIDEO_SUBMIT_LOCK:
        with VIDEO_STATE_LOCK:
            current = _load_video_state_unlocked()

            if _video_job_is_active(current.get("job")):
                raise ApiError(409, "VIDEO_JOB_ACTIVE", "视频任务正在生成中，暂不能重置视频记录。")

            now = _utc_now_iso()
            state = _empty_video_state()
            state["updatedAt"] = now
            _write_video_state_unlocked(state)

        if VIDEO_REFERENCE_DIR.is_dir():
            try:
                for entry in VIDEO_REFERENCE_DIR.iterdir():
                    if entry.is_file():
                        entry.unlink()
            except OSError as error:
                raise ApiError(500, "VIDEO_STATE_IO_ERROR", f"清理视频首帧参考图失败：{error}") from None

    return state


def _video_http_json(
    url: str,
    api_key: str,
    payload: dict,
    timeout: float,
) -> tuple[int, object, dict]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "ai-creative-workbench/0.6",
        },
        method="POST",
    )

    try:
        with urllib.request.build_opener().open(request, timeout=timeout) as response:
            status = response.status
            headers = response.headers
            raw_body = response.read()
    except urllib.error.HTTPError as error:
        status = error.code
        headers = error.headers

        try:
            raw_body = error.read()
        except Exception:  # noqa: BLE001
            raw_body = b""
    except (TimeoutError, socket.timeout):
        raise ApiError(504, "SILICONFLOW_TIMEOUT", "调用 SiliconFlow 视频接口超时，请稍后重试。") from None
    except urllib.error.URLError as error:
        if _timeout_from_reason(error.reason):
            raise ApiError(504, "SILICONFLOW_TIMEOUT", "调用 SiliconFlow 视频接口超时，请稍后重试。") from None
        raise ApiError(503, "SILICONFLOW_UNAVAILABLE", "无法连接 SiliconFlow 视频服务，请检查本机网络后重试。") from None
    except OSError:
        raise ApiError(503, "SILICONFLOW_UNAVAILABLE", "无法连接 SiliconFlow 视频服务，请检查本机网络后重试。") from None

    parsed = None

    if raw_body:
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed = raw_body.decode("utf-8", errors="replace")

    meta = {
        "trace_id": headers.get("x-siliconcloud-trace-id") or headers.get("x-siliconflow-trace-id") or "",
        "retry_after": headers.get("Retry-After") or "",
    }
    return status, parsed, meta


def _call_siliconflow_video_submit(api_key: str, payload: dict) -> tuple[str, dict, dict]:
    status, data, meta = _video_http_json(
        SILICONFLOW_VIDEO_SUBMIT_URL,
        api_key,
        payload,
        SILICONFLOW_VIDEO_SUBMIT_TIMEOUT_SECONDS,
    )

    if status < 200 or status >= 300:
        raise _siliconflow_provider_error(status, data, meta)

    if not isinstance(data, dict):
        raise ApiError(502, "VIDEO_INVALID_RESPONSE", "SiliconFlow 视频生成接口返回了无法识别的响应。")

    request_id = data.get("requestId")

    if not isinstance(request_id, str) or not request_id.strip():
        raise ApiError(502, "VIDEO_INVALID_RESPONSE", "SiliconFlow 视频生成接口没有返回 requestId。")

    return request_id.strip(), data, meta


def _call_siliconflow_video_status(api_key: str, request_id: str) -> tuple[str, dict, dict]:
    status, data, meta = _video_http_json(
        SILICONFLOW_VIDEO_STATUS_URL,
        api_key,
        {"requestId": request_id},
        SILICONFLOW_VIDEO_STATUS_TIMEOUT_SECONDS,
    )

    if status < 200 or status >= 300:
        raise _siliconflow_provider_error(status, data, meta)

    if not isinstance(data, dict):
        raise ApiError(502, "VIDEO_STATUS_INVALID_RESPONSE", "SiliconFlow 视频任务状态接口返回了无法识别的响应。")

    provider_status = data.get("status")

    if not isinstance(provider_status, str) or not provider_status:
        raise ApiError(502, "VIDEO_STATUS_INVALID_RESPONSE", "SiliconFlow 视频任务状态接口没有返回 status。")

    return provider_status, data, meta


def _video_job_elapsed_seconds(job: dict) -> float:
    submitted_at = job.get("submitted_at")

    if not isinstance(submitted_at, str) or not submitted_at:
        return 0.0

    try:
        started = datetime.fromisoformat(submitted_at.replace("Z", "+00:00"))
    except ValueError:
        return 0.0

    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)

    return max(0.0, (datetime.now(timezone.utc) - started.astimezone(timezone.utc)).total_seconds())


def _video_error_record(
    code: str,
    message: str,
    *,
    at: str,
    provider_http_status: int | None = None,
) -> dict:
    record = {
        "code": code,
        "message": message,
        "at": at,
    }

    if provider_http_status is not None:
        record["provider_status"] = int(provider_http_status)

    return record


def _detect_video_media_type(data: bytes) -> str | None:
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return "video/mp4"

    if data[:4] == b"\x1aE\xdf\xa3":
        return "video/webm"

    return None


def _download_generated_video(url: str) -> tuple[bytes, str, str]:
    if not isinstance(url, str) or not url.startswith("https://"):
        raise ApiError(502, "VIDEO_DOWNLOAD_FAILED", "SiliconFlow 返回的视频地址无效。")

    request = urllib.request.Request(
        url,
        headers={
            "Accept": "video/mp4,video/webm,video/*;q=0.8",
            "User-Agent": "ai-creative-workbench/0.6",
        },
        method="GET",
    )

    try:
        with urllib.request.build_opener().open(request, timeout=SILICONFLOW_VIDEO_DOWNLOAD_TIMEOUT_SECONDS) as response:
            content_type = response.headers.get_content_type() or ""
            video_bytes = response.read(SILICONFLOW_VIDEO_MAX_DOWNLOAD_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise ApiError(
            502,
            "VIDEO_DOWNLOAD_FAILED",
            f"下载 SiliconFlow 生成的视频失败（HTTP {error.code}）。",
            provider_status=error.code,
        ) from None
    except (TimeoutError, socket.timeout):
        raise ApiError(504, "VIDEO_DOWNLOAD_FAILED", "下载 SiliconFlow 生成的视频超时，请重试。") from None
    except (urllib.error.URLError, OSError):
        raise ApiError(502, "VIDEO_DOWNLOAD_FAILED", "无法下载 SiliconFlow 生成的视频，请检查网络后重试。") from None

    if len(video_bytes) > SILICONFLOW_VIDEO_MAX_DOWNLOAD_BYTES:
        raise ApiError(502, "VIDEO_DOWNLOAD_FAILED", "SiliconFlow 生成的视频超过本地大小限制。")

    if not video_bytes:
        raise ApiError(502, "VIDEO_DOWNLOAD_FAILED", "SiliconFlow 返回了空的视频文件。")

    media_type = _detect_video_media_type(video_bytes)

    if media_type is None and content_type in {"video/mp4", "video/webm"}:
        media_type = content_type

    if media_type is None:
        raise ApiError(502, "VIDEO_DOWNLOAD_FAILED", "SiliconFlow 返回的下载内容不是有效的 MP4/WebM 视频。")

    return video_bytes, media_type, content_type


def _save_video_output_file(
    style_key: str,
    request_id: str,
    video_bytes: bytes,
    media_type: str,
    saved_at: str,
) -> dict:
    extension = {"video/mp4": ".mp4", "video/webm": ".webm"}.get(media_type)

    if extension is None:
        raise ApiError(502, "VIDEO_SAVE_FAILED", "视频文件格式不受支持。")

    if not isinstance(video_bytes, (bytes, bytearray)) or not video_bytes:
        raise ApiError(502, "VIDEO_SAVE_FAILED", "视频文件内容为空。")

    OUTPUT_VIDEO_DIR.mkdir(parents=True, exist_ok=True)
    short_request = "".join(character for character in request_id if character.isalnum())[:12] or uuid.uuid4().hex[:8]
    timestamp = datetime.now(BEIJING_TIMEZONE).strftime("%Y%m%d-%H%M%S")
    base_name = f"{style_key}-{timestamp}-{short_request}"
    file_name = f"{base_name}{extension}"
    file_path = OUTPUT_VIDEO_DIR / file_name

    if file_path.exists():
        file_name = f"{base_name}-{uuid.uuid4().hex[:6]}{extension}"
        file_path = OUTPUT_VIDEO_DIR / file_name

    temporary = file_path.with_name(f"{file_name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")

    try:
        temporary.write_bytes(bytes(video_bytes))
        os.replace(temporary, file_path)
    except OSError as error:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise ApiError(500, "VIDEO_SAVE_FAILED", f"保存视频文件失败：{error}") from None

    digest = hashlib.sha256(video_bytes).hexdigest()
    relative_path = file_path.relative_to(ROOT).as_posix()
    return {
        "file": file_name,
        "relative_path": relative_path,
        "url": f"/api/video/file?v={digest[:16]}",
        "media_type": media_type,
        "bytes": len(video_bytes),
        "saved_at": saved_at,
        "sha256": digest,
    }


def _video_update_active_job(request_id: str, mutate) -> dict | None:
    with VIDEO_STATE_LOCK:
        state = _load_video_state_unlocked()
        job = state.get("job") if isinstance(state.get("job"), dict) else None

        if not isinstance(job, dict) or job.get("request_id") != request_id:
            return None

        if job.get("status") not in {"queued", "processing"}:
            return None

        now = _utc_now_iso()
        mutate(state, job, now)
        state["updatedAt"] = now
        _write_video_state_unlocked(state)
        return json.loads(json.dumps(state, ensure_ascii=False))


def _record_video_progress(request_id: str, provider_status: str, mapped_status: str) -> dict | None:
    def mutate(state: dict, job: dict, now: str) -> None:
        job["status"] = mapped_status
        job["provider_status"] = provider_status
        job["last_checked_at"] = now
        poll = job.setdefault("poll", {"attempts": 0, "consecutive_errors": 0, "last_error": None})
        poll["attempts"] = _safe_non_negative_int(poll.get("attempts")) + 1
        poll["consecutive_errors"] = 0
        poll["last_error"] = None

    return _video_update_active_job(request_id, mutate)


def _fail_video_job(
    request_id: str,
    code: str,
    message: str,
    *,
    provider_status: str | None = None,
    provider_reason: str = "",
    provider_http_status: int | None = None,
    count_attempt: bool = True,
) -> dict | None:
    def mutate(state: dict, job: dict, now: str) -> None:
        job["status"] = "failed"
        job["finished_at"] = now
        job["last_checked_at"] = now
        job["error"] = _video_error_record(
            code,
            message,
            at=now,
            provider_http_status=provider_http_status,
        )
        job["provider_reason"] = provider_reason

        if provider_status is not None:
            job["provider_status"] = provider_status

        poll = job.setdefault("poll", {"attempts": 0, "consecutive_errors": 0, "last_error": None})

        if count_attempt:
            poll["attempts"] = _safe_non_negative_int(poll.get("attempts")) + 1

    return _video_update_active_job(request_id, mutate)


def _record_video_poll_error(request_id: str, error: ApiError) -> dict | None:
    transient_codes = {
        "SILICONFLOW_TIMEOUT",
        "SILICONFLOW_UNAVAILABLE",
        "SILICONFLOW_SERVICE_ERROR",
        "SILICONFLOW_PROVIDER_RATE_LIMITED",
    }
    terminal = error.code not in transient_codes

    def mutate(state: dict, job: dict, now: str) -> None:
        poll = job.setdefault("poll", {"attempts": 0, "consecutive_errors": 0, "last_error": None})
        attempts = _safe_non_negative_int(poll.get("attempts")) + 1
        consecutive_errors = _safe_non_negative_int(poll.get("consecutive_errors")) + 1
        poll["attempts"] = attempts
        poll["consecutive_errors"] = consecutive_errors
        poll["last_error"] = {
            "code": error.code,
            "message": error.message,
            "provider_status": error.provider_status,
            "at": now,
        }
        job["last_checked_at"] = now

        if terminal or consecutive_errors >= SILICONFLOW_VIDEO_STATUS_MAX_ERRORS:
            job["status"] = "failed"
            job["finished_at"] = now
            failure_code = error.code if terminal else "VIDEO_STATUS_POLL_FAILED"
            failure_message = error.message

            if not terminal:
                failure_message = (
                    f"连续 {consecutive_errors} 次查询视频任务状态失败：{error.message}"
                )

            job["error"] = _video_error_record(
                failure_code,
                failure_message,
                at=now,
                provider_http_status=error.provider_status,
            )
            job["provider_reason"] = error.message

    return _video_update_active_job(request_id, mutate)


def _poll_video_job_once(request_id: str) -> None:
    state = _load_video_state()
    job = state.get("job") if isinstance(state.get("job"), dict) else None

    if not isinstance(job, dict) or job.get("request_id") != request_id:
        return

    if job.get("status") not in {"queued", "processing"}:
        return

    if _video_job_elapsed_seconds(job) > SILICONFLOW_VIDEO_POLL_TIMEOUT_SECONDS:
        _fail_video_job(
            request_id,
            "VIDEO_JOB_TIMEOUT",
            "视频生成任务超过本地等待时限仍未完成，请稍后重新生成。",
            provider_reason="本地等待超时",
            count_attempt=False,
        )
        return

    api_key = _siliconflow_api_key()

    if not api_key:
        _record_video_poll_error(
            request_id,
            ApiError(
                503,
                "SILICONFLOW_API_KEY_MISSING",
                "尚未配置 SILICONFLOW_API_KEY，无法查询视频任务状态。",
            ),
        )
        return

    try:
        provider_status, data, _meta = _call_siliconflow_video_status(api_key, request_id)
    except ApiError as error:
        _record_video_poll_error(request_id, error)
        return
    except Exception as error:  # noqa: BLE001
        _record_video_poll_error(
            request_id,
            ApiError(500, "VIDEO_STATUS_POLL_FAILED", f"查询视频任务状态出现内部错误：{error}"),
        )
        return

    if provider_status in {"InQueue", "InProgress"}:
        mapped_status = "queued" if provider_status == "InQueue" else "processing"
        _record_video_progress(request_id, provider_status, mapped_status)
        return

    if provider_status == "Failed":
        reason = data.get("reason") if isinstance(data.get("reason"), str) else ""
        reason = " ".join(reason.split()).strip()
        message = reason or "模型服务报告视频生成失败，但未提供具体原因。"
        _fail_video_job(
            request_id,
            "VIDEO_PROVIDER_FAILED",
            message,
            provider_status="Failed",
            provider_reason=reason,
        )
        return

    if provider_status != "Succeed":
        _fail_video_job(
            request_id,
            "VIDEO_PROVIDER_STATUS_INVALID",
            f"模型服务返回了无法识别的视频任务状态：{provider_status}。",
            provider_status=provider_status,
            provider_reason=provider_status,
        )
        return

    results = data.get("results") if isinstance(data.get("results"), dict) else {}
    videos = results.get("videos") if isinstance(results.get("videos"), list) else []
    video_url = None

    for item in videos:
        if isinstance(item, dict) and isinstance(item.get("url"), str) and item["url"]:
            video_url = item["url"]
            break

    if not isinstance(video_url, str) or not video_url.startswith("https://"):
        _fail_video_job(
            request_id,
            "VIDEO_RESULT_MISSING",
            "模型服务返回成功，但没有可下载的视频地址。",
            provider_status="Succeed",
        )
        return

    style_key = job.get("style") if job.get("style") in POSTER_STYLES else None

    if style_key is None:
        _fail_video_job(
            request_id,
            "VIDEO_RESULT_MISSING",
            "视频任务缺少所选海报风格，无法保存成品。",
            provider_status="Succeed",
        )
        return

    try:
        video_bytes, media_type, _content_type = _download_generated_video(video_url)
    except ApiError as error:
        _fail_video_job(
            request_id,
            error.code,
            error.message,
            provider_status="Succeed",
            provider_http_status=error.provider_status,
        )
        return

    saved_at = _utc_now_iso()

    try:
        file_info = _save_video_output_file(style_key, request_id, video_bytes, media_type, saved_at)
    except ApiError as error:
        _fail_video_job(
            request_id,
            error.code,
            error.message,
            provider_status="Succeed",
        )
        return

    provider_info = {}

    if "seed" in results:
        provider_info["seed"] = results.get("seed")

    if isinstance(results.get("timings"), dict):
        provider_info["timings"] = results.get("timings")

    def mutate(state: dict, job: dict, now: str) -> None:
        job["status"] = "succeeded"
        job["provider_status"] = "Succeed"
        job["provider_reason"] = ""
        job["finished_at"] = now
        job["last_checked_at"] = now
        job["provider"] = provider_info
        job["error"] = None
        poll = job.setdefault("poll", {"attempts": 0, "consecutive_errors": 0, "last_error": None})
        poll["attempts"] = _safe_non_negative_int(poll.get("attempts")) + 1
        poll["consecutive_errors"] = 0
        poll["last_error"] = None
        state["output"] = {
            "request_id": request_id,
            "style": style_key,
            "style_name": POSTER_STYLES[style_key]["name"],
            "prompt": job.get("prompt"),
            "params": job.get("params"),
            "provider_status": "Succeed",
            "provider": provider_info,
            **file_info,
        }

    _video_update_active_job(request_id, mutate)


def _video_poll_loop(request_id: str) -> None:
    try:
        while True:
            state = _load_video_state()
            job = state.get("job") if isinstance(state.get("job"), dict) else None

            if (
                not isinstance(job, dict)
                or job.get("request_id") != request_id
                or job.get("status") not in {"queued", "processing"}
            ):
                return

            try:
                _poll_video_job_once(request_id)
            except Exception as error:  # noqa: BLE001 - 轮询线程必须保持到超时或失败
                print(f"视频任务轮询出现内部错误：{error}", file=sys.stderr, flush=True)
                _record_video_poll_error(
                    request_id,
                    ApiError(500, "VIDEO_STATUS_POLL_FAILED", f"视频任务轮询出现内部错误：{error}"),
                )

            state = _load_video_state()
            job = state.get("job") if isinstance(state.get("job"), dict) else None

            if (
                not isinstance(job, dict)
                or job.get("request_id") != request_id
                or job.get("status") not in {"queued", "processing"}
            ):
                return

            if _video_job_elapsed_seconds(job) > SILICONFLOW_VIDEO_POLL_TIMEOUT_SECONDS:
                _fail_video_job(
                    request_id,
                    "VIDEO_JOB_TIMEOUT",
                    "视频生成任务超过本地等待时限仍未完成，请稍后重新生成。",
                    provider_reason="本地等待超时",
                    count_attempt=False,
                )
                return

            time.sleep(max(0.2, float(SILICONFLOW_VIDEO_POLL_INTERVAL_SECONDS)))
    finally:
        with VIDEO_POLLER_LOCK:
            thread = VIDEO_POLLERS.get(request_id)

            if thread is threading.current_thread():
                VIDEO_POLLERS.pop(request_id, None)


def _start_video_poller(request_id: str) -> bool:
    with VIDEO_POLLER_LOCK:
        existing = VIDEO_POLLERS.get(request_id)

        if existing is not None and existing.is_alive():
            return False

        thread = threading.Thread(
            target=_video_poll_loop,
            args=(request_id,),
            name=f"video-poller-{request_id[:12]}",
            daemon=True,
        )
        VIDEO_POLLERS[request_id] = thread
        thread.start()
        return True


def _resume_active_video_job() -> None:
    try:
        state = _load_video_state()
    except Exception:  # noqa: BLE001
        return

    job = state.get("job") if isinstance(state.get("job"), dict) else None
    request_id = job.get("request_id") if isinstance(job, dict) else None

    if isinstance(request_id, str) and request_id and _video_job_is_active(job):
        _start_video_poller(request_id)


def _start_video_generation(prompt_value: object | None = None) -> dict:
    with VIDEO_SUBMIT_LOCK:
        state = _load_video_state()
        active_job = state.get("job") if isinstance(state.get("job"), dict) else {}

        if _video_job_is_active(active_job):
            raise ApiError(
                409,
                "VIDEO_JOB_ACTIVE",
                "已有一个视频任务正在生成中，请等待完成后再试。",
            )

        selection = state.get("selection") if isinstance(state.get("selection"), dict) else {}
        style_key = selection.get("style")

        if style_key not in POSTER_STYLES:
            raise ApiError(409, "VIDEO_PREREQUISITES_MISSING", "请先选择一款海报作为视频素材。")

        if prompt_value is None:
            prompt_value = selection.get("prompt")

        prompt = _clean_video_prompt(prompt_value)
        stale_reasons = _video_selection_reasons(state, verify_base_hash=True)

        if stale_reasons:
            detail = "；".join(reason["message"] for reason in stale_reasons)
            raise ApiError(
                409,
                "VIDEO_SELECTION_STALE",
                f"当前视频素材已失效：{detail}",
            )

        reference = selection.get("reference_image") if isinstance(selection.get("reference_image"), dict) else {}
        reference_path = _resolve_video_reference_path(reference)

        if reference_path is None or not reference_path.is_file():
            raise ApiError(
                409,
                "VIDEO_PREREQUISITES_MISSING",
                "视频首帧参考图文件缺失，请重新选择视频素材。",
            )

        try:
            reference_bytes = reference_path.read_bytes()
        except OSError as error:
            raise ApiError(500, "VIDEO_PREREQUISITES_MISSING", f"读取视频首帧参考图失败：{error}") from None

        if hashlib.sha256(reference_bytes).hexdigest() != reference.get("sha256"):
            raise ApiError(
                409,
                "VIDEO_SELECTION_STALE",
                "视频首帧参考图内容已变化，请重新选择视频素材。",
            )

        api_key = _siliconflow_api_key()

        if not api_key:
            raise ApiError(
                503,
                "SILICONFLOW_API_KEY_MISSING",
                "尚未配置 SILICONFLOW_API_KEY。请在项目根目录 .env 中配置后重试。",
            )

        started_at = _utc_now_iso()
        prompt_changed = selection.get("prompt") != prompt
        params = {
            "model": SILICONFLOW_VIDEO_MODEL,
            "duration": SILICONFLOW_VIDEO_DURATION,
            "resolution": SILICONFLOW_VIDEO_RESOLUTION,
            "ratio": SILICONFLOW_VIDEO_RATIO,
        }

        with VIDEO_STATE_LOCK:
            fresh_state = _load_video_state_unlocked()
            fresh_job = fresh_state.get("job") if isinstance(fresh_state.get("job"), dict) else {}
            fresh_selection = fresh_state.get("selection") if isinstance(fresh_state.get("selection"), dict) else {}

            if _video_job_is_active(fresh_job):
                raise ApiError(409, "VIDEO_JOB_ACTIVE", "已有一个视频任务正在生成中，请等待完成后再试。")

            if fresh_selection.get("style") != style_key:
                raise ApiError(409, "VIDEO_SELECTION_STALE", "视频素材已更换，请重新选择后再提交。")

            fresh_selection["prompt"] = prompt

            if prompt_changed:
                fresh_selection["prompt_source"] = "user"
                fresh_selection["prompt_updated_at"] = _utc_now_iso()

            fresh_state["selection"] = fresh_selection
            fresh_state["updatedAt"] = _utc_now_iso()
            _write_video_state_unlocked(fresh_state)

        reference_data_url = (
            f"data:{reference.get('media_type') or 'image/png'};base64,"
            + base64.b64encode(reference_bytes).decode("ascii")
        )
        provider_payload = {
            "model": SILICONFLOW_VIDEO_MODEL,
            "prompt": prompt,
            "duration": SILICONFLOW_VIDEO_DURATION,
            "resolution": SILICONFLOW_VIDEO_RESOLUTION,
            "ratio": SILICONFLOW_VIDEO_RATIO,
            "images": [
                {
                    "url": reference_data_url,
                    "role": "first_frame",
                }
            ],
        }

        try:
            request_id, _submit_data, _submit_meta = _call_siliconflow_video_submit(api_key, provider_payload)
        except ApiError as error:
            finished_at = _utc_now_iso()

            with VIDEO_STATE_LOCK:
                failed_state = _load_video_state_unlocked()
                failed_job = failed_state.get("job") if isinstance(failed_state.get("job"), dict) else _empty_video_job()

                if not _video_job_is_active(failed_job):
                    failed_job = {
                        **_empty_video_job(),
                        "status": "failed",
                        "error": _video_error_record(
                            error.code,
                            error.message,
                            at=finished_at,
                            provider_http_status=error.provider_status,
                        ),
                        "style": style_key,
                        "style_name": POSTER_STYLES[style_key]["name"],
                        "prompt": prompt,
                        "base_image": selection.get("base_image"),
                        "reference_image": reference,
                        "params": params,
                        "submitted_at": started_at,
                        "finished_at": finished_at,
                        "last_checked_at": finished_at,
                        "provider_reason": error.message,
                    }
                    failed_state["job"] = failed_job
                    failed_state["updatedAt"] = finished_at
                    _write_video_state_unlocked(failed_state)

            raise

        submitted_at = _utc_now_iso()
        job = {
            **_empty_video_job(),
            "status": "queued",
            "request_id": request_id,
            "provider_status": None,
            "provider_reason": "",
            "style": style_key,
            "style_name": POSTER_STYLES[style_key]["name"],
            "prompt": prompt,
            "base_image": selection.get("base_image"),
            "reference_image": reference,
            "params": params,
            "submitted_at": submitted_at,
        }

        with VIDEO_STATE_LOCK:
            active_state = _load_video_state_unlocked()
            active_state["job"] = job
            active_state["updatedAt"] = submitted_at
            _write_video_state_unlocked(active_state)

        _start_video_poller(request_id)
        return active_state


def _parse_video_byte_range(value: object, size: int) -> tuple[int, int] | None:
    if not isinstance(value, str) or not value.strip():
        return None

    if size <= 0:
        raise ValueError("empty file")

    header = value.strip()

    if not header.lower().startswith("bytes=") or "," in header:
        raise ValueError("unsupported range")

    spec = header[6:].strip()

    if "-" not in spec:
        raise ValueError("invalid range")

    start_text, end_text = spec.split("-", 1)

    if not start_text and not end_text:
        raise ValueError("invalid range")

    try:
        if not start_text:
            suffix = int(end_text)

            if suffix <= 0:
                raise ValueError("invalid suffix")

            start = max(0, size - suffix)
            end = size - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text else size - 1
    except ValueError as error:
        raise ValueError("invalid range") from error

    if start < 0 or end < start or start >= size:
        raise ValueError("unsatisfiable range")

    end = min(end, size - 1)
    return start, end


def _is_public_static_path(raw_path: str) -> bool:
    """静态服务只公开 index.html 与 assets/ 下的文件。

    .runtime/ 的识别桥接发现文件、项目源码与测试文件不能通过 HTTP 读取。
    """
    decoded = urllib.parse.unquote(raw_path).replace("\\", "/")

    if "\x00" in decoded:
        return False

    segments = [segment for segment in decoded.split("/") if segment]

    if any(segment in {".", ".."} or segment.startswith(".") for segment in segments):
        return False

    normalized = posixpath.normpath(decoded)

    if normalized in {"/", "/index.html"}:
        return True

    if not normalized.startswith("/assets/"):
        return False

    if decoded.endswith("/"):
        return False

    return True


# ---------------------------------------------------------------------------
# HTTP 服务器
# ---------------------------------------------------------------------------


class WorkbenchServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows 上 SO_REUSEADDR 可能允许端口被重复绑定，因此禁用复用并让占用错误正常暴露。
    allow_reuse_address = os.name != "nt"


class WorkbenchRequestHandler(SimpleHTTPRequestHandler):
    server_version = "AICreativeWorkbench/0.6"
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".mjs": "text/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
    }

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        super().end_headers()

    def _path(self) -> str:
        return urllib.parse.urlsplit(self.path).path

    def _send_json(self, status: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(int(status))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()

        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_api_error(self, error: ApiError) -> None:
        error_payload = {"code": error.code, "message": error.message}

        if error.provider_status is not None:
            error_payload["providerStatus"] = error.provider_status

        self._send_json(
            error.status,
            {"ok": False, "error": error_payload},
        )

    def _send_method_not_allowed(self, allow: str) -> None:
        body = json.dumps(
            {"ok": False, "error": {"code": "METHOD_NOT_ALLOWED", "message": "请求方法不被支持。"}},
            ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
        self.send_header("Allow", allow)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()

        if self.command != "HEAD":
            self.wfile.write(body)

    def _read_json_body(self, max_bytes: int) -> dict:
        raw_length = self.headers.get("Content-Length")

        if raw_length is None:
            raise ApiError(411, "LENGTH_REQUIRED", "请求缺少 Content-Length。")

        try:
            length = int(raw_length)
        except ValueError:
            raise ApiError(400, "INVALID_REQUEST", "Content-Length 无效。") from None

        if length <= 0:
            raise ApiError(400, "INVALID_REQUEST", "请求体不能为空。")

        if length > max_bytes:
            raise ApiError(413, "REQUEST_TOO_LARGE", "请求内容过大。")

        raw_body = self.rfile.read(length)

        if len(raw_body) != length:
            raise ApiError(400, "INVALID_REQUEST", "请求体读取不完整。")

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "INVALID_JSON", "请求体不是有效的 JSON。") from None

        if not isinstance(payload, dict):
            raise ApiError(400, "INVALID_JSON", "请求体必须是 JSON 对象。")

        return payload

    def _handle_promo_draft(self) -> None:
        try:
            payload = self._read_json_body(MAX_PROFILE_BODY_BYTES)
            product = _normalize_profile_product_fields(payload.get("product"), confirmed=False)

            if not any(item["value"] for item in product.values()):
                raise ApiError(
                    400,
                    "NO_PRODUCT_INFO",
                    "没有可用于生成宣传初稿的产品信息，请先识别或填写产品信息。",
                )

            result = _request_promo_draft(product)
            self._send_json(HTTPStatus.OK, result)
        except ApiError as error:
            self._send_api_error(error)
        except Exception as error:  # noqa: BLE001
            self.log_error("处理宣传初稿请求时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "INTERNAL_ERROR", "宣传初稿服务内部错误，请稍后重试。"))

    def _handle_posters_get(self) -> None:
        try:
            self._send_json(HTTPStatus.OK, workbench_service.get_poster_state())
        except Exception as error:  # noqa: BLE001
            self.log_error("读取海报状态时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "POSTER_STATE_IO_ERROR", "读取海报状态失败，请稍后重试。"))

    def _handle_poster_image_get(self) -> None:
        try:
            parsed = urllib.parse.urlsplit(self.path)
            query = urllib.parse.parse_qs(parsed.query)
            style_key = (query.get("style") or [""])[0]
            kind = (query.get("kind") or ["base"])[0]

            if style_key not in POSTER_STYLES:
                raise ApiError(400, "INVALID_POSTER_STYLE", "未知的海报风格。")

            if kind not in {"base", "poster"}:
                raise ApiError(400, "INVALID_POSTER_KIND", "未知的海报图片类型。")

            image_bytes, media_type = _resolve_poster_image(style_key, kind)
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", media_type)
            self.send_header("Content-Length", str(len(image_bytes)))
            self.end_headers()

            if self.command != "HEAD":
                self.wfile.write(image_bytes)
        except ApiError as error:
            self._send_api_error(error)
        except Exception as error:  # noqa: BLE001
            self.log_error("读取海报图片时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "POSTER_STATE_IO_ERROR", "读取海报图片失败，请稍后重试。"))

    def _handle_poster_generate(self) -> None:
        style_key = None

        try:
            payload = self._read_json_body(MAX_PROFILE_BODY_BYTES)
            style_key = payload.get("style")

            if not isinstance(style_key, str) or style_key not in POSTER_STYLES:
                raise ApiError(400, "INVALID_POSTER_STYLE", "未知的海报风格。")

            result = _generate_poster_for_style(style_key)
            self._send_json(HTTPStatus.OK, result)
        except ApiError as error:
            error_payload = {"code": error.code, "message": error.message}

            if error.provider_status is not None:
                error_payload["providerStatus"] = error.provider_status

            response = {
                "ok": False,
                "error": error_payload,
                "style": style_key if isinstance(style_key, str) else None,
            }

            try:
                response["posters"] = _load_poster_state()
                response["generation"] = _poster_generation_summary()
            except Exception:  # noqa: BLE001
                pass

            self._send_json(error.status, response)
        except Exception as error:  # noqa: BLE001
            self.log_error("处理海报生成请求时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "INTERNAL_ERROR", "海报生成服务内部错误，请稍后重试。"))

    def _handle_poster_typeset(self) -> None:
        style_key = None

        try:
            payload = self._read_json_body(MAX_PROFILE_BODY_BYTES)
            style_key = payload.get("style")

            if not isinstance(style_key, str) or style_key not in POSTER_STYLES:
                raise ApiError(400, "INVALID_POSTER_STYLE", "未知的海报风格。")

            result = workbench_service.typeset_poster(style_key)
            self._send_json(HTTPStatus.OK, result)
        except ApiError as error:
            error_payload = {"code": error.code, "message": error.message}

            if error.provider_status is not None:
                error_payload["providerStatus"] = error.provider_status

            response = {
                "ok": False,
                "error": error_payload,
                "style": style_key if isinstance(style_key, str) else None,
            }

            try:
                response["posters"] = _load_poster_state()
                response["generation"] = _poster_generation_summary()
            except Exception:  # noqa: BLE001
                pass

            self._send_json(error.status, response)
        except Exception as error:  # noqa: BLE001
            self.log_error("处理海报文字排版请求时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "INTERNAL_ERROR", "海报文字排版服务内部错误，请稍后重试。"))

    def _send_video_error(self, error: ApiError, style_key: str | None = None) -> None:
        error_payload = {"code": error.code, "message": error.message}

        if error.provider_status is not None:
            error_payload["providerStatus"] = error.provider_status

        response = {
            "ok": False,
            "error": error_payload,
        }

        if style_key is not None:
            response["style"] = style_key

        try:
            response["video"] = _video_state_for_api(_load_video_state())
            response["generation"] = _video_generation_summary()
        except Exception:  # noqa: BLE001
            pass

        self._send_json(error.status, response)

    def _handle_video_get(self) -> None:
        try:
            self._send_json(HTTPStatus.OK, workbench_service.query_video_status())
        except ApiError as error:
            self._send_video_error(error)
        except Exception as error:  # noqa: BLE001
            self.log_error("读取视频状态时发生内部错误：%s", error)
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {
                    "ok": False,
                    "error": {
                        "code": "VIDEO_STATE_IO_ERROR",
                        "message": "读取视频状态失败，请稍后重试。",
                    },
                },
            )

    def _handle_video_select(self) -> None:
        style_key = None

        try:
            payload = self._read_json_body(MAX_PROFILE_BODY_BYTES)
            style_key = payload.get("style")

            if not isinstance(style_key, str) or style_key not in POSTER_STYLES:
                raise ApiError(400, "INVALID_POSTER_STYLE", "未知的海报风格。")

            state = _select_video_source(style_key)
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "video": _video_state_for_api(state),
                    "generation": _video_generation_summary(),
                },
            )
        except ApiError as error:
            self._send_video_error(error, style_key if isinstance(style_key, str) else None)
        except Exception as error:  # noqa: BLE001
            self.log_error("选择视频素材时发生内部错误：%s", error)
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {
                    "ok": False,
                    "error": {
                        "code": "VIDEO_SELECT_FAILED",
                        "message": "选择视频素材失败，请稍后重试。",
                    },
                },
            )

    def _handle_video_prompt_put(self) -> None:
        try:
            payload = self._read_json_body(MAX_PROFILE_BODY_BYTES)

            if "prompt" not in payload:
                raise ApiError(400, "INVALID_VIDEO_PROMPT", "请求缺少视频提示词 prompt。")

            state = _save_video_prompt(payload.get("prompt"))
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "video": _video_state_for_api(state),
                    "generation": _video_generation_summary(),
                },
            )
        except ApiError as error:
            self._send_video_error(error)
        except Exception as error:  # noqa: BLE001
            self.log_error("保存视频提示词时发生内部错误：%s", error)
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {
                    "ok": False,
                    "error": {
                        "code": "VIDEO_PROMPT_SAVE_FAILED",
                        "message": "保存视频提示词失败，请稍后重试。",
                    },
                },
            )

    def _handle_video_generate(self) -> None:
        try:
            payload = self._read_json_body(MAX_PROFILE_BODY_BYTES)
            prompt_value = payload.get("prompt") if "prompt" in payload else None
            self._send_json(HTTPStatus.OK, workbench_service.submit_video(prompt_value))
        except ApiError as error:
            self._send_video_error(error)
        except Exception as error:  # noqa: BLE001
            self.log_error("提交视频生成任务时发生内部错误：%s", error)
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {
                    "ok": False,
                    "error": {
                        "code": "VIDEO_GENERATION_FAILED",
                        "message": "提交视频生成任务失败，请稍后重试。",
                    },
                },
            )

    def _handle_video_reference_get(self) -> None:
        try:
            state = _load_video_state()
            selection = state.get("selection") if isinstance(state.get("selection"), dict) else {}
            reference = selection.get("reference_image") if isinstance(selection.get("reference_image"), dict) else None
            file_path = _resolve_video_reference_path(reference)

            if file_path is None or not file_path.is_file():
                raise ApiError(404, "VIDEO_REFERENCE_NOT_FOUND", "视频首帧参考图不存在。")

            try:
                image_bytes = file_path.read_bytes()
            except OSError as error:
                raise ApiError(500, "VIDEO_STATE_IO_ERROR", f"读取视频首帧参考图失败：{error}") from None

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", str(reference.get("media_type") or "image/png"))
            self.send_header("Content-Length", str(len(image_bytes)))
            self.end_headers()

            if self.command != "HEAD":
                self.wfile.write(image_bytes)
        except ApiError as error:
            self._send_api_error(error)
        except Exception as error:  # noqa: BLE001
            self.log_error("读取视频首帧参考图时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "VIDEO_STATE_IO_ERROR", "读取视频首帧参考图失败，请稍后重试。"))

    def _handle_video_file_get(self) -> None:
        try:
            state = _load_video_state()
            output = state.get("output") if isinstance(state.get("output"), dict) else None

            if not isinstance(output, dict):
                raise ApiError(404, "VIDEO_FILE_NOT_FOUND", "尚无已生成的视频文件。")

            file_name = output.get("file")

            if not isinstance(file_name, str) or Path(file_name).name != file_name:
                raise ApiError(404, "VIDEO_FILE_NOT_FOUND", "视频文件记录无效。")

            file_path = OUTPUT_VIDEO_DIR / file_name

            try:
                resolved_dir = OUTPUT_VIDEO_DIR.resolve()
                resolved_file = file_path.resolve()
            except OSError:
                raise ApiError(404, "VIDEO_FILE_NOT_FOUND", "视频文件记录无效。") from None

            if resolved_dir not in resolved_file.parents or not resolved_file.is_file():
                raise ApiError(404, "VIDEO_FILE_NOT_FOUND", "视频文件不存在。")

            try:
                size = resolved_file.stat().st_size
            except OSError as error:
                raise ApiError(500, "VIDEO_STATE_IO_ERROR", f"读取视频文件失败：{error}") from None

            if size <= 0:
                raise ApiError(404, "VIDEO_FILE_NOT_FOUND", "视频文件为空。")

            range_header = self.headers.get("Range")
            parsed_range = None

            if range_header:
                try:
                    parsed_range = _parse_video_byte_range(range_header, size)
                except ValueError:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return

            if parsed_range is None:
                start = 0
                end = size - 1
                status = HTTPStatus.OK
                content_length = size
            else:
                start, end = parsed_range
                status = HTTPStatus.PARTIAL_CONTENT
                content_length = end - start + 1

            media_type = str(output.get("media_type") or "video/mp4")
            self.send_response(status)
            self.send_header("Content-Type", media_type)
            self.send_header("Content-Length", str(content_length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Disposition", f'inline; filename="{file_name}"')

            if parsed_range is not None:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")

            self.end_headers()

            if self.command == "HEAD":
                return

            with resolved_file.open("rb") as stream:
                stream.seek(start)
                remaining = content_length

                while remaining > 0:
                    chunk = stream.read(min(64 * 1024, remaining))

                    if not chunk:
                        break

                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except ApiError as error:
            self._send_api_error(error)
        except Exception as error:  # noqa: BLE001
            self.log_error("读取视频文件时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "VIDEO_STATE_IO_ERROR", "读取视频文件失败，请稍后重试。"))

    def _handle_video_delete(self) -> None:
        try:
            state = _reset_video_state()
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "video": _video_state_for_api(state),
                    "generation": _video_generation_summary(),
                },
            )
        except ApiError as error:
            self._send_video_error(error)
        except Exception as error:  # noqa: BLE001
            self.log_error("重置视频记录时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "VIDEO_STATE_IO_ERROR", "重置视频记录失败，请稍后重试。"))

    def _handle_posters_delete(self) -> None:
        try:
            with POSTER_GENERATION_LOCK:
                with POSTER_STATE_LOCK:
                    _delete_poster_files()

            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "posters": _empty_poster_state(),
                    "generation": _poster_generation_summary(),
                },
            )
        except ApiError as error:
            self._send_api_error(error)
        except Exception as error:  # noqa: BLE001
            self.log_error("清空海报状态时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "POSTER_STATE_IO_ERROR", "清空海报状态失败，请稍后重试。"))

    def _handle_product_profile_get(self) -> None:
        try:
            with PROFILE_LOCK:
                profile = _load_profile_unlocked()
            self._send_json(HTTPStatus.OK, {"ok": True, "profile": profile})
        except Exception as error:  # noqa: BLE001
            self.log_error("读取产品资料时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "PROFILE_IO_ERROR", "读取产品资料失败，请稍后重试。"))

    def _handle_product_profile_put(self) -> None:
        try:
            payload = self._read_json_body(MAX_PROFILE_BODY_BYTES)

            with PROFILE_LOCK:
                current = _load_profile_unlocked()
                now = _utc_now_iso()
                normalized = _normalize_profile_update(payload, current, now)
                profile = {
                    **current,
                    **normalized,
                    "version": PROFILE_VERSION,
                    "revision": int(current.get("revision") or 0) + 1,
                    "updatedAt": now,
                }
                _write_profile_unlocked(profile)

            self._send_json(HTTPStatus.OK, {"ok": True, "profile": profile})
        except ApiError as error:
            self._send_api_error(error)
        except Exception as error:  # noqa: BLE001
            self.log_error("保存产品资料时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "PROFILE_IO_ERROR", "保存产品资料失败，请稍后重试。"))

    def _handle_product_image_upload(self) -> None:
        try:
            payload = self._read_json_body(MAX_RECOGNITION_BODY_BYTES)
            image = _validate_image_payload(payload)
            width, height = _image_dimensions_from_payload(payload)
            now = _utc_now_iso()
            image_id = uuid.uuid4().hex
            metadata = {
                "id": image_id,
                "name": image["fileName"],
                "mediaType": image["mediaType"],
                "width": width,
                "height": height,
                "bytes": len(image["bytes"]),
                "storedAt": now,
                "url": f"/api/product-profile/image?v={image_id}",
            }

            with PROFILE_LOCK:
                profile = _load_profile_unlocked()
                RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
                temporary = PRODUCT_IMAGE_FILE.with_name(f"{PRODUCT_IMAGE_FILE.name}.{os.getpid()}.tmp")

                try:
                    temporary.write_bytes(image["bytes"])
                    os.replace(temporary, PRODUCT_IMAGE_FILE)
                except OSError as error:
                    try:
                        temporary.unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise ApiError(500, "PROFILE_IO_ERROR", f"保存产品图片失败：{error}") from None

                profile["image"] = metadata
                profile["originalRecognition"] = None
                profile["promoDraft"] = None
                profile["confirmedProduct"] = None
                profile["unified"] = None

                current_product = profile.get("currentProduct")

                if isinstance(current_product, dict):
                    for key in RECOGNITION_FIELD_KEYS:
                        item = current_product.get(key)
                        if isinstance(item, dict):
                            item["needsReview"] = False

                current_promo = profile.get("currentPromo")

                if not isinstance(current_promo, dict) or not any(
                    str(current_promo.get(key) or "").strip() for key in PROMO_FIELD_KEYS
                ):
                    profile["promoOwnership"] = "empty"

                profile["version"] = PROFILE_VERSION
                profile["revision"] = int(profile.get("revision") or 0) + 1
                profile["updatedAt"] = now
                _write_profile_unlocked(profile)

            self._send_json(HTTPStatus.OK, {"ok": True, "profile": profile})
        except ApiError as error:
            self._send_api_error(error)
        except Exception as error:  # noqa: BLE001
            self.log_error("保存产品图片时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "PROFILE_IO_ERROR", "保存产品图片失败，请稍后重试。"))

    def _handle_product_image_get(self) -> None:
        try:
            with PROFILE_LOCK:
                profile = _load_profile_unlocked()

            image = profile.get("image") if isinstance(profile.get("image"), dict) else None

            if image is None or not PRODUCT_IMAGE_FILE.is_file():
                raise ApiError(404, "IMAGE_NOT_FOUND", "尚未保存产品图片。")

            image_bytes = PRODUCT_IMAGE_FILE.read_bytes()
            media_type = str(image.get("mediaType") or "application/octet-stream")

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", media_type)
            self.send_header("Content-Length", str(len(image_bytes)))
            self.end_headers()

            if self.command != "HEAD":
                self.wfile.write(image_bytes)
        except ApiError as error:
            self._send_api_error(error)
        except OSError as error:
            self.log_error("读取产品图片时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "PROFILE_IO_ERROR", "读取产品图片失败，请稍后重试。"))

    def _handle_product_image_delete(self) -> None:
        try:
            with PROFILE_LOCK:
                profile = _load_profile_unlocked()
                has_image = isinstance(profile.get("image"), dict) or PRODUCT_IMAGE_FILE.exists()

                if has_image:
                    try:
                        PRODUCT_IMAGE_FILE.unlink(missing_ok=True)
                    except OSError as error:
                        raise ApiError(500, "PROFILE_IO_ERROR", f"删除产品图片失败：{error}") from None

                    now = _utc_now_iso()
                    profile["image"] = None
                    profile["originalRecognition"] = None
                    profile["promoDraft"] = None
                    profile["confirmedProduct"] = None
                    profile["unified"] = None

                    current_product = profile.get("currentProduct")

                    if isinstance(current_product, dict):
                        for key in RECOGNITION_FIELD_KEYS:
                            item = current_product.get(key)
                            if isinstance(item, dict):
                                item["needsReview"] = False

                    current_promo = profile.get("currentPromo")

                    if not isinstance(current_promo, dict) or not any(
                        str(current_promo.get(key) or "").strip() for key in PROMO_FIELD_KEYS
                    ):
                        profile["promoOwnership"] = "empty"

                    profile["version"] = PROFILE_VERSION
                    profile["revision"] = int(profile.get("revision") or 0) + 1
                    profile["updatedAt"] = now
                    _write_profile_unlocked(profile)

            self._send_json(HTTPStatus.OK, {"ok": True, "profile": profile})
        except ApiError as error:
            self._send_api_error(error)
        except Exception as error:  # noqa: BLE001
            self.log_error("删除产品图片时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "PROFILE_IO_ERROR", "删除产品图片失败，请稍后重试。"))

    def _handle_product_profile_delete(self) -> None:
        try:
            with PROFILE_LOCK:
                for file_path in (PRODUCT_PROFILE_FILE, PRODUCT_IMAGE_FILE):
                    try:
                        file_path.unlink(missing_ok=True)
                    except OSError as error:
                        raise ApiError(500, "PROFILE_IO_ERROR", f"清空产品资料失败：{error}") from None

            self._send_json(HTTPStatus.OK, {"ok": True, "profile": _empty_profile()})
        except ApiError as error:
            self._send_api_error(error)
        except Exception as error:  # noqa: BLE001
            self.log_error("清空产品资料时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "PROFILE_IO_ERROR", "清空产品资料失败，请稍后重试。"))

    def _handle_recognize(self) -> None:
        try:
            payload = self._read_json_body(MAX_RECOGNITION_BODY_BYTES)
            image = _validate_image_payload(payload)
            result = _request_recognition(image)
            self._send_json(HTTPStatus.OK, result)
        except ApiError as error:
            self._send_api_error(error)
        except Exception as error:  # noqa: BLE001 - 接口层兜底，避免向客户端泄露堆栈
            self.log_error("处理识别请求时发生内部错误：%s", error)
            self._send_api_error(ApiError(500, "INTERNAL_ERROR", "识别服务内部错误，请稍后重试。"))

    def _handle_recognition_status(self) -> None:
        try:
            self._send_json(HTTPStatus.OK, _recognition_status())
        except Exception as error:  # noqa: BLE001
            self.log_error("读取识别服务状态时发生内部错误：%s", error)
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "connected": False,
                    "code": "RECOGNITION_STATUS_ERROR",
                    "message": "无法读取识别服务状态，请稍后重试。",
                },
            )

    def do_GET(self) -> None:  # noqa: N802 - 标准库约定的方法名
        path = self._path()

        if path == "/api/health":
            self._send_json(HTTPStatus.OK, _health_payload())
            return

        if path == "/api/recognition/status":
            self._handle_recognition_status()
            return

        if path == "/api/product-profile":
            self._handle_product_profile_get()
            return

        if path == "/api/product-profile/image":
            self._handle_product_image_get()
            return

        if path == "/api/posters":
            self._handle_posters_get()
            return

        if path == "/api/posters/image":
            self._handle_poster_image_get()
            return

        if path == "/api/video":
            self._handle_video_get()
            return

        if path == "/api/video/reference":
            self._handle_video_reference_get()
            return

        if path == "/api/video/file":
            self._handle_video_file_get()
            return

        if path in {"/api/posters/generate", "/api/posters/typeset"}:
            self._send_method_not_allowed("POST")
            return

        if path in {"/api/video/select", "/api/video/generate"}:
            self._send_method_not_allowed("POST")
            return

        if path == "/api/video/prompt":
            self._send_method_not_allowed("PUT")
            return

        if path in {"/api/recognize", "/api/promo-draft"}:
            self._send_method_not_allowed("POST")
            return

        if path.startswith("/api/"):
            self._send_json(
                HTTPStatus.NOT_FOUND,
                {"ok": False, "error": {"code": "NOT_FOUND", "message": "接口不存在。"}},
            )
            return

        super().do_GET()

    def do_HEAD(self) -> None:  # noqa: N802 - 标准库约定的方法名
        path = self._path()

        if path == "/api/health":
            self._send_json(HTTPStatus.OK, _health_payload())
            return

        if path == "/api/product-profile":
            self._handle_product_profile_get()
            return

        if path == "/api/product-profile/image":
            self._handle_product_image_get()
            return

        if path == "/api/posters":
            self._handle_posters_get()
            return

        if path == "/api/posters/image":
            self._handle_poster_image_get()
            return

        if path == "/api/video":
            self._handle_video_get()
            return

        if path == "/api/video/reference":
            self._handle_video_reference_get()
            return

        if path == "/api/video/file":
            self._handle_video_file_get()
            return

        if path in {"/api/video/select", "/api/video/generate"}:
            self._send_method_not_allowed("POST")
            return

        if path == "/api/video/prompt":
            self._send_method_not_allowed("PUT")
            return

        if path.startswith("/api/"):
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False})
            return

        super().do_HEAD()

    def do_POST(self) -> None:  # noqa: N802 - 标准库约定的方法名
        path = self._path()

        if path == "/api/recognize":
            self._handle_recognize()
            return

        if path == "/api/promo-draft":
            self._handle_promo_draft()
            return

        if path == "/api/product-profile/image":
            self._handle_product_image_upload()
            return

        if path == "/api/posters/generate":
            self._handle_poster_generate()
            return

        if path == "/api/posters/typeset":
            self._handle_poster_typeset()
            return

        if path == "/api/video/select":
            self._handle_video_select()
            return

        if path == "/api/video/generate":
            self._handle_video_generate()
            return

        if path == "/api/video/prompt":
            self._send_method_not_allowed("PUT")
            return

        if path == "/api/video":
            self._send_method_not_allowed("GET, HEAD, DELETE")
            return

        if path in {"/api/video/reference", "/api/video/file"}:
            self._send_method_not_allowed("GET, HEAD")
            return

        if path == "/api/posters":
            self._send_method_not_allowed("GET, DELETE")
            return

        if path == "/api/posters/image":
            self._send_method_not_allowed("GET")
            return

        if path in {"/api/health", "/api/recognition/status"}:
            self._send_method_not_allowed("GET")
            return

        if path == "/api/product-profile":
            self._send_method_not_allowed("GET, PUT, DELETE")
            return

        if path.startswith("/api/"):
            self._send_json(
                HTTPStatus.NOT_FOUND,
                {"ok": False, "error": {"code": "NOT_FOUND", "message": "接口不存在。"}},
            )
            return

        self._send_method_not_allowed("GET, HEAD")

    def do_PUT(self) -> None:  # noqa: N802 - 标准库约定的方法名
        path = self._path()

        if path == "/api/product-profile":
            self._handle_product_profile_put()
            return

        if path == "/api/video/prompt":
            self._handle_video_prompt_put()
            return

        if path in {"/api/recognize", "/api/promo-draft"}:
            self._send_method_not_allowed("POST")
            return

        if path == "/api/product-profile/image":
            self._send_method_not_allowed("GET, POST, DELETE")
            return

        if path == "/api/posters":
            self._send_method_not_allowed("GET, DELETE")
            return

        if path == "/api/posters/image":
            self._send_method_not_allowed("GET")
            return

        if path in {"/api/posters/generate", "/api/posters/typeset"}:
            self._send_method_not_allowed("POST")
            return

        if path in {"/api/video/select", "/api/video/generate"}:
            self._send_method_not_allowed("POST")
            return

        if path == "/api/video":
            self._send_method_not_allowed("GET, HEAD, DELETE")
            return

        if path in {"/api/video/reference", "/api/video/file"}:
            self._send_method_not_allowed("GET, HEAD")
            return

        if path in {"/api/health", "/api/recognition/status"}:
            self._send_method_not_allowed("GET")
            return

        if path.startswith("/api/"):
            self._send_json(
                HTTPStatus.NOT_FOUND,
                {"ok": False, "error": {"code": "NOT_FOUND", "message": "接口不存在。"}},
            )
            return

        self._send_method_not_allowed("GET, HEAD")

    def do_DELETE(self) -> None:  # noqa: N802 - 标准库约定的方法名
        path = self._path()

        if path == "/api/product-profile":
            self._handle_product_profile_delete()
            return

        if path == "/api/product-profile/image":
            self._handle_product_image_delete()
            return

        if path == "/api/posters":
            self._handle_posters_delete()
            return

        if path in {"/api/posters/image", "/api/posters/generate", "/api/posters/typeset"}:
            self._send_method_not_allowed("GET" if path.endswith("/image") else "POST")
            return

        if path == "/api/video":
            self._handle_video_delete()
            return

        if path in {"/api/video/select", "/api/video/generate"}:
            self._send_method_not_allowed("POST")
            return

        if path == "/api/video/prompt":
            self._send_method_not_allowed("PUT")
            return

        if path in {"/api/video/reference", "/api/video/file"}:
            self._send_method_not_allowed("GET, HEAD")
            return

        if path in {"/api/recognize", "/api/promo-draft"}:
            self._send_method_not_allowed("POST")
            return

        if path in {"/api/health", "/api/recognition/status"}:
            self._send_method_not_allowed("GET")
            return

        if path.startswith("/api/"):
            self._send_json(
                HTTPStatus.NOT_FOUND,
                {"ok": False, "error": {"code": "NOT_FOUND", "message": "接口不存在。"}},
            )
            return

        self._send_method_not_allowed("GET, HEAD")

    def send_head(self):  # noqa: ANN201 - 保持标准库方法的宽松签名
        """只允许公开首页与 assets/ 静态资源，避免暴露桥接令牌和项目源码。"""
        path = self._path()

        if not _is_public_static_path(path):
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return None

        return super().send_head()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="启动 AI创意坊——多模态内容生成工作台（本地静态服务器 + 识别代理 + 海报/视频生成）。"
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="监听地址，默认 127.0.0.1（仅本机）。局域网访问可设为 0.0.0.0。",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="监听端口，默认 8000。",
    )
    args = parser.parse_args(argv)

    if not 1 <= args.port <= 65535:
        parser.error("端口必须在 1 到 65535 之间。")

    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    handler = partial(WorkbenchRequestHandler, directory=str(STATIC_ROOT))

    try:
        httpd = WorkbenchServer((args.host, args.port), handler)
    except OSError as error:
        print(f"无法启动服务：{args.host}:{args.port} 可能已被占用（{error}）。", file=sys.stderr)
        print("请关闭占用该端口的程序，或使用 --port 指定其他端口。", file=sys.stderr)
        return 1

    display_host = "127.0.0.1" if args.host in {"0.0.0.0", "::"} else args.host
    bridge = _load_bridge_config()
    print("AI创意坊——多模态内容生成工作台")
    print(f"工作台地址：http://{display_host}:{args.port}/")
    print(f"健康检查：  http://{display_host}:{args.port}/api/health")
    print(f"数据目录：  {ROOT}")
    print(
        "识别桥接：  已发现本机 DSH 识别服务"
        if bridge is not None
        else "识别桥接：  暂未发现；请确认 DSH 正在运行并已启用“AI创意坊识别桥接”插件"
    )
    siliconflow_configured = bool(_siliconflow_api_key())
    if siliconflow_configured:
        print(f"海报生图：  已配置 {SILICONFLOW_MODEL}（后端直连 SiliconFlow）")
    else:
        print(f"海报生图：  未配置 SILICONFLOW_API_KEY；请在 {ROOT / '.env'} 中配置后重试")
    typography_summary = _poster_typography_summary()

    if typography_summary.get("available"):
        print("海报文字排版：已配置 Noto Sans SC / ZCOOL XiaoWei（SIL OFL 1.1）")
    else:
        print(f"海报文字排版：不可用（{typography_summary.get('message') or '缺少依赖或字体'}）")
    video_summary = _video_generation_summary()
    if video_summary.get("available"):
        key_status = "API Key 已配置" if video_summary.get("api_key_configured") else "未配置 SILICONFLOW_API_KEY"
        print(
            f"视频生成：  {SILICONFLOW_VIDEO_MODEL} 已接入"
            f"（5 秒 / 480p / 9:16，{key_status}，保存到 outputs/videos）"
        )
    else:
        print(f"视频生成：  初始化不完整（{video_summary.get('message') or '缺少依赖'}）")

    _resume_active_video_job()
    if args.host in {"0.0.0.0", "::"}:
        print("当前监听所有网卡，局域网中的设备可通过本机 IP 访问。")
    print("按 Ctrl+C 停止服务。")

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止服务……")
    finally:
        httpd.server_close()

    return 0


workbench_service.bind(globals())


if __name__ == "__main__":
    raise SystemExit(main())
