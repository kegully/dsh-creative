#!/usr/bin/env python3
"""AI创意坊 v0.6 海报中文文字排版检查（v0.5 起沿用）。

检查不访问网络，也不读写真实的产品资料与海报：
  - 使用项目内置的 Noto Sans SC / ZCOOL XiaoWei 字体在合成底图上排版；
  - 检查标题、宣传语、产品名称和产品信息四层文字完整、对比度达标；
  - 使用临时目录检查服务端 poster_image 保存、base_image 对应关系、
    失败时保留旧成品，以及底图更新时清理过期文字海报。

用法：
  python tests/typography_check.py
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import uuid
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
FONT_DIR = ROOT / "assets" / "fonts"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class CheckFailure(AssertionError):
    pass


CHECKS = 0


def check(condition: bool, label: str) -> None:
    global CHECKS
    CHECKS += 1

    if not condition:
        raise CheckFailure(label)

    print(f"PASS  {label}", flush=True)


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def make_synthetic_base() -> bytes:
    width, height = 960, 1280
    image = Image.new("RGB", (width, height), (205, 193, 172))
    draw = ImageDraw.Draw(image)

    for y in range(height):
        ratio = y / max(1, height - 1)
        color = (
            int(232 - 48 * ratio),
            int(222 - 58 * ratio),
            int(206 - 74 * ratio),
        )
        draw.line([(0, y), (width, y)], fill=color)

    # 下方一个产品轮廓，只用来模拟真实海报的主体位置。
    draw.ellipse((225, 520, 735, 1030), fill=(236, 231, 220), outline=(86, 100, 145), width=8)
    draw.rectangle((355, 930, 605, 1030), fill=(228, 219, 201))

    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


def build_sample() -> tuple[dict, dict]:
    product = {
        "name": "青花缠枝莲纹品茗杯",
        "category": "陶瓷杯",
        "appearance": "敞口深腹圈足，白底外壁绘蓝色缠枝花卉纹样，表面为光滑釉面。",
        "colors": "白色、蓝色",
        "culture": "青花式装饰特征。",
        "sellingPoints": "白底蓝花，缠枝花卉纹样环绕杯身。",
    }
    copy = {
        "title": "白底蓝花，一杯清雅",
        "slogan": "白底蓝花，缠枝花卉环绕杯身；敞口深腹，圈足承托，日常一握，自有清雅。",
    }
    return product, copy


def check_fonts_and_settings(typography) -> None:
    fonts = typography.describe_fonts()
    check(len(fonts) == 2, "项目配置了两款可合法使用的中文字体")

    for font in fonts:
        path = ROOT / font["file"]
        license_file = ROOT / font["license_file"]
        check(path.is_file() and path.stat().st_size > 100_000, f"{font['family']} 字体文件存在且非空")
        check(
            license_file.is_file() and "SIL OPEN FONT LICENSE" in license_file.read_text(encoding="utf-8").upper(),
            f"{font['family']} 随项目提供 OFL 许可文本",
        )
        check(
            font["family_zh"] and font["license"] == "SIL Open Font License 1.1",
            f"{font['family']} 的合法许可信息已登记",
        )

    styles = typography.describe_styles()
    check(set(styles) == {"guofeng", "youth", "minimal"}, "三款排版预设齐全")

    for style_key, style in styles.items():
        layers = style.get("layers") or []
        roles = [layer.get("role") for layer in layers]
        check(
            roles == ["kicker", "title", "slogan", "footer"],
            f"{style_key} 按产品名称 / 标题 / 宣传语 / 产品信息四层设置",
        )
        check(
            all(layer.get("font_family") and layer.get("font_size_px") and layer.get("color") and layer.get("position") for layer in layers),
            f"{style_key} 每层都设置了字体、字号、颜色与位置",
        )


def check_rendering(typography, product: dict, copy: dict, base_bytes: bytes) -> dict:
    rendered_by_style = {}

    for style_key in ("guofeng", "youth", "minimal"):
        result = typography.render_poster(base_bytes, style_key=style_key, copy=copy, product=product)
        layout = result["layout"]
        checks = layout["checks"]
        layers = {element["role"]: element for element in layout["elements"] if element["kind"] == "text"}
        rendered_by_style[style_key] = result

        check(result["media_type"] == "image/png", f"{style_key} 输出 PNG")
        check((result["width"], result["height"]) == (960, 1280), f"{style_key} 保持底图尺寸")
        check(result["image_bytes"][:8] == b"\x89PNG\r\n\x1a\n", f"{style_key} 输出是有效 PNG 字节")
        check(checks["all_text_supported"] is True, f"{style_key} 标题、宣传语与辅助文字完整")
        check(checks["all_contrast_passed"] is True, f"{style_key} 文字对比度检查通过")
        check((checks["min_contrast"] or 0) >= 4.5, f"{style_key} 最小对比度达到 4.5")
        check(layout["bottom"] <= layout["safe_zone"]["bottom"], f"{style_key} 文字位于产品上方安全区")

        check(layers.keys() == {"kicker", "title", "slogan", "footer"}, f"{style_key} 四层文字齐全")
        check("".join(layers["title"]["lines"]) == copy["title"], f"{style_key} 标题全文渲染不截断")
        check("".join(layers["slogan"]["lines"]) == copy["slogan"], f"{style_key} 宣传语全文渲染不截断")
        check(product["name"] in layers["kicker"]["text"], f"{style_key} 产品名称层使用已确认名称")
        check(
            product["category"] in layers["footer"]["text"] and product["colors"] in layers["footer"]["text"],
            f"{style_key} 产品信息层使用已确认类别与颜色",
        )
        check(layers["title"]["font_family"] in {"Noto Sans SC", "ZCOOL XiaoWei"}, f"{style_key} 标题使用项目字体")
        check("SIL Open Font License" in json.dumps(checks["fonts_used"], ensure_ascii=False), f"{style_key} 记录了字体许可")

        output_image = Image.open(io.BytesIO(result["image_bytes"])).convert("RGB")
        check(output_image.size == (960, 1280), f"{style_key} 输出图片可再次解码")

    return rendered_by_style


def check_server_typeset(server, base_bytes: bytes, product: dict, copy: dict) -> None:
    temp_dir = ROOT / ".runtime" / f"typography-check-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    poster_dir = temp_dir / "posters"
    poster_dir.mkdir(parents=True, exist_ok=True)
    base_file = poster_dir / "guofeng-base.png"
    base_file.write_bytes(base_bytes)
    base_modified_ns = base_file.stat().st_mtime_ns
    relative_base = base_file.relative_to(ROOT).as_posix()
    now = server._utc_now_iso()
    state = server._empty_poster_state()
    state["styles"]["guofeng"]["base_image"] = {
        "file": "guofeng-base.png",
        "relative_path": relative_base,
        "url": "/api/posters/image?style=guofeng&kind=base",
        "media_type": "image/png",
        "width": 960,
        "height": 1280,
        "bytes": len(base_bytes),
        "saved_at": now,
        "seed": 424242,
        "model": "test-only-model",
    }
    state["styles"]["guofeng"]["status"] = "ready"
    state["updatedAt"] = now
    (poster_dir / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    def fake_capture():
        return {"product": product, "copy": copy}

    try:
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(server, "RUNTIME_DIR", temp_dir))
            stack.enter_context(mock.patch.object(server, "POSTER_STATE_DIR", poster_dir))
            stack.enter_context(mock.patch.object(server, "POSTER_STATE_FILE", poster_dir / "state.json"))
            stack.enter_context(mock.patch.object(server, "SILICONFLOW_RATE_FILE", temp_dir / "rate.json"))
            stack.enter_context(mock.patch.object(server, "_siliconflow_api_key", lambda: "unit-test-key"))
            stack.enter_context(mock.patch.object(server, "_capture_typeset_prerequisites", fake_capture))
            server_typography = server._load_typography_module()

            result = server._typeset_poster_for_style("guofeng")
            poster = result["poster"]
            poster_image = poster["poster_image"]
            check(result["ok"] is True and poster_image is not None, "服务端排版成功并写入 poster_image")
            check(poster["typeset"]["status"] == "ready", "排版成功状态写入 typeset.ready")
            check(poster["base_image"] is not None, "服务端排版不删除 base_image")
            check(base_file.stat().st_mtime_ns == base_modified_ns, "服务端排版不修改 base_image 文件")
            check(hashlib.sha256(base_file.read_bytes()).hexdigest() == poster_image["base_image"]["sha256"], "poster_image 记录当前 base_image 的哈希")
            check(
                poster_image["base_image"]["file"] == "guofeng-base.png"
                and poster_image["base_image"]["relative_path"] == relative_base,
                "poster_image 保存与 base_image 的对应关系",
            )
            poster_file = ROOT / poster_image["relative_path"]
            check(poster_file.is_file(), "poster_image 文件保存到独立路径")
            check(hashlib.sha256(poster_file.read_bytes()).hexdigest() == poster_image["sha256"], "poster_image 自身哈希已保存")
            check(poster_file.read_bytes() != base_bytes, "poster_image 与 base_image 内容不同")

            saved_state = json.loads((poster_dir / "state.json").read_text(encoding="utf-8"))
            saved_style = saved_state["styles"]["guofeng"]
            check(saved_style["typeset"]["last_attempt"]["typography"]["checks"]["all_contrast_passed"] is True, "状态保存排版对比度检查")
            check(
                saved_style["typeset"]["last_attempt"]["typography"]["checks"]["all_text_supported"] is True,
                "状态保存文字完整性检查",
            )
            check("unit-test-key" not in json.dumps(result, ensure_ascii=False), "排版响应不出现 API Key")

            # 用同一套字体配置再次排版，但让渲染器抛出溢出错误；旧成品必须保留。
            with mock.patch.object(
                server_typography,
                "render_poster",
                side_effect=server_typography.TypographyError(
                    "POSTER_TYPESET_OVERFLOW",
                    "mock overflow",
                    422,
                ),
            ):
                try:
                    server._typeset_poster_for_style("guofeng")
                except server.ApiError as error:
                    failed = error
                else:
                    raise CheckFailure("文字渲染异常时没有抛出 ApiError")

            check(failed.code == "POSTER_TYPESET_OVERFLOW", "渲染失败错误码原样返回")
            failed_state = json.loads((poster_dir / "state.json").read_text(encoding="utf-8"))["styles"]["guofeng"]
            check(failed_state["poster_image"] is not None, "排版失败后保留旧 poster_image")
            check((ROOT / failed_state["poster_image"]["relative_path"]).is_file(), "排版失败后旧 poster_image 文件仍在")
            check(failed_state["typeset"]["status"] == "error", "排版失败记录到 typeset")

            # 底图更新后，旧文字海报必须失效，以免对应关系错误。
            new_base = {
                "file": "guofeng-base.png",
                "relative_path": relative_base,
                "url": "/api/posters/image?style=guofeng&kind=base",
                "media_type": "image/png",
                "width": 960,
                "height": 1280,
                "bytes": len(base_bytes),
                "saved_at": server._utc_now_iso(),
                "seed": 424243,
                "model": "test-only-model",
            }
            server._record_poster_success("guofeng", new_base, {"status": "success"}, server._utc_now_iso())
            invalidated = json.loads((poster_dir / "state.json").read_text(encoding="utf-8"))["styles"]["guofeng"]
            check(invalidated["poster_image"] is None, "底图更新后清除过期 poster_image")
            check(invalidated["typeset"]["status"] == "idle", "底图更新后文字排版状态回到 idle")
            check(not poster_file.exists(), "底图更新后删除旧 poster_image 文件")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    server = load_module(ROOT / "server.py", "ai_creative_server_typography_check")
    typography = load_module(ROOT / "poster_typography.py", "ai_creative_typography_check")
    product, copy = build_sample()
    base_bytes = make_synthetic_base()

    try:
        check_fonts_and_settings(typography)
        check_rendering(typography, product, copy, base_bytes)
        check_server_typeset(server, base_bytes, product, copy)
        print(f"\n全部通过：{CHECKS} 项。", flush=True)
        return 0
    except CheckFailure as error:
        print(f"\nFAIL  {error}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
