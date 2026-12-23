#!/usr/bin/env python3
"""AI创意坊海报转视频的本地预处理模块。

这个模块只做两件不访问网络的事情：
  - 把选中的海报原始底图按目标 9:16 画幅适配成视频首帧参考图，
    通过居中裁切 + 等比缩放保持产品比例，不拉伸产品；
  - 根据已确认的产品信息与所选海报风格生成初始视频提示词。

视频请求提交、任务状态查询和视频下载由 server.py 完成。
"""

from __future__ import annotations

import io
import math
from typing import Any


VIDEO_REFERENCE_WIDTH = 720
VIDEO_REFERENCE_HEIGHT = 1280
VIDEO_REFERENCE_RATIO = "9:16"
VIDEO_PROMPT_AUTO_LIMIT = 1200

_STYLE_MOODS = {
    "guofeng": "整体延续国风典雅的东方茶室气质，暖金色柔和侧光，木质与米色基调，画面沉稳温润。",
    "youth": "整体延续年轻潮流的撞色摄影棚气质，珊瑚橙与青蓝明亮对比，光影干净利落，现代动感。",
    "minimal": "整体延续极简高级的浅暖灰基调，柔和漫射光与大面积留白，画面安静克制。",
}

_PRODUCT_FIELD_SPECS = (
    ("name", "名称", 80),
    ("category", "类别", 60),
    ("colors", "主要颜色", 80),
    ("appearance", "外观", 260),
    ("culture", "文化特征", 150),
    ("sellingPoints", "核心卖点", 180),
)


class VideoGenerationError(Exception):
    """视频预处理或提示词生成失败。"""

    def __init__(self, code: str, message: str, status: int = 500) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = int(status)


def _normalize_text(value: object) -> str:
    if not isinstance(value, str):
        return ""

    return " ".join(value.split())


def _clip_text(value: object, limit: int) -> str:
    text = _normalize_text(value)

    if len(text) <= limit:
        return text

    return text[: max(1, limit - 1)].rstrip() + "…"


def _ratio_label(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return ""

    divisor = math.gcd(width, height)
    return f"{width // divisor}:{height // divisor}"


def _strip_sentence_punctuation(text: str) -> str:
    return text.rstrip("。；;，, ")


def build_video_prompt(product: dict, style_key: str, motion: str | None = None) -> str:
    """根据产品字段、海报风格和可选镜头运动生成视频提示词。

    ``motion`` 为空时使用默认的中景缓慢推近、局部特写和拉回动作；
    提供时以该运动要求替代默认镜头动作，产品事实与风格约束保持不变。
    """

    if style_key not in _STYLE_MOODS:
        raise VideoGenerationError("INVALID_POSTER_STYLE", "未知的海报风格。", 400)

    if not isinstance(product, dict):
        raise VideoGenerationError(
            "VIDEO_PREREQUISITES_MISSING",
            "没有可用的已确认产品信息，无法生成视频提示词。",
            409,
        )

    facts = []

    for key, label, limit in _PRODUCT_FIELD_SPECS:
        value = _clip_text(product.get(key), limit)

        if value:
            facts.append(f"{label}：{_strip_sentence_punctuation(value)}")

    if not any(_normalize_text(product.get(key)) for key in ("name", "appearance", "colors")):
        raise VideoGenerationError(
            "VIDEO_PREREQUISITES_MISSING",
            "已确认产品信息不完整，无法生成视频提示词。",
            409,
        )

    facts_text = "；".join(facts)
    motion_text = _clip_text(motion, 260)

    if motion_text:
        camera_instruction = (
            f"镜头运动：{_strip_sentence_punctuation(motion_text)}。"
            "产品始终清晰完整，运动平滑，无跳切。"
        )
    else:
        camera_instruction = (
            "镜头从完整产品的中景平稳开始，缓慢向前推进，靠近产品表面可见的纹样、材质质感与轮廓细节，"
            "做一次短暂的局部特写，再缓慢拉回完整产品；运动平滑，无跳切。"
        )

    prompt = (
        "以参考图为首帧，生成一条 5 秒竖版 9:16 产品展示视频。"
        f"产品事实：{facts_text}。"
        "保持产品的器型、比例、颜色、纹样、材质与首帧完全一致，不改造型、不替换、不拉伸变形。"
        f"{camera_instruction}"
        f"{_STYLE_MOODS[style_key]}"
        "背景与首帧保持自然连贯并轻微虚化，产品始终清晰完整。"
        "不新增文字、字幕、logo、价格或品牌，不添加不存在的事实。"
    ).strip()

    if len(prompt) > VIDEO_PROMPT_AUTO_LIMIT:
        prompt = prompt[: VIDEO_PROMPT_AUTO_LIMIT - 1].rstrip() + "…"

    return prompt


def prepare_reference_frame(image_bytes: bytes) -> dict[str, Any]:
    """从原始底图生成 9:16 参考首帧，保持比例并用模糊背景补足画幅。"""

    if not isinstance(image_bytes, (bytes, bytearray)) or not image_bytes:
        raise VideoGenerationError(
            "VIDEO_REFERENCE_INVALID",
            "原始底图内容为空，无法适配视频首帧。",
            422,
        )

    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise VideoGenerationError(
            "VIDEO_REFERENCE_UNAVAILABLE",
            "视频首帧适配依赖 Pillow，请先执行 python -m pip install -r requirements.txt。",
            503,
        ) from None

    try:
        with Image.open(io.BytesIO(image_bytes)) as opened:
            opened.load()
            source = ImageOps.exif_transpose(opened).convert("RGB")
    except Exception as error:  # noqa: BLE001 - Pillow 对损坏图片会抛出多种异常
        raise VideoGenerationError(
            "VIDEO_REFERENCE_INVALID",
            f"无法读取选中的原始底图：{error}",
            422,
        ) from None

    source_width, source_height = source.size

    if source_width < 1 or source_height < 1:
        raise VideoGenerationError(
            "VIDEO_REFERENCE_INVALID",
            "原始底图尺寸无效，无法适配视频首帧。",
            422,
        )

    target_size = (VIDEO_REFERENCE_WIDTH, VIDEO_REFERENCE_HEIGHT)

    # 保持产品比例，用居中裁切适配目标画幅，不拉伸产品。
    reference = ImageOps.fit(
        source,
        target_size,
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.5),
    )

    output = io.BytesIO()

    try:
        reference.save(output, format="PNG", optimize=True)
    except Exception as error:  # noqa: BLE001
        raise VideoGenerationError(
            "VIDEO_REFERENCE_RENDER_FAILED",
            f"视频首帧参考图生成失败：{error}",
            500,
        ) from None

    image_bytes_out = output.getvalue()

    return {
        "image_bytes": image_bytes_out,
        "media_type": "image/png",
        "width": VIDEO_REFERENCE_WIDTH,
        "height": VIDEO_REFERENCE_HEIGHT,
        "source_width": source_width,
        "source_height": source_height,
        "source_ratio": _ratio_label(source_width, source_height),
        "target_ratio": VIDEO_REFERENCE_RATIO,
        "adaptation": {
            "method": "center-crop",
            "description": "保持产品比例，按 9:16 画幅居中裁切并等比例缩放；不拉伸产品。",
        },
        "png_bytes": len(image_bytes_out),
    }


__all__ = [
    "VIDEO_PROMPT_AUTO_LIMIT",
    "VIDEO_REFERENCE_HEIGHT",
    "VIDEO_REFERENCE_RATIO",
    "VIDEO_REFERENCE_WIDTH",
    "VideoGenerationError",
    "build_video_prompt",
    "prepare_reference_frame",
]
