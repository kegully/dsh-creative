#!/usr/bin/env python3
"""AI创意坊 v0.6 产品宣传视频后端离线检查。

检查不访问真实 SiliconFlow、不读取真实 .env，也不触碰工作台真实产品和视频状态：
  - 验证视频提示词包含产品信息、风格与缓慢推进/局部特写要求；
  - 验证原始 base_image 被等比适配为 9:16，且不被修改；
  - 使用临时目录验证选素材、修改提示词、提交、轮询、下载、保存；
  - 验证重复提交被拒绝、失败保留旧视频、成功后写 outputs/videos；
  - 用临时 HTTP 服务验证参考图和视频的 GET/HEAD/Range 行为。

真实视频生成不会由本脚本触发；请求模型的部分用测试替身和本地模拟端点验证。

用法：
  python tests/video_check.py
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import importlib.util
import io
import json
import os
import shutil
import sys
import threading
import uuid
from contextlib import ExitStack
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw, ImageOps


ROOT = Path(__file__).resolve().parents[1]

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


def make_source_image() -> bytes:
    width, height = 960, 1280
    image = Image.new("RGB", (width, height), (223, 213, 197))
    draw = ImageDraw.Draw(image)

    for y in range(height):
        ratio = y / (height - 1)
        draw.line(
            [(0, y), (width, y)],
            fill=(
                int(230 - 35 * ratio),
                int(220 - 45 * ratio),
                int(205 - 55 * ratio),
            ),
        )

    draw.rectangle((180, 500, 780, 1040), fill=(240, 235, 224), outline=(37, 71, 128), width=10)
    draw.ellipse((310, 400, 650, 540), outline=(37, 71, 128), width=10)
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


def sample_product() -> dict:
    return {
        "name": "青花缠枝莲纹品茗杯",
        "category": "陶瓷杯",
        "appearance": "敞口深腹圈足，白底外壁绘蓝色缠枝花卉纹样，表面为光滑釉面。",
        "colors": "白色、蓝色",
        "culture": "青花式装饰特征。",
        "sellingPoints": "白底蓝花，缠枝花卉纹样环绕杯身。",
    }


def check_prompt_module(module, product: dict) -> None:
    prompts = {}

    for style_key, mood_keyword in (
        ("guofeng", "国风典雅"),
        ("youth", "年轻潮流"),
        ("minimal", "极简高级"),
    ):
        prompt = module.build_video_prompt(product, style_key)
        prompts[style_key] = prompt
        check(product["name"] in prompt, f"{style_key} 提示词包含产品名称")
        check(product["colors"] in prompt, f"{style_key} 提示词包含主要颜色")
        check(product["appearance"][:20] in prompt, f"{style_key} 提示词包含外观特征")
        check(mood_keyword in prompt, f"{style_key} 提示词包含所选海报风格")
        check("缓慢向前推进" in prompt, f"{style_key} 提示词包含缓慢推进")
        check("局部特写" in prompt, f"{style_key} 提示词包含局部特写")
        check("不拉伸变形" in prompt, f"{style_key} 提示词要求产品不拉伸变形")
        check("文字" in prompt and "logo" in prompt, f"{style_key} 提示词约束新增文字与 logo")
        check(len(prompt) <= module.VIDEO_PROMPT_AUTO_LIMIT, f"{style_key} 提示词未超过自动生成上限")

    check(len(set(prompts.values())) == 3, "三款风格的视频提示词互不相同")

    try:
        module.build_video_prompt(product, "bad-style")
    except module.VideoGenerationError as error:
        check(error.code == "INVALID_POSTER_STYLE", "未知海报风格不会生成视频提示词")
    else:
        raise CheckFailure("未知海报风格没有报错")

    try:
        module.build_video_prompt({}, "guofeng")
    except module.VideoGenerationError as error:
        check(error.code == "VIDEO_PREREQUISITES_MISSING", "缺少产品信息时拒绝生成提示词")
    else:
        raise CheckFailure("缺少产品信息时没有报错")


def check_reference_module(module, source_bytes: bytes) -> str:
    source_hash = hashlib.sha256(source_bytes).hexdigest()
    result = module.prepare_reference_frame(source_bytes)
    check(result["media_type"] == "image/png", "视频首帧输出为 PNG")
    check((result["width"], result["height"]) == (720, 1280), "视频首帧为 9:16、720×1280")
    check(result["source_width"] == 960 and result["source_height"] == 1280, "视频首帧记录原始底图尺寸")
    check(result["source_ratio"] == "3:4" and result["target_ratio"] == "9:16", "视频首帧记录 3:4 → 9:16 适配")
    check(result["adaptation"]["method"] == "center-crop", "视频首帧采用居中裁切适配，不拉伸")
    check(hashlib.sha256(source_bytes).hexdigest() == source_hash, "视频首帧适配不修改原始底图字节")

    with Image.open(io.BytesIO(source_bytes)) as source:
        expected = ImageOps.fit(
            source.convert("RGB"),
            (720, 1280),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        )
        actual = Image.open(io.BytesIO(result["image_bytes"])).convert("RGB")
        check(actual.tobytes() == expected.tobytes(), "视频首帧像素等于等比裁切结果")

    try:
        module.prepare_reference_frame(b"not an image")
    except module.VideoGenerationError as error:
        check(error.code == "VIDEO_REFERENCE_INVALID", "损坏底图会被视频首帧适配拒绝")
    else:
        raise CheckFailure("损坏底图没有报错")

    return hashlib.sha256(result["image_bytes"]).hexdigest()


def read_response(connection: http.client.HTTPConnection, method: str, path: str, headers: dict | None = None):
    connection.request(method, path, headers=headers or {})
    response = connection.getresponse()
    raw = response.read()
    return response.status, raw, {
        "content_type": response.getheader("Content-Type"),
        "content_length": response.getheader("Content-Length"),
        "content_range": response.getheader("Content-Range"),
        "accept_ranges": response.getheader("Accept-Ranges"),
        "allow": response.getheader("Allow"),
    }


def check_direct_flow(server, module, source_bytes: bytes, product: dict) -> None:
    temp_dir = ROOT / ".runtime" / f"video-check-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    poster_dir = temp_dir / "posters"
    video_dir = temp_dir / "video"
    reference_dir = video_dir / "references"
    output_dir = temp_dir / "outputs" / "videos"
    poster_dir.mkdir(parents=True, exist_ok=True)
    reference_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    base_file = poster_dir / "guofeng-base.png"
    base_file.write_bytes(source_bytes)
    now = server._utc_now_iso()
    base_state = server._empty_poster_state()
    base_state["updatedAt"] = now
    base_state["styles"]["guofeng"]["base_image"] = {
        "file": "guofeng-base.png",
        "relative_path": base_file.relative_to(ROOT).as_posix(),
        "url": "/api/posters/image?style=guofeng&kind=base",
        "media_type": "image/png",
        "width": 960,
        "height": 1280,
        "bytes": len(source_bytes),
        "saved_at": now,
        "seed": 424242,
        "model": "test-only-model",
    }
    base_state["styles"]["guofeng"]["status"] = "ready"

    product_holder = {
        "product": product,
        "digest": hashlib.sha256(
            json.dumps(product, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest(),
    }
    provider = {
        "submit_calls": [],
        "status_calls": [],
        "status_queue": [],
        "download_calls": [],
        "submit_error": None,
        "download_error": None,
        "next_request_id": "video-test-request-0001",
        "video_bytes": b"\x00\x00\x00\x18ftypmp42" + bytes(range(128)),
    }
    pollers_started = []

    def fake_capture():
        return product_holder["product"], product_holder["digest"]

    def fake_submit(api_key, payload):
        provider["submit_calls"].append({"api_key": api_key, "payload": payload})

        if provider["submit_error"] is not None:
            raise provider["submit_error"]

        request_id = provider["next_request_id"]
        return request_id, {"requestId": request_id}, {"trace_id": "test-trace"}

    def fake_status(api_key, request_id):
        provider["status_calls"].append({"api_key": api_key, "request_id": request_id})

        if not provider["status_queue"]:
            raise AssertionError("没有配置模拟视频状态")

        item = provider["status_queue"].pop(0)
        return item

    def fake_download(url):
        provider["download_calls"].append(url)

        if provider["download_error"] is not None:
            raise provider["download_error"]

        return provider["video_bytes"], "video/mp4", "video/mp4"

    def fake_start_poller(request_id):
        pollers_started.append(request_id)
        return True

    try:
        with ExitStack() as stack:
            for name, value in (
                ("RUNTIME_DIR", temp_dir),
                ("POSTER_STATE_DIR", poster_dir),
                ("POSTER_STATE_FILE", poster_dir / "state.json"),
                ("VIDEO_STATE_DIR", video_dir),
                ("VIDEO_STATE_FILE", video_dir / "state.json"),
                ("VIDEO_REFERENCE_DIR", reference_dir),
                ("OUTPUT_VIDEO_DIR", output_dir),
                ("SILICONFLOW_VIDEO_SUBMIT_URL", "https://api.siliconflow.cn/v1/video/submit"),
                ("SILICONFLOW_VIDEO_STATUS_URL", "https://api.siliconflow.cn/v1/video/status"),
            ):
                stack.enter_context(mock.patch.object(server, name, value))

            stack.enter_context(mock.patch.object(server, "_capture_video_product", fake_capture))
            stack.enter_context(mock.patch.object(server, "_siliconflow_api_key", lambda: "unit-test-key"))
            stack.enter_context(mock.patch.object(server, "_call_siliconflow_video_submit", fake_submit))
            stack.enter_context(mock.patch.object(server, "_call_siliconflow_video_status", fake_status))
            stack.enter_context(mock.patch.object(server, "_download_generated_video", fake_download))
            stack.enter_context(mock.patch.object(server, "_start_video_poller", fake_start_poller))

            server._write_poster_state_unlocked(base_state)

            generation = server._video_generation_summary()
            check(generation["available"] is True, "视频生成能力可用")
            check(
                generation["model"] == "MiniMaxAI/MiniMax-H3"
                and generation["duration"] == 5
                and generation["resolution"] == "480p"
                and generation["ratio"] == "9:16",
                "视频默认参数为 MiniMax-H3 / 5 秒 / 480p / 9:16",
            )
            check(generation["output_directory"] == "outputs/videos", "视频默认保存目录为 outputs/videos")

            initial = server._load_video_state()
            check(initial["selection"]["style"] is None and initial["job"]["status"] == "idle", "初始没有视频素材和任务")

            selected = server._select_video_source("guofeng")
            selection = selected["selection"]
            check(selection["style"] == "guofeng" and selection["style_name"] == "国风典雅", "选择国风典雅视频素材")
            check(selection["prompt_source"] == "auto" and "缓慢向前推进" in selection["prompt"], "选素材后自动生成视频提示词")
            check(selection["base_image"]["sha256"] == hashlib.sha256(source_bytes).hexdigest(), "选素材记录原始底图哈希")
            reference = selection["reference_image"]
            reference_path = ROOT / reference["relative_path"]
            check(reference_path.is_file(), "视频首帧参考图已保存")
            check(reference["target_ratio"] == "9:16" and reference["width"] == 720 and reference["height"] == 1280, "参考首帧保存 9:16 元数据")
            check(reference["source_base_image"]["sha256"] == selection["base_image"]["sha256"], "参考首帧记录与底图的对应关系")
            check(hashlib.sha256(source_bytes).hexdigest() == selection["base_image"]["sha256"], "选素材不修改原始底图")
            check(hashlib.sha256(reference_path.read_bytes()).hexdigest() == reference["sha256"], "参考首帧文件哈希与状态一致")
            check(server._video_selection_reasons(selected, verify_base_hash=True) == [], "新选择的素材通过新鲜度检查")

            base_file.write_bytes(source_bytes + b"changed")
            stale_by_hash = server._video_selection_reasons(server._load_video_state(), verify_base_hash=True)
            check(any(reason["code"] == "BASE_CHANGED" for reason in stale_by_hash), "底图文件被修改后会检测为过期")
            base_file.write_bytes(source_bytes)

            product_holder["digest"] = "a-different-digest"
            stale_by_product = server._video_selection_reasons(server._load_video_state(), verify_base_hash=True)
            check(any(reason["code"] == "PRODUCT_CHANGED" for reason in stale_by_product), "产品信息变化后会检测为过期")

            try:
                server._start_video_generation("不应提交")
            except server.ApiError as error:
                check(error.code == "VIDEO_SELECTION_STALE", "过期素材不能提交视频任务")
            else:
                raise CheckFailure("过期素材仍然可以提交视频任务")

            product_holder["digest"] = hashlib.sha256(
                json.dumps(product, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            check(len(provider["submit_calls"]) == 0, "素材过期时没有调用视频供应商")

            try:
                server._save_video_prompt("   ")
            except server.ApiError as error:
                check(error.code == "INVALID_VIDEO_PROMPT" and error.status == 400, "空白视频提示词会被拒绝")
            else:
                raise CheckFailure("空白视频提示词没有被拒绝")

            user_prompt = "以参考图为首帧，镜头缓慢向前推进，保持青花纹样与杯身比例一致。"
            saved_prompt_state = server._save_video_prompt(user_prompt)
            check(
                saved_prompt_state["selection"]["prompt"] == user_prompt
                and saved_prompt_state["selection"]["prompt_source"] == "user",
                "允许保存用户修改的视频提示词",
            )

            first_state = server._start_video_generation(user_prompt)
            request_id = first_state["job"]["request_id"]
            check(first_state["job"]["status"] == "queued" and request_id == "video-test-request-0001", "提交后请求 ID 写入任务状态")
            check(first_state["output"] is None, "第一次任务前没有成品")
            check(pollers_started == [request_id], "提交成功后启动状态轮询")
            check(len(provider["submit_calls"]) == 1, "只调用了一次视频供应商提交")

            payload = provider["submit_calls"][0]["payload"]
            check(provider["submit_calls"][0]["api_key"] == "unit-test-key", "后端复用现有 API Key 提交任务")
            check(payload.get("model") == "MiniMaxAI/MiniMax-H3", "提交模型为 MiniMaxAI/MiniMax-H3")
            check(
                payload.get("duration") == 5
                and payload.get("resolution") == "480p"
                and payload.get("ratio") == "9:16",
                "提交参数为 5 秒 / 480p / 9:16",
            )
            check(payload.get("prompt") == user_prompt, "提交使用当前提示词")
            images = payload.get("images")
            check(
                isinstance(images, list)
                and len(images) == 1
                and images[0].get("role") == "first_frame",
                "提交首帧生视频 images 并指定 first_frame",
            )
            image_url = images[0].get("url", "")
            check(image_url.startswith("data:image/png;base64,"), "参考图片以内嵌 Base64 data URL 提交，供应商可读取")

            encoded_image = image_url.split(",", 1)[1]
            check(
                hashlib.sha256(base64.b64decode(encoded_image)).hexdigest() == reference["sha256"],
                "提交的 Base64 图片与 9:16 参考首帧一致",
            )
            check("unit-test-key" not in json.dumps(first_state, ensure_ascii=False), "任务状态不保存 API Key")

            try:
                server._start_video_generation(user_prompt)
            except server.ApiError as error:
                check(error.code == "VIDEO_JOB_ACTIVE", "生成过程中禁止重复提交")
            else:
                raise CheckFailure("生成过程中允许了重复提交")

            check(len(provider["submit_calls"]) == 1, "重复提交没有再次调用视频供应商")

            try:
                server._save_video_prompt("生成中修改")
            except server.ApiError as error:
                check(error.code == "VIDEO_JOB_ACTIVE", "生成过程中禁止修改提示词")
            else:
                raise CheckFailure("生成过程中允许修改提示词")

            try:
                server._select_video_source("youth")
            except server.ApiError as error:
                check(error.code == "VIDEO_JOB_ACTIVE", "生成过程中禁止更换视频素材")
            else:
                raise CheckFailure("生成过程中允许更换素材")

            provider["status_queue"] = [
                ("InQueue", {"status": "InQueue"}, {}),
                ("InProgress", {"status": "InProgress"}, {}),
            ]
            server._poll_video_job_once(request_id)
            queued_state = server._load_video_state()["job"]
            check(queued_state["status"] == "queued" and queued_state["provider_status"] == "InQueue", "轮询到 InQueue 显示排队中")
            server._poll_video_job_once(request_id)
            processing_state = server._load_video_state()["job"]
            check(processing_state["status"] == "processing" and processing_state["provider_status"] == "InProgress", "轮询到 InProgress 显示生成中")

            provider["status_queue"] = [
                (
                    "Succeed",
                    {
                        "status": "Succeed",
                        "results": {
                            "videos": [{"url": "https://example.invalid/generated-video.mp4"}],
                            "seed": 7,
                            "timings": {"inference": 1.25},
                        },
                    },
                    {},
                )
            ]
            server._poll_video_job_once(request_id)
            completed = server._load_video_state()
            check(completed["job"]["status"] == "succeeded", "轮询到 Succeed 写入生成成功")
            output = completed["output"]
            check(isinstance(output, dict), "生成成功后写入视频成品记录")
            output_path = ROOT / output["relative_path"]
            check(output_path.parent == output_dir, "视频成品保存到配置的 outputs/videos 目录")
            check(output_path.is_file() and output_path.read_bytes() == provider["video_bytes"], "视频成品自动下载并保存到磁盘")
            check(hashlib.sha256(provider["video_bytes"]).hexdigest() == output["sha256"], "保存记录包含视频哈希")
            check(output["request_id"] == request_id and output["media_type"] == "video/mp4", "成品记录保存 requestId 与媒体类型")
            check(provider["download_calls"] == ["https://example.invalid/generated-video.mp4"], "成功状态使用供应商返回的 URL 下载")
            check(
                completed["job"]["provider"]["seed"] == 7
                and completed["job"]["provider"]["timings"] == {"inference": 1.25},
                "任务记录保存供应商 seed 与耗时",
            )

            # 第二次任务失败时必须保留第一次成功的视频。
            provider["next_request_id"] = "video-test-request-0002"
            server._start_video_generation("第二次视频提示词")
            second_state = server._load_video_state()
            check(second_state["output"] == output, "新任务开始时保留旧成品")
            provider["status_queue"] = [
                ("Failed", {"status": "Failed", "reason": "模型拒绝生成"}, {}),
            ]
            server._poll_video_job_once("video-test-request-0002")
            failed_second = server._load_video_state()
            check(failed_second["job"]["status"] == "failed", "轮询到 Failed 写入生成失败")
            check(
                failed_second["job"]["error"]["code"] == "VIDEO_PROVIDER_FAILED"
                and "模型拒绝生成" in failed_second["job"]["error"]["message"],
                "失败原因写入任务错误",
            )
            check(failed_second["output"] == output, "任务失败后保留旧视频成品")

            # 提交接口失败时也写入失败状态，不用新错误覆盖旧成品。
            provider["next_request_id"] = "video-test-request-0003"
            provider["submit_error"] = server.ApiError(
                502,
                "SILICONFLOW_REQUEST_REJECTED",
                "测试：视频提交被拒绝",
                provider_status=400,
            )
            try:
                server._start_video_generation("第三次视频提示词")
            except server.ApiError as error:
                check(error.code == "SILICONFLOW_REQUEST_REJECTED", "提交失败保留供应商错误码")
            else:
                raise CheckFailure("模拟提交失败没有抛出错误")
            finally:
                provider["submit_error"] = None

            failed_submit = server._load_video_state()
            check(failed_submit["job"]["status"] == "failed" and failed_submit["job"]["request_id"] is None, "提交失败写入失败任务且没有伪造 requestId")
            check(failed_submit["output"] == output, "提交失败后保留旧视频成品")

            # 状态成功但下载失败时记录失败并保留旧成品。
            provider["next_request_id"] = "video-test-request-0004"
            server._start_video_generation("第四次视频提示词")
            provider["status_queue"] = [
                (
                    "Succeed",
                    {"status": "Succeed", "results": {"videos": [{"url": "https://example.invalid/video-4.mp4"}]}},
                    {},
                )
            ]
            provider["download_error"] = server.ApiError(502, "VIDEO_DOWNLOAD_FAILED", "测试：视频下载失败")
            try:
                server._poll_video_job_once("video-test-request-0004")
            finally:
                provider["download_error"] = None

            failed_download = server._load_video_state()
            check(failed_download["job"]["status"] == "failed", "视频下载失败会写入失败状态")
            check("视频下载失败" in failed_download["job"]["error"]["message"], "视频下载失败保留具体原因")
            check(failed_download["output"] == output, "下载失败后保留旧视频成品")

            # 用临时 HTTP 服务验证 API、参考图和带 Range 的播放/下载。
            server_thread = None
            httpd = None

            try:
                httpd = server.WorkbenchServer(
                    ("127.0.0.1", 0),
                    partial(server.WorkbenchRequestHandler, directory=str(ROOT)),
                )
                server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                server_thread.start()
                port = httpd.server_address[1]
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)

                status, raw, headers = read_response(connection, "GET", "/api/video")
                api_payload = json.loads(raw.decode("utf-8"))
                check(status == 200 and api_payload.get("ok") is True, "GET /api/video 返回完整视频状态")
                check(api_payload["generation"]["model"] == "MiniMaxAI/MiniMax-H3", "GET /api/video 返回生成配置")
                check("unit-test-key" not in raw.decode("utf-8", errors="replace"), "视频接口响应不包含 API Key")

                status, raw, headers = read_response(connection, "GET", reference["url"])
                check(status == 200 and raw == reference_path.read_bytes(), "参考首帧接口返回已适配的 9:16 首帧")
                check(headers["content_type"] == "image/png", "参考首帧 Content-Type 正确")

                video_url = output["url"]
                status, raw, headers = read_response(connection, "GET", video_url)
                check(status == 200 and raw == provider["video_bytes"], "视频文件接口返回已保存的真实下载文件")
                check(headers["accept_ranges"] == "bytes", "视频文件接口声明支持 Range")

                status, raw, headers = read_response(connection, "GET", video_url, {"Range": "bytes=0-3"})
                check(status == 206 and raw == provider["video_bytes"][:4], "Range bytes=0-3 返回 206 与正确字节")
                check(
                    headers["content_range"] == f"bytes 0-3/{len(provider['video_bytes'])}",
                    "Range 响应包含正确 Content-Range",
                )

                status, raw, headers = read_response(connection, "GET", video_url, {"Range": "bytes=4-"})
                check(status == 206 and raw == provider["video_bytes"][4:], "Range bytes=4- 返回剩余字节")

                status, raw, headers = read_response(connection, "GET", video_url, {"Range": "bytes=999999-"})
                check(status == 416 and headers["content_range"] == f"bytes */{len(provider['video_bytes'])}", "无效 Range 返回 416")

                status, raw, headers = read_response(connection, "HEAD", video_url)
                check(
                    status == 200 and raw == b"" and headers["content_length"] == str(len(provider["video_bytes"])),
                    "HEAD 视频文件返回长度且不发送正文",
                )

                status, raw, _headers = read_response(connection, "DELETE", "/api/video")
                reset_payload = json.loads(raw.decode("utf-8"))
                check(status == 200 and reset_payload["video"]["selection"]["style"] is None, "DELETE /api/video 可重置视频状态")
                check(not list(reference_dir.glob("*")), "重置视频状态会清理首帧参考图")
                check(output_path.is_file(), "重置视频状态不删除 outputs/videos 中的成品文件")
                status, raw, _headers = read_response(connection, "GET", video_url)
                check(status == 404, "重置后视频文件接口返回 404")
                status, _raw, _headers = read_response(connection, "GET", reference["url"])
                check(status == 404, "重置后参考首帧接口返回 404")
                connection.close()
            finally:
                if httpd is not None:
                    httpd.shutdown()
                    httpd.server_close()

                if server_thread is not None:
                    server_thread.join(timeout=5)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


class ProviderRecorder(BaseHTTPRequestHandler):
    calls: list[dict] = []

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        body = json.loads(raw.decode("utf-8"))
        type(self).calls.append(
            {
                "method": "POST",
                "path": self.path,
                "headers": {key.lower(): value for key, value in self.headers.items()},
                "body": body,
            }
        )

        if self.path.endswith("/submit"):
            payload = {"requestId": "mock-provider-request-id"}
        else:
            payload = {"status": "InProgress", "reason": ""}

        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("x-siliconcloud-trace-id", "mock-trace-id")
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format, *args):  # noqa: A002
        pass


def check_provider_http_contract(server) -> None:
    ProviderRecorder.calls = []
    mock_server = ThreadingHTTPServer(("127.0.0.1", 0), ProviderRecorder)
    thread = threading.Thread(target=mock_server.serve_forever, daemon=True)
    thread.start()
    port = mock_server.server_address[1]
    payload = {
        "model": "MiniMaxAI/MiniMax-H3",
        "prompt": "测试提交",
        "duration": 5,
        "resolution": "480p",
        "ratio": "9:16",
        "images": [{"url": "data:image/png;base64,AAAA", "role": "first_frame"}],
    }

    try:
        with ExitStack() as stack:
            stack.enter_context(
                mock.patch.dict(
                    os.environ,
                    {"NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"},
                    clear=False,
                )
            )
            stack.enter_context(
                mock.patch.object(server, "SILICONFLOW_VIDEO_SUBMIT_URL", f"http://127.0.0.1:{port}/video/submit")
            )
            stack.enter_context(
                mock.patch.object(server, "SILICONFLOW_VIDEO_STATUS_URL", f"http://127.0.0.1:{port}/video/status")
            )

            request_id, submit_data, submit_meta = server._call_siliconflow_video_submit("unit-test-key", payload)
            check(request_id == "mock-provider-request-id", "视频提交 HTTP 适配器读取 requestId")
            check(submit_meta["trace_id"] == "mock-trace-id", "视频提交 HTTP 适配器读取 trace 头")

            provider_status, status_data, _status_meta = server._call_siliconflow_video_status(
                "unit-test-key",
                request_id,
            )
            check(provider_status == "InProgress" and status_data["status"] == "InProgress", "视频状态 HTTP 适配器读取 status")

            check(len(ProviderRecorder.calls) == 2, "视频提交/状态各调用一次官方接口形状")
            submit_call, status_call = ProviderRecorder.calls
            check(submit_call["path"] == "/video/submit" and status_call["path"] == "/video/status", "视频接口路径正确")
            check(
                submit_call["headers"].get("authorization") == "Bearer unit-test-key"
                and status_call["headers"].get("authorization") == "Bearer unit-test-key",
                "视频接口使用 Bearer API Key 鉴权",
            )
            check(
                submit_call["headers"].get("content-type") == "application/json",
                "视频接口以 JSON 提交请求",
            )
            check(submit_call["body"] == payload, "视频提交请求体原样规范传输")
            check(status_call["body"] == {"requestId": request_id}, "视频状态请求包含 requestId")
    finally:
        mock_server.shutdown()
        mock_server.server_close()
        thread.join(timeout=5)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    server = load_module(ROOT / "server.py", "ai_creative_server_video_check")
    module = load_module(ROOT / "video_generation.py", "ai_creative_video_generation_check")
    product = sample_product()
    source_bytes = make_source_image()

    try:
        check_prompt_module(module, product)
        check_reference_module(module, source_bytes)
        check_direct_flow(server, module, source_bytes, product)
        check_provider_http_contract(server)
        print(f"\n全部通过：{CHECKS} 项。", flush=True)
        return 0
    except CheckFailure as error:
        print(f"\nFAIL  {error}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
