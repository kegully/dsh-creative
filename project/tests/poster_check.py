#!/usr/bin/env python3
"""AI创意坊 v0.6 海报后端离线检查（v0.5 起沿用）。

不访问网络、不读取真实的 .env，也不触碰当前工作台的产品资料与已生成海报：
  - 用已确认产品样例验证三套提示词包含产品事实，并在背景、占比、装饰、
    光线四个维度两两不同；
  - 用临时目录和模拟的 SiliconFlow 响应验证图片请求参数、参考图 Base64、
    底图保存、状态写入，以及失败时保留旧底图；
  - 用临时限流文件验证每日 400 张上限和滚动 60 秒最多 2 张的本地限流。
  - 文字排版、字体许可、poster_image 对应关系与旧成品清理见 tests/typography_check.py。

用法：
  python tests/poster_check.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import time
import uuid
from contextlib import ExitStack
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_IMAGE = ROOT / "tests" / "fixtures" / "reupload-product.png"


class CheckFailure(AssertionError):
    pass


CHECKS = 0


def check(condition: bool, label: str) -> None:
    global CHECKS
    CHECKS += 1

    if not condition:
        raise CheckFailure(label)

    print(f"PASS  {label}", flush=True)


def load_server() -> object:
    spec = importlib.util.spec_from_file_location("ai_creative_server_poster_check", ROOT / "server.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def build_prerequisites(server: object, image_bytes: bytes) -> tuple[dict, dict]:
    width, height = server._image_dimensions_from_bytes(image_bytes, "image/png")
    product = {
        "name": "青花缠枝莲纹品茗杯",
        "category": "陶瓷杯",
        "appearance": "一只敞口、深腹、圈足的小杯，白底外壁绘蓝色缠枝花卉纹样，表面为光滑釉面。",
        "colors": "白色、蓝色",
        "culture": "青花式装饰特征。",
        "sellingPoints": "白底蓝花，缠枝花卉纹样环绕杯身。",
    }
    reference = {
        "id": "unit-test-image",
        "name": "fixture.png",
        "media_type": "image/png",
        "width": width,
        "height": height,
        "bytes": len(image_bytes),
    }
    prerequisites = {
        "product": product,
        "confirmed_at": "2026-12-20T04:00:00.000Z",
        "product_revision": 1,
        "image_bytes": image_bytes,
        "image": reference,
    }
    return prerequisites, product


def check_prompts(server: object, product: dict) -> dict:
    prompts = {}
    negatives = {}

    for style_key in server.POSTER_STYLE_ORDER:
        prompt, negative = server._build_poster_prompt(style_key, product)
        prompts[style_key] = prompt
        negatives[style_key] = negative
        style = server.POSTER_STYLES[style_key]
        check(product["name"] in prompt, f"{style_key} 提示词包含已确认产品名称")
        check(product["colors"] in prompt, f"{style_key} 提示词包含主要颜色")
        check(product["appearance"] in prompt, f"{style_key} 提示词包含核心外观特征")
        check(
            "参考图" in prompt and ("完全重做" in prompt or "替换背景" in prompt),
            f"{style_key} 提示词写明使用参考图并重做背景",
        )
        check(
            all(style[field] in prompt for field in ("background", "placement", "decorations", "lighting")),
            f"{style_key} 提示词包含背景、占比、装饰、光线四项风格设定",
        )
        check(style["negative_extra"] in negative, f"{style_key} 负向提示词包含风格专属排除项")

    check(len(set(prompts.values())) == 3, "三套提示词两两不同")

    for field in ("style_line", "background", "placement", "decorations", "lighting", "negative_extra"):
        values = {server.POSTER_STYLES[key][field] for key in server.POSTER_STYLE_ORDER}
        check(len(values) == 3, f"三种风格的 {field} 明显不同")

    return prompts


def check_rate_limits(server: object, temp_dir: Path) -> None:
    rate_file = temp_dir / "siliconflow-rate.json"
    now = time.time()
    today = server._beijing_date(now)
    rate_file.write_text(
        json.dumps({"date": today, "generated_today": 400, "request_starts": []}),
        encoding="utf-8",
    )

    try:
        server._reserve_siliconflow_slot()
    except server.ApiError as error:
        check(error.code == "SILICONFLOW_DAILY_LIMIT", "每日 400 张上限会被本地限流拒绝")
    else:
        raise CheckFailure("达到每日 400 张后仍放行请求")

    rate_file.write_text(
        json.dumps({"date": today, "generated_today": 0, "request_starts": [now, now]}),
        encoding="utf-8",
    )
    clock = {"now": now}

    def fake_time() -> float:
        return clock["now"]

    def fake_sleep(seconds: float) -> None:
        clock["now"] += float(seconds)

    with mock.patch.object(server.time, "time", new=fake_time), mock.patch.object(server.time, "sleep", new=fake_sleep):
        server._reserve_siliconflow_slot()

    waited = clock["now"] - now
    check(waited >= 59.9, "滚动 60 秒内第 3 个请求会等待到窗口释放")
    saved = json.loads(rate_file.read_text(encoding="utf-8"))
    check(saved.get("generated_today") == 0, "请求占位不计入每日成功张数")
    check(saved.get("date") == today, "限流日期按北京时间自然日记录")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    server = load_server()
    fixture_bytes = FIXTURE_IMAGE.read_bytes()
    prerequisites, product = build_prerequisites(server, fixture_bytes)
    temp_dir = ROOT / ".runtime" / f"poster-check-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    poster_dir = temp_dir / "posters"
    temp_dir.mkdir(parents=True, exist_ok=True)
    payloads: list[dict] = []
    provider_behavior = {"fail": False}

    def fake_provider_call(api_key: str, payload: dict) -> tuple[int, object, dict]:
        payloads.append(payload)

        if provider_behavior["fail"]:
            return 400, {"error": {"message": "mock provider rejected", "code": "mock_invalid"}}, {
                "trace_id": "unit-test-failure"
            }

        return 200, {
            "images": [{"url": "https://example.invalid/mock-poster.png"}],
            "seed": 424242,
            "timings": {"inference": 0.01},
        }, {"trace_id": "unit-test-success"}

    try:
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(server, "RUNTIME_DIR", temp_dir))
            stack.enter_context(mock.patch.object(server, "POSTER_STATE_DIR", poster_dir))
            stack.enter_context(mock.patch.object(server, "POSTER_STATE_FILE", poster_dir / "state.json"))
            stack.enter_context(mock.patch.object(server, "SILICONFLOW_RATE_FILE", temp_dir / "siliconflow-rate.json"))
            stack.enter_context(mock.patch.object(server, "_siliconflow_api_key", lambda: "unit-test-key"))

            check_prompts(server, product)
            check(
                server.POSTER_STYLE_ORDER == ("guofeng", "youth", "minimal"),
                "海报风格固定按 guofeng、youth、minimal 依次排列",
            )

            with ExitStack() as generation_stack:
                generation_stack.enter_context(
                    mock.patch.object(server, "_capture_poster_prerequisites", lambda: prerequisites)
                )
                generation_stack.enter_context(mock.patch.object(server, "_reserve_siliconflow_slot", lambda: None))
                generation_stack.enter_context(
                    mock.patch.object(server, "_record_siliconflow_generated_image", lambda: None)
                )
                generation_stack.enter_context(
                    mock.patch.object(server, "_call_siliconflow_images", fake_provider_call)
                )
                generation_stack.enter_context(
                    mock.patch.object(
                        server,
                        "_download_generated_poster_image",
                        lambda url: (fixture_bytes, "image/png", "image/png"),
                    )
                )

                caused_error = None

                try:
                    result = server._generate_poster_for_style("guofeng")
                except server.ApiError as error:
                    caused_error = error
                    result = None

                check(caused_error is None and isinstance(result, dict), "模拟成功调用生成 guofeng 底图")
                assert result is not None
                check(result.get("ok") is True and result.get("style") == "guofeng", "成功响应包含风格与结果")
                check(result["poster"]["base_image"]["media_type"] == "image/png", "底图媒体类型按实际图片检测")
                check(result["poster"]["poster_image"] is None, "生成新底图后 poster_image 为 null")
                check(result["poster"]["status"] == "ready", "成功状态写入 ready")
                saved_relative = result["poster"]["base_image"]["relative_path"]
                check((ROOT / saved_relative).is_file(), "base_image 文件实际保存到临时目录")
                check(payloads and payloads[0].get("model") == "Kwai-Kolors/Kolors", "请求使用 Kwai-Kolors/Kolors")
                check("batch_size" not in payloads[0], "请求不再携带已下线的 batch_size 字段")
                check(
                    payloads[0].get("image_size") == "960x1280"
                    and isinstance(payloads[0].get("num_inference_steps"), int)
                    and isinstance(payloads[0].get("guidance_scale"), (int, float)),
                    "请求包含 image_size、num_inference_steps 与 guidance_scale",
                )
                reference_url = payloads[0]["images"][0]["url"]
                check(
                    reference_url.startswith("data:image/png;base64,"),
                    "参考图以 Base64 data URL 随 images 参数发送",
                )
                request_summary = result["poster"]["last_attempt"]["request_parameters"]
                check(
                    request_summary["images"][0]["url"].startswith("data:image/png;base64,<参考图已作为 Base64"),
                    "状态中的请求参数仅保留参考图摘要，不保存完整 Base64",
                )
                check(
                    "unit-test-key" not in json.dumps(result, ensure_ascii=False),
                    "生成响应与状态中不出现 API Key",
                )

                provider_behavior["fail"] = True

                try:
                    server._generate_poster_for_style("guofeng")
                except server.ApiError as error:
                    failure = error
                else:
                    raise CheckFailure("模拟供应商拒绝请求时没有抛出 ApiError")

                check(failure.code == "SILICONFLOW_REQUEST_REJECTED", "供应商 400 映射为请求被拒绝错误")
                state = json.loads((poster_dir / "state.json").read_text(encoding="utf-8"))
                style_state = state["styles"]["guofeng"]
                check(style_state["base_image"] is not None, "失败后保留原有 base_image")
                check((ROOT / style_state["base_image"]["relative_path"]).is_file(), "失败后旧底图文件仍存在")
                check(style_state["status"] == "error", "失败状态写入 error")
                check(style_state["error"]["code"] == "SILICONFLOW_REQUEST_REJECTED", "失败原因写入当前风格")
                check(style_state["poster_image"] is None, "失败后 poster_image 仍为 null")
                check(style_state["last_attempt"]["status"] == "error", "失败记录写入 last_attempt")
                check(style_state["last_attempt"]["provider_status"] == 400, "失败记录保留供应商 HTTP 状态")

            check_rate_limits(server, temp_dir)

        print(f"\n全部通过：{CHECKS} 项。", flush=True)
        return 0
    except CheckFailure as error:
        print(f"\nFAIL  {error}", flush=True)
        return 1
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
