#!/usr/bin/env python3
"""海报中文文字排版：在既有 base_image 上叠加标题、宣传语与辅助文字。

字体来自项目 assets/fonts，均为 SIL Open Font License 1.1：
  - Noto Sans SC（思源黑体），用于现代、年轻与极简风格；
  - ZCOOL XiaoWei（站酷小薇体），用于国风风格。

该模块只负责生成新的 poster_image 字节与排版元数据，不修改 base_image 文件。
"""

from __future__ import annotations

import io
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, __version__ as PIL_VERSION
from fontTools.ttLib import TTFont


ROOT = Path(__file__).resolve().parent
FONT_DIR = ROOT / "assets" / "fonts"

FONT_SPECS = {
    "sans": {
        "file": "NotoSansSC-Variable.ttf",
        "family": "Noto Sans SC",
        "family_zh": "思源黑体",
        "variable": True,
        "license": "SIL Open Font License 1.1",
        "license_file": "assets/fonts/OFL-NotoSansSC.txt",
        "source": "https://github.com/google/fonts/tree/main/ofl/notosanssc",
    },
    "song": {
        "file": "ZCOOLXiaoWei-Regular.ttf",
        "family": "ZCOOL XiaoWei",
        "family_zh": "站酷小薇体",
        "variable": False,
        "license": "SIL Open Font License 1.1",
        "license_file": "assets/fonts/OFL-ZCOOLXiaoWei.txt",
        "source": "https://github.com/google/fonts/tree/main/ofl/zcoolxiaowei",
    },
}

FONT_WEIGHT_LABELS = {
    300: "Light",
    400: "Regular",
    500: "Medium",
    600: "SemiBold",
    700: "Bold",
    800: "ExtraBold",
    900: "Black",
}


class TypographyError(Exception):
    """带稳定错误码的文字排版错误。"""

    def __init__(self, code: str, message: str, status: int = 500) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = int(status)


# 每个风格使用 960 × 1280 设计坐标；实际底图尺寸不同时按比例缩放。
# elements 中每个元素以 margin_after 与下一个元素分隔。
# 文字元素使用 font = sans/song、size = 设计像素、weight = 思源黑体可变字重。
STYLE_PRESETS: dict[str, dict[str, Any]] = {
    "guofeng": {
        "label": "国风典雅",
        "align": "center",
        "margin_x": 80,
        "content_width": 800,
        "margin_top": 46,
        "safe_bottom": 404,
        "min_text_scale": 0.6,
        "scrim": {
            "color": [18, 12, 8],
            "stops": [[0, 0.88], [260, 0.82], [350, 0.56], [410, 0.0]],
        },
        "elements": [
            {
                "kind": "rule",
                "width": 64,
                "height": 2,
                "color": "#C7A36A",
                "margin_after": 18,
            },
            {
                "kind": "text",
                "role": "kicker",
                "text_key": "kicker",
                "font": "sans",
                "weight": 500,
                "size": 20,
                "color": "#E8C58F",
                "line_height": 1.3,
                "margin_after": 14,
            },
            {
                "kind": "text",
                "role": "title",
                "text_key": "title",
                "font": "song",
                "weight": None,
                "size": 64,
                "color": "#F8EDDB",
                "line_height": 1.22,
                "margin_after": 10,
            },
            {
                "kind": "rule",
                "width": 48,
                "height": 1,
                "color": "#C7A36A",
                "margin_after": 16,
            },
            {
                "kind": "text",
                "role": "slogan",
                "text_key": "slogan",
                "font": "song",
                "weight": None,
                "size": 26,
                "color": "#F0E2CB",
                "line_height": 1.58,
                "margin_after": 16,
            },
            {
                "kind": "text",
                "role": "footer",
                "text_key": "footer",
                "font": "sans",
                "weight": 500,
                "size": 17,
                "color": "#DBC5A3",
                "line_height": 1.3,
            },
        ],
    },
    "youth": {
        "label": "年轻潮流",
        "align": "left",
        "margin_x": 64,
        "content_width": 760,
        "margin_top": 54,
        "safe_bottom": 404,
        "min_text_scale": 0.6,
        "scrim": None,
        "elements": [
            {
                "kind": "text",
                "role": "kicker",
                "text_key": "kicker",
                "font": "sans",
                "weight": 800,
                "size": 20,
                "color": "#161A2D",
                "line_height": 1.3,
                "margin_after": 12,
            },
            {
                "kind": "text",
                "role": "title",
                "text_key": "title",
                "font": "sans",
                "weight": 900,
                "size": 64,
                "color": "#131629",
                "line_height": 1.26,
                "margin_after": 14,
            },
            {
                "kind": "rule",
                "width": 96,
                "height": 6,
                "color": "#0CAEBB",
                "margin_after": 20,
            },
            {
                "kind": "text",
                "role": "slogan",
                "text_key": "slogan",
                "font": "sans",
                "weight": 500,
                "size": 27,
                "color": "#1F2138",
                "line_height": 1.55,
                "margin_after": 16,
            },
            {
                "kind": "text",
                "role": "footer",
                "text_key": "footer",
                "font": "sans",
                "weight": 700,
                "size": 17,
                "color": "#1F2138",
                "line_height": 1.3,
            },
        ],
    },
    "minimal": {
        "label": "极简高级",
        "align": "left",
        "margin_x": 72,
        "content_width": 700,
        "margin_top": 64,
        "safe_bottom": 404,
        "min_text_scale": 0.6,
        "scrim": None,
        "elements": [
            {
                "kind": "rule",
                "width": 68,
                "height": 1,
                "color": "#A79B86",
                "margin_after": 22,
            },
            {
                "kind": "text",
                "role": "kicker",
                "text_key": "kicker",
                "font": "sans",
                "weight": 500,
                "size": 17,
                "color": "#5B5449",
                "line_height": 1.3,
                "margin_after": 18,
            },
            {
                "kind": "text",
                "role": "title",
                "text_key": "title",
                "font": "sans",
                "weight": 300,
                "size": 54,
                "color": "#22211D",
                "line_height": 1.25,
                "margin_after": 16,
            },
            {
                "kind": "rule",
                "width": 44,
                "height": 1,
                "color": "#B5A994",
                "margin_after": 18,
            },
            {
                "kind": "text",
                "role": "slogan",
                "text_key": "slogan",
                "font": "sans",
                "weight": 400,
                "size": 23,
                "color": "#4F4A42",
                "line_height": 1.6,
                "margin_after": 18,
            },
            {
                "kind": "text",
                "role": "footer",
                "text_key": "footer",
                "font": "sans",
                "weight": 500,
                "size": 16,
                "color": "#5B5449",
                "line_height": 1.3,
            },
        ],
    },
}


ROLE_LABELS = {
    "kicker": "辅助文字·产品名称",
    "title": "标题",
    "slogan": "宣传语",
    "footer": "辅助文字·产品信息",
}

POSITION_LABELS = {
    "left": "顶部左对齐",
    "center": "顶部居中",
    "right": "顶部右对齐",
}

FALLBACK_WEIGHTS = {
    "kicker": 500,
    "title": 700,
    "slogan": 500,
    "footer": 500,
}


@lru_cache(maxsize=96)
def _load_font(family_key: str, size: int, weight: int | None) -> ImageFont.FreeTypeFont:
    spec = FONT_SPECS.get(family_key)

    if spec is None:
        raise TypographyError("POSTER_TYPESET_FONT_MISSING", f"未配置字体：{family_key}。", 503)

    font_path = FONT_DIR / spec["file"]

    if not font_path.is_file():
        raise TypographyError(
            "POSTER_TYPESET_FONT_MISSING",
            f"缺少中文字体文件：assets/fonts/{spec['file']}。",
            503,
        )

    try:
        font = ImageFont.truetype(str(font_path), max(1, int(size)))
    except OSError as error:
        raise TypographyError(
            "POSTER_TYPESET_FONT_MISSING",
            f"中文字体加载失败（{spec['family']}）：{error}",
            503,
        ) from None

    if spec["variable"] and weight is not None:
        try:
            font.set_variation_by_axes([int(weight)])
        except OSError as error:
            raise TypographyError(
                "POSTER_TYPESET_FONT_MISSING",
                f"中文字体字重设置失败（{spec['family']} {weight}）：{error}",
                503,
            ) from None

    return font


@lru_cache(maxsize=4)
def _font_cmap(family_key: str) -> frozenset[int]:
    spec = FONT_SPECS.get(family_key)

    if spec is None:
        raise TypographyError("POSTER_TYPESET_FONT_MISSING", f"未配置字体：{family_key}。", 503)

    font_path = FONT_DIR / spec["file"]

    if not font_path.is_file():
        raise TypographyError(
            "POSTER_TYPESET_FONT_MISSING",
            f"缺少中文字体文件：assets/fonts/{spec['file']}。",
            503,
        )

    try:
        with TTFont(str(font_path), lazy=True) as font:
            cmap = font.getBestCmap() or {}
            return frozenset(cmap.keys())
    except Exception as error:  # noqa: BLE001 - 字体表格式错误转换为可展示错误
        raise TypographyError(
            "POSTER_TYPESET_FONT_MISSING",
            f"中文字体字符表读取失败（{spec['family']}）：{error}",
            503,
        ) from None


def _missing_glyphs(family_key: str, text: str) -> list[str]:
    cmap = _font_cmap(family_key)
    missing: list[str] = []

    for char in text:
        if char in "\r\n\t ":
            continue

        if ord(char) not in cmap and char not in missing:
            missing.append(char)

    return missing


def _font_supports_text(family_key: str, text: str) -> bool:
    return not _missing_glyphs(family_key, text)


def _font_for_text(
    requested_family: str,
    text: str,
    *,
    fallback_weight: int,
) -> tuple[str, int | None, bool]:
    """返回 (family_key, weight, used_fallback)。缺字时仅允许回退到思源黑体。"""
    if _font_supports_text(requested_family, text):
        return requested_family, None, False

    if requested_family != "sans" and _font_supports_text("sans", text):
        return "sans", fallback_weight, True

    missing = "、".join(_missing_glyphs(requested_family, text))
    raise TypographyError(
        "POSTER_TYPESET_TEXT_UNSUPPORTED",
        f"当前中文字体无法完整显示以下字符：{missing}。请调整文案或更换字体。",
        422,
    )


_TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:[._'’\-][A-Za-z0-9]+)*|[ \t]+|.", re.S)
_CLOSING_PUNCT = "，。；：！？、）》】」』”’…"
_OPENING_PUNCT = "（《【「『“‘"


def _wrap_paragraph(paragraph: str, font: ImageFont.FreeTypeFont, max_width: float) -> list[str]:
    raw_tokens = _TOKEN_RE.findall(paragraph)
    tokens: list[str] = []

    for token in raw_tokens:
        if token.isspace():
            tokens.append(" ")
            continue

        if font.getlength(token) <= max_width:
            tokens.append(token)
            continue

        # 超长英文/数字串才按字符拆开；中文本来就是一个字一个 token。
        tokens.extend(list(token))

    if not tokens:
        return [""]

    def is_breaking_point(index: int) -> bool:
        if index >= len(tokens):
            return True

        next_index = index
        last_index = index - 1

        while next_index < len(tokens) and tokens[next_index] == " ":
            next_index += 1

        while last_index >= 0 and tokens[last_index] == " ":
            last_index -= 1

        if next_index < len(tokens) and tokens[next_index] in _CLOSING_PUNCT:
            return False

        if last_index >= 0 and tokens[last_index] in _OPENING_PUNCT:
            return False

        return True

    count = len(tokens)
    best: list[float] = [float("inf")] * (count + 1)
    previous = [-1] * (count + 1)
    best[0] = 0.0

    for start in range(count):
        if best[start] == float("inf"):
            continue

        for end in range(start + 1, count + 1):
            if end < count and not is_breaking_point(end):
                continue

            line = "".join(tokens[start:end]).strip()

            if not line:
                continue

            width = font.getlength(line)

            if width > max_width:
                if end == start + 1:
                    continue
                break

            slack = max_width - width
            cost = (slack / max_width) ** 2

            # 给在标点后换行一点偏好，避免把“自有”这类词拆到两行。
            if end < count and line[-1] in _CLOSING_PUNCT:
                cost *= 0.82

            candidate = best[start] + cost

            if candidate < best[end]:
                best[end] = candidate
                previous[end] = start

    if best[count] == float("inf"):
        raise TypographyError(
            "POSTER_TYPESET_OVERFLOW",
            "文字宽度无法排入安全区域，请缩短文案后重试。",
            422,
        )

    lines: list[str] = []
    end = count

    while end > 0:
        start = previous[end]

        if start < 0:
            raise TypographyError("POSTER_TYPESET_RENDER_FAILED", "文字换行计算失败。", 500)

        line = "".join(tokens[start:end]).strip()

        if line:
            lines.append(line)

        end = start

    lines.reverse()
    return lines or [""]


def _wrap_text(text: str, font: ImageFont.FreeTypeFont, max_width: float) -> list[str]:
    """按可见宽度对中英文混排文本换行；保留全部字符，不截断。"""
    paragraphs = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines: list[str] = []

    for paragraph_index, paragraph in enumerate(paragraphs):
        if paragraph_index > 0 and lines and paragraph == "":
            lines.append("")
            continue

        lines.extend(_wrap_paragraph(paragraph, font, max_width))

    return lines or [""]


def _parse_color(value: str) -> tuple[int, int, int]:
    text = str(value or "").strip().lstrip("#")

    if len(text) == 3:
        text = "".join(char * 2 for char in text)

    if len(text) != 6:
        raise TypographyError("POSTER_TYPESET_RENDER_FAILED", f"颜色设置无效：{value}。", 500)

    try:
        return tuple(int(text[index : index + 2], 16) for index in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        raise TypographyError("POSTER_TYPESET_RENDER_FAILED", f"颜色设置无效：{value}。", 500) from None


def _relative_luminance(color: tuple[int, int, int]) -> float:
    channels = []

    for channel in color:
        value = channel / 255.0
        channels.append(value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4)

    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast_ratio(first: tuple[int, int, int], second: tuple[int, int, int]) -> float:
    light = max(_relative_luminance(first), _relative_luminance(second))
    dark = min(_relative_luminance(first), _relative_luminance(second))
    return (light + 0.05) / (dark + 0.05)


def _min_contrast_in_rect(
    image: Image.Image,
    rect: tuple[int, int, int, int],
    text_color: tuple[int, int, int],
) -> float | None:
    left, top, right, bottom = rect
    width, height = image.size
    left = max(0, min(width - 1, int(math.floor(left))))
    top = max(0, min(height - 1, int(math.floor(top))))
    right = max(left + 1, min(width, int(math.ceil(right))))
    bottom = max(top + 1, min(height, int(math.ceil(bottom))))
    crop = image.crop((left, top, right, bottom)).convert("RGB")
    pixels = crop.load()
    minimum: float | None = None

    # 每 2 像素采样，兼顾速度与对纹理的覆盖。
    for y in range(0, crop.height, 2):
        for x in range(0, crop.width, 2):
            sample = pixels[x, y]
            ratio = _contrast_ratio(text_color, (sample[0], sample[1], sample[2]))

            if minimum is None or ratio < minimum:
                minimum = ratio

    return minimum


def _alpha_at(stops: list[list[float]], y: float) -> float:
    if not stops:
        return 0.0

    if y <= stops[0][0]:
        return float(stops[0][1])

    for index in range(1, len(stops)):
        x0, a0 = stops[index - 1]
        x1, a1 = stops[index]

        if y <= x1:
            span = float(x1) - float(x0)

            if span <= 0:
                return float(a1)

            ratio = (y - float(x0)) / span
            return float(a0) + (float(a1) - float(a0)) * ratio

    return 0.0


def _apply_scrim(image: Image.Image, scrim: dict | None, design_scale: float) -> Image.Image:
    if not scrim:
        return image

    stops = scrim.get("stops") or []
    color = scrim.get("color") or [0, 0, 0]
    end_y = max((float(stop[0]) for stop in stops), default=0.0) * design_scale
    height = min(image.height, max(1, int(math.ceil(end_y))))
    alpha = Image.new("L", (1, height), 0)
    alpha_pixels = alpha.load()

    for y in range(height):
        design_y = y / design_scale if design_scale > 0 else y
        alpha_pixels[0, y] = int(round(max(0.0, min(1.0, _alpha_at(stops, design_y))) * 255))

    alpha = alpha.resize((image.width, height))
    overlay = Image.new("RGBA", (image.width, height), (int(color[0]), int(color[1]), int(color[2]), 0))
    overlay.putalpha(alpha)
    canvas = Image.new("RGBA", image.size, (0, 0, 0, 0))
    canvas.paste(overlay, (0, 0))
    return Image.alpha_composite(image.convert("RGBA"), canvas)


def _scaled_px(value: float, scale: float, minimum: int = 1) -> int:
    return max(minimum, int(round(float(value) * scale)))


def _layout_for_scale(
    style: dict,
    texts: dict[str, str],
    image_size: tuple[int, int],
    content_scale: float,
    font_choices: dict[str, tuple[str, int | None, bool]],
) -> dict:
    width, height = image_size
    design_scale = min(width / 960.0, height / 1280.0)
    scale = design_scale * content_scale
    element_scale = scale
    content_width = max(1.0, float(style["content_width"]) * design_scale)
    margin_x = float(style["margin_x"]) * design_scale
    align = style["align"]
    cursor_y = float(style["margin_top"]) * scale
    elements = []
    used_fonts: dict[str, dict] = {}
    all_text_supported = True

    for element in style["elements"]:
        margin_after = float(element.get("margin_after", 0)) * element_scale

        if element["kind"] == "rule":
            rule_width = float(element["width"]) * element_scale
            rule_height = max(1, int(round(float(element["height"]) * element_scale)))

            if align == "center":
                x = (width - rule_width) / 2.0
            elif align == "right":
                x = width - margin_x - rule_width
            else:
                x = margin_x

            elements.append(
                {
                    "kind": "rule",
                    "role": "装饰线",
                    "x": round(x, 2),
                    "y": round(cursor_y, 2),
                    "width": round(rule_width, 2),
                    "height": rule_height,
                    "color": element["color"],
                    "margin_after": round(margin_after, 2),
                }
            )
            cursor_y += rule_height + margin_after
            continue

        role = element["role"]
        text = texts.get(role, "")
        requested_family = element["font"]
        family, fallback_weight, used_fallback = font_choices.get(
            role,
            (requested_family, element.get("weight"), False),
        )
        weight = element.get("weight") if not used_fallback and family == requested_family else fallback_weight
        font_size = _scaled_px(element["size"], element_scale, minimum=12)
        font = _load_font(family, font_size, weight)
        spec = FONT_SPECS[family]
        lines = _wrap_text(text, font, content_width)
        ascent, descent = font.getmetrics()
        line_advance = max(ascent + descent, int(round(font_size * float(element.get("line_height", 1.3)))))
        block_height = line_advance * max(0, len(lines) - 1) + ascent + descent
        line_widths = [font.getlength(line) for line in lines]
        text_width = max(line_widths, default=0.0)
        color_rgb = _parse_color(element["color"])
        lefts = []
        position = POSITION_LABELS.get(align, POSITION_LABELS["left"])

        if align == "center":
            base_x = width / 2.0
            lefts = [base_x - line_width / 2.0 for line_width in line_widths]
            position = POSITION_LABELS["center"]
        elif align == "right":
            base_x = width - margin_x
            lefts = [base_x - line_width for line_width in line_widths]
            position = POSITION_LABELS["right"]
        else:
            base_x = margin_x
            lefts = [margin_x for _ in line_widths]

        layer = {
            "kind": "text",
            "role": role,
            "role_label": ROLE_LABELS.get(role, role),
            "text": text,
            "font_family": spec["family"],
            "font_family_zh": spec["family_zh"],
            "font_file": f"assets/fonts/{spec['file']}",
            "font_weight": weight,
            "font_weight_label": FONT_WEIGHT_LABELS.get(weight, ""),
            "font_size_px": font_size,
            "line_height_ratio": float(element.get("line_height", 1.3)),
            "color": element["color"],
            "color_rgb": list(color_rgb),
            "align": align,
            "position": position,
            "anchor_x": round(base_x, 2),
            "anchor_anchor": "la",
            "x": round(base_x, 2),
            "y": round(cursor_y, 2),
            "width": round(text_width, 2),
            "max_width": round(content_width, 2),
            "height": round(float(block_height), 2),
            "line_advance": line_advance,
            "lines": lines,
            "line_widths": [round(value, 2) for value in line_widths],
            "line_lefts": [round(value, 2) for value in lefts],
            "line_tops": [round(cursor_y + index * line_advance, 2) for index in range(len(lines))],
            "margin_after": round(margin_after, 2),
            "font_fallback": used_fallback,
        }
        elements.append(layer)
        used_fonts[family] = {
            **spec,
            "weight_used": weight,
            "license": "SIL Open Font License 1.1",
        }
        cursor_y += block_height + margin_after

    bottom = cursor_y
    return {
        "style_key": None,
        "label": style["label"],
        "canvas": {"width": width, "height": height},
        "design_scale": design_scale,
        "content_scale": content_scale,
        "align": align,
        "position": POSITION_LABELS.get(align, POSITION_LABELS["left"]),
        "safe_zone": {
            "left": round(margin_x, 2),
            "right": round(width - margin_x, 2),
            "top": 0,
            "bottom": round(float(style["safe_bottom"]) * design_scale, 2),
        },
        "content_width": round(content_width, 2),
        "bottom": round(bottom, 2),
        "elements": elements,
        "used_fonts": list(used_fonts.values()),
        "all_text_supported": all_text_supported,
    }


def _prepare_content(copy: dict, product: dict) -> tuple[dict[str, str], dict[str, str]]:
    title = str(copy.get("title") or "").strip()
    slogan = str(copy.get("slogan") or "").strip()
    name = str(product.get("name") or "").strip()
    category = str(product.get("category") or "").strip()
    colors = str(product.get("colors") or "").strip()

    if not title or not slogan:
        raise TypographyError(
            "POSTER_TYPESET_PREREQUISITES_MISSING",
            "生成文字海报需要非空的宣传标题和宣传语，请先在宣传内容区完善并保存。",
            409,
        )

    if not name or not category or not colors:
        raise TypographyError(
            "POSTER_TYPESET_PREREQUISITES_MISSING",
            "生成文字海报需要已确认的产品名称、类别和主要颜色。",
            409,
        )

    texts = {
        "title": title,
        "slogan": slogan,
        "kicker": name,
        "footer": f"{category} · {colors}",
    }
    return texts, {"title": title, "slogan": slogan, "name": name, "category": category, "colors": colors}


def _resolve_font_choices(style: dict, texts: dict[str, str]) -> tuple[dict[str, tuple[str, int | None, bool]], bool]:
    choices: dict[str, tuple[str, int | None, bool]] = {}
    any_fallback = False

    for element in style["elements"]:
        if element["kind"] != "text":
            continue

        role = element["role"]
        family, fallback_weight, used_fallback = _font_for_text(
            element["font"],
            texts[role],
            fallback_weight=FALLBACK_WEIGHTS.get(role, 500),
        )
        choices[role] = (family, element.get("weight") if not used_fallback else fallback_weight, used_fallback)
        any_fallback = any_fallback or used_fallback

    return choices, any_fallback


def render_poster(
    base_image_bytes: bytes,
    *,
    style_key: str,
    copy: dict,
    product: dict,
) -> dict[str, Any]:
    """在 base_image 上渲染文字，返回 poster_image 的 PNG 字节与排版元数据。"""
    if style_key not in STYLE_PRESETS:
        raise TypographyError("INVALID_POSTER_STYLE", "未知的海报风格。", 400)

    style = STYLE_PRESETS[style_key]
    texts, normalized = _prepare_content(copy, product)
    try:
        with Image.open(io.BytesIO(base_image_bytes)) as source:
            source.load()
            image = source.convert("RGBA")
    except Exception as error:  # noqa: BLE001 - 图片损坏转换为可读错误
        raise TypographyError(
            "POSTER_TYPESET_IMAGE_INVALID",
            f"海报底图无法读取或不是有效图片：{error}",
            500,
        ) from None

    width, height = image.size
    design_scale = min(width / 960.0, height / 1280.0)
    scrim = _apply_scrim(image, style.get("scrim"), design_scale)
    font_choices, used_fallback = _resolve_font_choices(style, texts)
    layout = None
    chosen_scale = 1.0

    for candidate in [1.0 - 0.04 * index for index in range(11)]:
        if candidate < float(style["min_text_scale"]):
            break

        layout = _layout_for_scale(style, texts, (width, height), candidate, font_choices)

        if layout["bottom"] <= layout["safe_zone"]["bottom"]:
            chosen_scale = candidate
            break

    if layout is None or layout["bottom"] > layout["safe_zone"]["bottom"]:
        raise TypographyError(
            "POSTER_TYPESET_OVERFLOW",
            "文案过长，无法在顶部安全区域完整排入且不遮挡产品。请缩短宣传标题或宣传语后重试。",
            422,
        )

    layout["style_key"] = style_key
    layout["engine"] = f"Pillow {PIL_VERSION} + FreeType"
    layout["font_fallback_used"] = used_fallback
    layout["fit_scale"] = chosen_scale
    layout["copy"] = normalized
    drawing_image = scrim.copy()
    draw = ImageDraw.Draw(drawing_image)
    checks: list[dict] = []
    min_contrast: float | None = None
    hard_contrast_floor = 4.5

    for element in layout["elements"]:
        if element["kind"] == "rule":
            x = float(element["x"])
            y = float(element["y"])
            rule_width = float(element["width"])
            rule_height = int(element["height"])
            draw.rectangle(
                [int(round(x)), int(round(y)), int(round(x + rule_width)) - 1, int(round(y + rule_height)) - 1],
                fill=tuple(_parse_color(element["color"])),
            )
            continue

        family, weight, _fallback = font_choices[element["role"]]
        font = _load_font(family, int(element["font_size_px"]), weight)
        color_rgb = _parse_color(element["color"])
        element_checks = []

        for line, line_x, line_y in zip(element["lines"], element["line_lefts"], element["line_tops"]):
            if not line.strip():
                continue

            bbox = font.getbbox(line)
            element_checks.append(
                (
                    float(line_x) + float(bbox[0]),
                    float(line_y) + float(bbox[1]),
                    float(line_x) + float(bbox[2]),
                    float(line_y) + float(bbox[3]),
                )
            )

        layer_min = None

        for left, top, right, bottom in element_checks:
            ratio = _min_contrast_in_rect(drawing_image, (left, top, right, bottom), color_rgb)

            if ratio is not None and (layer_min is None or ratio < layer_min):
                layer_min = ratio

        threshold = 3.0 if element["role"] == "title" else hard_contrast_floor
        element["min_contrast"] = round(layer_min, 2) if layer_min is not None else None
        element["contrast_threshold"] = threshold
        element["contrast_passed"] = bool(layer_min is not None and layer_min >= threshold)

        if layer_min is not None and (min_contrast is None or layer_min < min_contrast):
            min_contrast = layer_min

        for line, line_x, line_y in zip(element["lines"], element["line_lefts"], element["line_tops"]):
            if not line.strip():
                continue

            draw.text(
                (line_x, line_y),
                line,
                font=font,
                fill=color_rgb,
                anchor="la",
            )

        normalized_rendered = re.sub(r"\s+", "", "".join(element["lines"]))
        normalized_expected = re.sub(r"\s+", "", element["text"])
        element["text_complete"] = normalized_rendered == normalized_expected
        checks.append(element)

    rendered = drawing_image.convert("RGB")
    output = io.BytesIO()

    try:
        rendered.save(output, format="PNG", optimize=True)
    except Exception as error:  # noqa: BLE001
        raise TypographyError("POSTER_TYPESET_RENDER_FAILED", f"文字海报渲染失败：{error}", 500) from None

    image_bytes = output.getvalue()
    layout["checks"] = {
        "all_text_supported": all(element.get("text_complete", False) for element in checks),
        "all_contrast_passed": all(element.get("contrast_passed", False) for element in checks),
        "min_contrast": round(min_contrast, 2) if min_contrast is not None else None,
        "text_layers": [
            {
                "role": element["role"],
                "role_label": element["role_label"],
                "lines": len(element["lines"]),
                "text_complete": element["text_complete"],
                "min_contrast": element["min_contrast"],
                "contrast_passed": element["contrast_passed"],
            }
            for element in checks
        ],
        "fonts_used": [
            {
                "family": spec["family"],
                "license": spec["license"],
                "license_file": spec["license_file"],
            }
            for spec in layout["used_fonts"]
        ],
    }

    return {
        "image_bytes": image_bytes,
        "media_type": "image/png",
        "width": width,
        "height": height,
        "layout": layout,
    }


def describe_styles() -> dict[str, dict]:
    """返回供接口/说明展示的字体、字号、颜色、位置摘要。"""
    styles = {}

    for style_key in ("guofeng", "youth", "minimal"):
        style = STYLE_PRESETS[style_key]
        text_elements = []

        for element in style["elements"]:
            if element["kind"] != "text":
                continue

            spec = FONT_SPECS[element["font"]]
            text_elements.append(
                {
                    "role": element["role"],
                    "role_label": ROLE_LABELS.get(element["role"], element["role"]),
                    "font_family": spec["family"],
                    "font_family_zh": spec["family_zh"],
                    "font_weight": element.get("weight"),
                    "font_size_px": element["size"],
                    "color": element["color"],
                    "position": POSITION_LABELS.get(style["align"], POSITION_LABELS["left"]),
                    "line_height_ratio": element["line_height"],
                }
            )

        styles[style_key] = {
            "label": style["label"],
            "align": style["align"],
            "position": POSITION_LABELS.get(style["align"], POSITION_LABELS["left"]),
            "layers": text_elements,
            "safe_bottom_design_px": style["safe_bottom"],
            "scrim": bool(style.get("scrim")),
        }

    return styles


def describe_fonts() -> list[dict[str, str]]:
    return [
        {
            "key": key,
            "family": spec["family"],
            "family_zh": spec["family_zh"],
            "file": f"assets/fonts/{spec['file']}",
            "license": spec["license"],
            "license_file": spec["license_file"],
            "source": spec["source"],
        }
        for key, spec in FONT_SPECS.items()
    ]
