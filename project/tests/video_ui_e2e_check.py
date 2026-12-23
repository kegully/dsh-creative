#!/usr/bin/env python3
"""AI创意坊 v0.6 视频功能全栈界面检查（隔离 + 本地模拟供应商）。

本脚本用于补齐视频 UI 的联调覆盖：
  - 在临时 runtime 中复制当前产品资料、产品图片、三张海报状态与图片；
  - 启动一个独立的 WorkbenchServer（不占用真实 8000 资料）；
  - 通过浏览器点击“选作视频素材”和“生成宣传视频”；
  - 使用本地模拟供应商响应真实的视频提交/状态 HTTP 适配器；
  - 使用本地生成的合成测试视频（testsrc 测试图案）代替供应商成品；
  - 验证排队/生成/成功/失败状态、请求 ID、自动保存、播放器、下载处理和失败保留旧视频。

重要：本脚本**不访问真实 SiliconFlow**，不读取真实 `.env`，不写真实 `.runtime`
或真实 `outputs/videos`。测试视频是合成测试图案，不是产品宣传视频，也不是
MiniMax-H3 的真实返回结果。真实视频生成仍由用户在工作台点击按钮触发。

依赖：
  - Python 的 websockets、imageio-ffmpeg；
  - Microsoft Edge。

用法：
  python tests/video_ui_e2e_check.py
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from contextlib import ExitStack
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = ROOT / "tests"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import e2e_check as e2e  # noqa: E402

try:
    import imageio_ffmpeg
except ImportError:
    imageio_ffmpeg = None


class TestFailure(AssertionError):
    pass


CHECKS = 0


def require(condition: bool, label: str) -> None:
    global CHECKS
    CHECKS += 1

    if not condition:
        raise TestFailure(label)

    print(f"PASS  {label}", flush=True)


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def make_synthetic_video(path: Path) -> bytes:
    if imageio_ffmpeg is None:
        raise TestFailure("缺少 imageio-ffmpeg，无法生成合成测试视频；请先安装该测试依赖。")

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    path.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=360x640:rate=24",
            "-t",
            "2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )

    if result.returncode != 0 or not path.is_file() or path.stat().st_size == 0:
        raise TestFailure(f"无法生成合成测试视频：{result.stderr[-500:]}")

    raw = path.read_bytes()
    if len(raw) < 12 or raw[4:8] != b"ftyp":
        raise TestFailure("合成测试视频不是有效的 MP4。")

    return raw


class MockVideoProvider:
    """线程安全的本地视频供应商状态。"""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.submits: list[dict] = []
        self.status_requests: list[dict] = []
        self.requests: dict[str, dict] = {}
        self.fail_next = False
        self.counter = 0
        self.last_request_id: str | None = None

    def begin(self, body: dict, headers: dict[str, str]) -> str:
        with self.lock:
            mode = "failure" if self.fail_next else "success"
            self.fail_next = False
            self.counter += 1
            request_id = f"mock-video-ui-{self.counter:04d}"
            self.requests[request_id] = {
                "mode": mode,
                "started": time.monotonic(),
            }
            self.last_request_id = request_id
            self.submits.append(
                {
                    "requestId": request_id,
                    "body": body,
                    "headers": headers,
                }
            )
            return request_id

    def status_payload(self, request_id: object) -> dict | None:
        if not isinstance(request_id, str):
            return None

        with self.lock:
            record = self.requests.get(request_id)
            self.status_requests.append({"requestId": request_id})

        if record is None:
            return None

        elapsed = time.monotonic() - record["started"]

        if record["mode"] == "failure":
            if elapsed < 0.8:
                return {"status": "InProgress"}
            return {
                "status": "Failed",
                "reason": "模拟供应商失败：测试专用原因",
            }

        if elapsed < 2.0:
            return {"status": "InQueue"}
        if elapsed < 7.0:
            return {"status": "InProgress"}

        return {
            "status": "Succeed",
            "results": {
                "videos": [{"url": "https://mock.invalid/generated-video.mp4"}],
                "seed": 101,
                "timings": {"inference": 1.25},
            },
        }

    def arm_failure(self) -> None:
        with self.lock:
            self.fail_next = True


def make_provider_handler(provider: MockVideoProvider):
    class ProviderHandler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw_body = self.rfile.read(length) if length > 0 else b""

            try:
                body = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                body = {}

            if not isinstance(body, dict):
                body = {}

            headers = {key.lower(): value for key, value in self.headers.items()}

            if self.path.startswith("/video/submit"):
                request_id = provider.begin(body, headers)
                self._send_json(
                    {
                        "requestId": request_id,
                    },
                    {"x-siliconcloud-trace-id": "mock-video-ui-trace"},
                )
                return

            if self.path.startswith("/video/status"):
                payload = provider.status_payload(body.get("requestId"))
                if payload is None:
                    self._send_json(
                        {"error": {"message": "unknown mock requestId"}},
                        status=400,
                    )
                    return
                self._send_json(payload)
                return

            self._send_json({"error": {"message": "unknown mock endpoint"}}, status=404)

        def _send_json(self, payload: dict, headers: dict[str, str] | None = None, status: int = 200) -> None:
            encoded = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))

            for key, value in (headers or {}).items():
                self.send_header(key, value)

            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format, *args):  # noqa: A002
            pass

    return ProviderHandler


def rewrite_poster_paths(value, old_prefix: str, new_prefix: str):
    if isinstance(value, str):
        if value.startswith(old_prefix):
            return new_prefix + value[len(old_prefix):]
        return value

    if isinstance(value, dict):
        return {key: rewrite_poster_paths(item, old_prefix, new_prefix) for key, item in value.items()}

    if isinstance(value, list):
        return [rewrite_poster_paths(item, old_prefix, new_prefix) for item in value]

    return value


def seed_isolated_data(temp_dir: Path) -> None:
    runtime = ROOT / ".runtime"
    temp_rel = temp_dir.relative_to(ROOT).as_posix()
    old_prefix = ".runtime/posters/"
    new_prefix = f"{temp_rel}/posters/"

    for name in ("product-profile.json", "product-image.bin"):
        source = runtime / name
        if not source.is_file():
            raise TestFailure(f"真实工作台缺少 {name}，无法为隔离测试复制产品资料。")
        shutil.copy2(source, temp_dir / name)

    rate_file = runtime / "siliconflow-rate.json"
    if rate_file.is_file():
        shutil.copy2(rate_file, temp_dir / "siliconflow-rate.json")

    poster_source = runtime / "posters"
    if not poster_source.is_dir():
        raise TestFailure("真实工作台缺少 .runtime/posters，无法为隔离测试复制海报。")
    shutil.copytree(poster_source, temp_dir / "posters")

    poster_state_file = temp_dir / "posters" / "state.json"
    state = json.loads(poster_state_file.read_text(encoding="utf-8"))
    state = rewrite_poster_paths(state, old_prefix, new_prefix)
    poster_state_file.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    (temp_dir / "video" / "references").mkdir(parents=True, exist_ok=True)
    (temp_dir / "outputs" / "videos").mkdir(parents=True, exist_ok=True)


def production_snapshot() -> dict:
    runtime = ROOT / ".runtime"
    files = [
        runtime / "product-profile.json",
        runtime / "product-image.bin",
        runtime / "posters" / "state.json",
        runtime / "video" / "state.json",
    ]

    for style_key in ("guofeng", "youth", "minimal"):
        files.append(runtime / "posters" / f"{style_key}-base.png")
        files.append(runtime / "posters" / f"{style_key}-poster.png")

    hashes = {
        path.relative_to(ROOT).as_posix(): sha256_file(path)
        for path in files
        if path.is_file()
    }
    outputs = ROOT / "outputs" / "videos"
    output_files = sorted(path.name for path in outputs.iterdir()) if outputs.is_dir() else []
    return {"hashes": hashes, "outputFiles": output_files}


def api_json(base_url: str, path: str) -> dict:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(
        base_url + path.lstrip("/"),
        headers={"Accept": "application/json"},
    )

    with opener.open(request, timeout=10) as response:
        raw = response.read()

    return json.loads(raw.decode("utf-8"))


def launch_edge(profile_dir: Path):
    edge = e2e.find_edge(None)
    if not edge:
        raise TestFailure("找不到 Microsoft Edge，无法运行视频界面联调。")

    port = e2e.free_port()
    profile_dir.mkdir(parents=True, exist_ok=True)
    process = subprocess.Popen(
        [
            edge,
            "--headless=new",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-gpu",
            "--hide-scrollbars",
            "--remote-allow-origins=*",
            "--window-size=1440,1000",
            "--force-device-scale-factor=1",
            "--autoplay-policy=no-user-gesture-required",
            "--disable-features=msEdgeFirstRunExperience",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    version = e2e.wait_for_debug_port(port, process)
    return process, port, version


UI_SNAPSHOT_JS = r"""
(() => {
  const $ = (id) => document.getElementById(id);
  const video = $('resultVideo');
  const reference = $('videoReferenceImage');
  return {
    status: $('videoStatus')?.textContent.trim() || '',
    badge: $('videoActionBadge')?.textContent.trim() || '',
    sourceSummary: $('videoSourceSummary')?.textContent.trim() || '',
    promptMeta: $('videoPromptMeta')?.textContent.trim() || '',
    selectedStyle: document.querySelector('.poster-card.is-video-source')?.dataset.posterStyle || '',
    sourceButtons: [...document.querySelectorAll('[data-video-source]')].map((button) => ({
      style: button.dataset.videoSource || '',
      disabled: Boolean(button.disabled),
      selected: button.classList.contains('is-selected'),
      label: button.textContent.trim(),
    })),
    topBusy: Boolean($('videoActionButton')?.classList.contains('is-busy')),
    topDisabled: Boolean($('videoActionButton')?.disabled),
    generateDisabled: Boolean($('videoGenerateButton')?.disabled),
    generateText: $('videoGenerateButtonText')?.textContent.trim() || '',
    promptDisabled: Boolean($('videoPrompt')?.disabled),
    downloadDisabled: Boolean($('videoDownload')?.disabled),
    referenceHidden: Boolean(reference?.hidden),
    referenceLoaded: Boolean(reference?.complete && reference?.naturalWidth === 720),
    playerHidden: Boolean(video?.hidden),
    playerSrc: video?.getAttribute('src') || '',
    playerReadyState: Number(video?.readyState || 0),
    playerWidth: Number(video?.videoWidth || 0),
    playerHeight: Number(video?.videoHeight || 0),
    placeholderHidden: Boolean($('videoPlaceholder')?.hidden),
    loadingHidden: Boolean($('videoLoading')?.hidden),
    notice: {
      hidden: Boolean($('videoNotice')?.hidden),
      title: $('videoNoticeTitle')?.textContent.trim() || '',
      text: $('videoNoticeText')?.textContent.trim() || '',
    },
    issues: window.__testIssues || [],
  };
})()
"""


def ui_snapshot(client) -> dict:
    return client.evaluate(UI_SNAPSHOT_JS)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    if imageio_ffmpeg is None:
        print("缺少 imageio-ffmpeg。请先安装：python -m pip install imageio-ffmpeg", file=sys.stderr)
        return 2

    provider_state = MockVideoProvider()
    temp_dir = ROOT / ".runtime" / f"video-ui-check-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    temp_dir.mkdir(parents=True, exist_ok=False)
    production_before = production_snapshot()
    server = load_module(ROOT / "server.py", "ai_creative_server_video_ui_check")
    provider_httpd = None
    provider_thread = None
    test_httpd = None
    test_thread = None
    edge_process = None
    edge_port = None
    edge_version = None
    target = None
    client = None
    evidence = None
    failure_snapshot = None

    try:
        mock_video_bytes = make_synthetic_video(temp_dir / "mock-testsrc.mp4")
        mock_video_sha = sha256_bytes(mock_video_bytes)

        seed_isolated_data(temp_dir)

        provider_httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_provider_handler(provider_state))
        provider_thread = threading.Thread(target=provider_httpd.serve_forever, daemon=True)
        provider_thread.start()
        provider_base = f"http://127.0.0.1:{provider_httpd.server_address[1]}"

        with ExitStack() as stack:
            stack.enter_context(
                mock.patch.dict(
                    os.environ,
                    {"NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"},
                    clear=False,
                )
            )
            for name, value in (
                ("RUNTIME_DIR", temp_dir),
                ("PRODUCT_PROFILE_FILE", temp_dir / "product-profile.json"),
                ("PRODUCT_IMAGE_FILE", temp_dir / "product-image.bin"),
                ("POSTER_STATE_DIR", temp_dir / "posters"),
                ("POSTER_STATE_FILE", temp_dir / "posters" / "state.json"),
                ("VIDEO_STATE_DIR", temp_dir / "video"),
                ("VIDEO_STATE_FILE", temp_dir / "video" / "state.json"),
                ("VIDEO_REFERENCE_DIR", temp_dir / "video" / "references"),
                ("OUTPUT_VIDEO_DIR", temp_dir / "outputs" / "videos"),
                ("SILICONFLOW_RATE_FILE", temp_dir / "siliconflow-rate.json"),
                ("SILICONFLOW_VIDEO_SUBMIT_URL", provider_base + "/video/submit"),
                ("SILICONFLOW_VIDEO_STATUS_URL", provider_base + "/video/status"),
                ("SILICONFLOW_VIDEO_POLL_INTERVAL_SECONDS", 0.4),
            ):
                stack.enter_context(mock.patch.object(server, name, value))

            stack.enter_context(mock.patch.object(server, "_siliconflow_api_key", lambda: "unit-test-key"))
            stack.enter_context(mock.patch.object(server, "VIDEO_POLLERS", {}))
            stack.enter_context(
                mock.patch.object(server, "_bridge_discovery_path", lambda: temp_dir / "dsh-bridge.json")
            )
            downloaded_urls: list[str] = []

            def fake_download(url: str):
                if not isinstance(url, str) or not url.startswith("https://"):
                    raise server.ApiError(502, "VIDEO_DOWNLOAD_FAILED", "测试用下载地址无效。")
                downloaded_urls.append(url)
                return mock_video_bytes, "video/mp4", "video/mp4"

            stack.enter_context(mock.patch.object(server, "_download_generated_video", fake_download))
            stack.enter_context(
                mock.patch.object(
                    server,
                    "WorkbenchRequestHandler",
                    type(
                        "QuietWorkbenchRequestHandler",
                        (server.WorkbenchRequestHandler,),
                        {"log_message": lambda self, format, *args: None},
                    ),
                )
            )

            with server.VIDEO_STATE_LOCK:
                server._write_video_state_unlocked(server._empty_video_state())

            test_httpd = server.WorkbenchServer(
                ("127.0.0.1", 0),
                partial(server.WorkbenchRequestHandler, directory=str(ROOT)),
            )
            test_thread = threading.Thread(target=test_httpd.serve_forever, daemon=True)
            test_thread.start()
            test_base = f"http://127.0.0.1:{test_httpd.server_address[1]}/"

            def cleanup_ui_resources() -> None:
                nonlocal client, target, edge_process, test_httpd, test_thread

                if client is not None:
                    try:
                        client.close()
                    except Exception:  # noqa: BLE001
                        pass
                    client = None

                if target is not None and edge_port is not None:
                    e2e.close_target(edge_port, target.get("id", ""))
                    target = None

                if edge_process is not None:
                    edge_process.terminate()
                    try:
                        edge_process.wait(timeout=5)
                    except Exception:  # noqa: BLE001
                        edge_process.kill()
                    edge_process = None

                if test_httpd is not None:
                    try:
                        test_httpd.shutdown()
                        test_httpd.server_close()
                    except Exception:  # noqa: BLE001
                        pass
                    test_httpd = None

                if test_thread is not None:
                    test_thread.join(timeout=5)
                    test_thread = None

            # 在任何异常退出补丁栈前，先关闭浏览器与隔离服务，避免请求落到真实路径。
            stack.callback(cleanup_ui_resources)

            edge_process, edge_port, edge_version = launch_edge(temp_dir / "edge-profile")
            target = e2e.create_target(edge_port, "about:blank")
            client = e2e.CdpClient(target["webSocketDebuggerUrl"])
            client.call("Network.enable")
            client.call("Network.setCacheDisabled", {"cacheDisabled": True})
            client.call("Page.enable")
            client.call("Runtime.enable")
            client.call("DOM.enable")
            client.call("Log.enable")
            client.call("Page.addScriptToEvaluateOnNewDocument", {"source": e2e.INIT_SCRIPT})
            e2e.set_viewport(client, 1440, 1000)
            client.call("Page.navigate", {"url": test_base + "?videoUI=" + str(int(time.time()))})
            e2e.wait_for_document_ready(client)
            e2e.wait_until(
                client,
                "document.readyState === 'complete'"
                " && document.getElementById('videoStatus')?.textContent.trim() === '待选素材'"
                " && document.getElementById('videoSourceSummary')?.textContent.trim() === '尚未选择素材'"
                " && !document.querySelector('[data-video-source=\"guofeng\"]')?.disabled"
                " && document.getElementById('videoPlaceholder')?.hidden === false",
                "隔离工作台视频页面初始化",
                timeout=25.0,
            )

            initial = ui_snapshot(client)
            require(initial["status"] == "待选素材", "初始视频状态为待选素材")
            require(initial["selectedStyle"] == "", "初始没有选中的视频素材")
            require(
                len(initial["sourceButtons"]) == 3
                and all(not button["disabled"] and not button["selected"] for button in initial["sourceButtons"]),
                "三张海报的选作视频素材按钮均可用",
            )
            require(initial["generateDisabled"] and initial["topDisabled"], "未选素材时生成按钮禁用")
            require(initial["downloadDisabled"], "初始下载按钮禁用")
            require(initial["playerHidden"] and initial["playerSrc"] == "", "初始没有视频源")
            require(initial["placeholderHidden"] is False, "初始显示视频占位")
            require(not initial["issues"], "初始页面没有脚本、资源或 CSP 错误")

            e2e.click(client, '[data-video-source="guofeng"]')
            e2e.wait_until(
                client,
                "document.querySelector('.poster-card.is-video-source')?.dataset.posterStyle === 'guofeng'"
                " && document.getElementById('videoReferenceImage')?.complete"
                " && (document.getElementById('videoReferenceImage')?.naturalWidth || 0) === 720"
                " && document.getElementById('videoGenerateButton')?.disabled === false"
                " && (document.getElementById('videoPrompt')?.value || '').length > 0",
                "选择国风典雅视频素材",
                timeout=20.0,
            )
            e2e.dismiss_toast_if_visible(client)
            selected = ui_snapshot(client)
            selected_api = api_json(test_base, "api/video")
            selected_video = selected_api["video"]
            selected_selection = selected_video["selection"]
            require(selected_selection["style"] == "guofeng", "通过界面选择了国风典雅素材")
            require(selected_selection["reference_image"]["width"] == 720, "界面生成的参考首帧宽度为 720")
            require(selected_selection["reference_image"]["height"] == 1280, "界面生成的参考首帧高度为 1280")
            require(selected["referenceLoaded"], "视频面板加载 720×1280 首帧参考图")
            require(selected["generateDisabled"] is False, "选材后生成按钮启用")
            require(selected["generateText"] == "生成宣传视频", "选材后按钮文案为生成宣传视频")
            require(selected["downloadDisabled"], "尚未生成视频时下载仍禁用")
            require(selected["playerHidden"] and selected["playerSrc"] == "", "选材后仍没有伪造视频源")
            require(selected["promptMeta"] == "自动生成，可修改", "页面对自动提示词给出可编辑说明")
            require(not selected["issues"], "选材过程没有页面错误")

            e2e.click(client, "#videoGenerateButton")

            statuses_seen: list[str] = []
            active_states: list[dict] = []
            success_snapshot = None
            last_snapshot = None
            deadline = time.monotonic() + 35.0

            while time.monotonic() < deadline:
                last_snapshot = ui_snapshot(client)
                status = last_snapshot["status"]

                if status and status not in statuses_seen:
                    statuses_seen.append(status)

                if status in {"提交中…", "排队中", "生成中"}:
                    active_states.append(last_snapshot)

                if (
                    status == "生成成功"
                    and not last_snapshot["playerHidden"]
                    and last_snapshot["playerReadyState"] >= 1
                    and last_snapshot["playerWidth"] > 0
                ):
                    success_snapshot = last_snapshot
                    break

                if status == "生成失败":
                    failure_snapshot = last_snapshot
                    raise TestFailure(
                        "真实生成测试流程意外失败："
                        + json.dumps(last_snapshot["notice"], ensure_ascii=False)
                    )

                time.sleep(0.15)

            if success_snapshot is None:
                raise TestFailure(
                    "等待视频生成成功超时；最后状态："
                    + json.dumps(last_snapshot, ensure_ascii=False)
                )

            require("排队中" in statuses_seen, "界面观察到排队中状态")
            require("生成中" in statuses_seen, "界面观察到生成中状态")
            require("生成成功" in statuses_seen, "界面观察到生成成功状态")
            require(bool(active_states), "界面捕获到活动任务状态")
            require(
                any(
                    state["generateDisabled"]
                    and state["topDisabled"]
                    and state["promptDisabled"]
                    and all(button["disabled"] for button in state["sourceButtons"])
                    for state in active_states
                ),
                "生成过程中界面锁定生成、提示词和素材切换",
            )
            require(success_snapshot["status"] == "生成成功", "视频状态显示生成成功")
            require(success_snapshot["badge"] == "已生成", "顶部视频徽标显示已生成")
            require(success_snapshot["generateText"] == "重新生成视频", "成功后按钮文案变为重新生成视频")
            require(success_snapshot["downloadDisabled"] is False, "成功后下载按钮启用")
            require(success_snapshot["notice"]["title"] == "视频生成成功", "成功后显示生成成功提示")
            require(success_snapshot["notice"]["hidden"] is False, "成功提示可见")
            require(success_snapshot["referenceHidden"], "生成视频后首帧参考图隐藏")
            require(success_snapshot["placeholderHidden"], "生成视频后占位隐藏")

            completed_video = api_json(test_base, "api/video")["video"]
            completed_job = completed_video["job"]
            completed_output = completed_video["output"]
            request_id = completed_job["request_id"]
            require(completed_job["status"] == "succeeded", "后端任务状态为 succeeded")
            require(completed_job["provider_status"] == "Succeed", "后端供应商状态为 Succeed")
            require(request_id == provider_state.last_request_id, "界面生成的 requestId 与本地模拟供应商一致")
            require(completed_output is not None, "成功后写入视频成品记录")
            require(completed_output["request_id"] == request_id, "成品记录保存 requestId")
            require(completed_output["media_type"] == "video/mp4", "成品媒体类型为 video/mp4")
            require(
                success_snapshot["playerSrc"] == completed_output["url"],
                "播放器 src 指向本地保存的视频文件接口",
            )
            success_output_path = ROOT / completed_output["relative_path"].replace("\\", "/")
            require(success_output_path.is_file(), "成品已自动写入隔离 outputs/videos 目录")
            require(
                sha256_file(success_output_path) == mock_video_sha,
                "保存的视频字节与本地合成测试视频一致",
            )
            require(downloaded_urls == ["https://mock.invalid/generated-video.mp4"], "轮询成功后立即下载供应商 URL")
            require(
                provider_state.submits
                and provider_state.submits[-1]["headers"].get("authorization") == "Bearer unit-test-key"
                and provider_state.submits[-1]["headers"].get("content-type") == "application/json",
                "视频提交经过真实 HTTP 适配器并使用 Bearer JSON 请求",
            )
            payload = provider_state.submits[-1]["body"]
            require(
                payload.get("model") == "MiniMaxAI/MiniMax-H3"
                and payload.get("duration") == 5
                and payload.get("resolution") == "480p"
                and payload.get("ratio") == "9:16",
                "界面点击提交的请求体使用 MiniMax-H3 / 5 秒 / 480p / 9:16",
            )
            require(
                isinstance(payload.get("images"), list)
                and payload["images"][0].get("role") == "first_frame",
                "界面点击提交的请求体首帧角色为 first_frame",
            )
            image_url = payload["images"][0].get("url", "")
            require(
                image_url.startswith("data:image/png;base64,")
                and sha256_bytes(base64.b64decode(image_url.split(",", 1)[1])) == selected_selection["reference_image"]["sha256"],
                "界面提交的 Base64 首帧与所选参考首帧一致",
            )
            require(
                any(
                    state["status"] in {"排队中", "生成中"}
                    and request_id in state["notice"]["text"]
                    for state in active_states
                ),
                "活动任务提示包含 requestId",
            )
            require(completed_job["provider"]["seed"] == 101, "任务记录保存供应商 seed")
            require(not success_snapshot["issues"], "视频生成成功过程没有页面错误")

            video_play = client.evaluate(
                r"""
                (async () => {
                  const video = document.getElementById('resultVideo');
                  const before = {
                    controls: Boolean(video.controls),
                    playsInline: Boolean(video.playsInline),
                    duration: Number(video.duration || 0),
                    videoWidth: Number(video.videoWidth || 0),
                    videoHeight: Number(video.videoHeight || 0),
                    readyState: Number(video.readyState || 0),
                  };
                  video.muted = true;
                  try {
                    await video.play();
                    await new Promise((resolve) => setTimeout(resolve, 800));
                    const played = video.currentTime > 0;
                    const currentTime = video.currentTime;
                    video.pause();
                    return { ...before, played, currentTime, pausedAfterPause: video.paused };
                  } catch (error) {
                    return { ...before, played: false, error: String(error) };
                  }
                })()
                """
            )
            require(video_play["controls"] and video_play["playsInline"], "播放器启用原生控件并内联播放")
            require(video_play["duration"] > 0, "浏览器读取到合成测试视频时长")
            require(video_play["videoWidth"] > 0 and video_play["videoHeight"] > 0, "浏览器解码到测试视频尺寸")
            require(video_play["played"], "播放器可以播放视频")
            require(video_play["pausedAfterPause"], "播放后可以暂停视频")

            prepare_download_capture = client.evaluate(
                r"""
                (() => {
                  if (window.__origAnchorClick) return true;
                  window.__downloadCapture = { ready: false };
                  window.__origCreateObjectURL = URL.createObjectURL.bind(URL);
                  window.__origAnchorClick = HTMLAnchorElement.prototype.click;
                  URL.createObjectURL = function (object) {
                    if (object instanceof Blob && String(object.type || '').startsWith('video/')) {
                      const capture = window.__downloadCapture || (window.__downloadCapture = { ready: false });
                      window.__downloadBlob = object;
                      object.arrayBuffer()
                        .then((buffer) => {
                          capture.bytes = Array.from(new Uint8Array(buffer));
                          capture.size = buffer.byteLength;
                          capture.type = object.type;
                          capture.ready = true;
                        })
                        .catch((error) => {
                          capture.error = String(error);
                        });
                    }
                    return window.__origCreateObjectURL(object);
                  };
                  HTMLAnchorElement.prototype.click = function () {
                    if (this.download && this.href && this.href.startsWith('blob:')) {
                      const capture = window.__downloadCapture || (window.__downloadCapture = { ready: false });
                      capture.filename = this.download;
                      capture.href = this.href;
                      return;
                    }
                    return window.__origAnchorClick.call(this);
                  };
                  return true;
                })()
                """
            )
            require(prepare_download_capture is True, "界面下载处理器测试准备完成")
            e2e.click(client, "#videoDownload")
            download_capture = None
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                download_capture = client.evaluate(
                    "window.__downloadCapture && (window.__downloadCapture.ready || window.__downloadCapture.error) ? window.__downloadCapture : null"
                )
                if download_capture is not None:
                    break
                time.sleep(0.15)

            if download_capture is None:
                raise TestFailure("界面下载处理器未返回 Blob 内容。")

            require(not download_capture.get("error"), "界面下载处理器没有报错")
            require(
                download_capture.get("filename") == completed_output["file"],
                "界面下载处理器使用视频成品文件名作为下载名",
            )
            download_bytes = bytes(download_capture.get("bytes") or [])
            require(download_capture.get("type") == "video/mp4", "界面下载处理器获得 video/mp4 Blob")
            require(download_capture.get("size") == len(mock_video_bytes), "界面下载处理器获得完整视频字节数")
            require(sha256_bytes(download_bytes) == mock_video_sha, "界面下载处理器获取到完整测试视频")
            require(
                client.evaluate(
                    "(() => { if (window.__origAnchorClick) { HTMLAnchorElement.prototype.click = window.__origAnchorClick; URL.createObjectURL = window.__origCreateObjectURL; window.__origAnchorClick = null; return true; } return false; })()"
                ),
                "界面下载处理器测试后恢复浏览器原型",
            )

            e2e.dismiss_toast_if_visible(client)
            e2e.scroll_to_selector(client, "#results")
            e2e.capture_screenshot(
                client,
                TESTS_DIR / "artifacts" / "v06-video-mock-e2e-success-1440.png",
            )

            # 第二次生成：模拟供应商失败，界面必须保留旧视频并显示具体原因。
            provider_state.arm_failure()
            e2e.click(client, "#videoActionButton")
            failure_snapshot = None
            failure_statuses: list[str] = []
            deadline = time.monotonic() + 20.0

            while time.monotonic() < deadline:
                state_now = ui_snapshot(client)
                if state_now["status"] and state_now["status"] not in failure_statuses:
                    failure_statuses.append(state_now["status"])

                if state_now["status"] == "生成失败":
                    failure_snapshot = state_now
                    break

                time.sleep(0.15)

            if failure_snapshot is None:
                raise TestFailure("等待模拟视频失败状态超时。")

            failed_video = api_json(test_base, "api/video")["video"]
            failed_job = failed_video["job"]
            require(failed_job["status"] == "failed", "模拟失败后后端任务状态为 failed")
            require(
                failed_job["request_id"] != request_id,
                "重新生成使用新的 requestId",
            )
            require(
                failed_job["error"] is not None
                and "模拟供应商失败：测试专用原因" in failed_job["error"]["message"],
                "失败原因记录在任务错误中",
            )
            require(
                failed_job["provider_status"] == "Failed",
                "后端记录供应商 Failed 状态",
            )
            require(failed_video["output"] == completed_output, "新任务失败后旧视频成品保持不变")
            require(
                failure_snapshot["status"] == "生成失败"
                and failure_snapshot["badge"] == "生成失败",
                "界面显示生成失败",
            )
            require(
                failure_snapshot["notice"]["title"] == "视频生成失败"
                and "模拟供应商失败：测试专用原因" in failure_snapshot["notice"]["text"],
                "界面显示具体失败原因",
            )
            require(
                failure_snapshot["playerHidden"] is False
                and failure_snapshot["playerSrc"] == completed_output["url"],
                "失败后旧视频仍保留在播放器中",
            )
            require(
                failure_snapshot["generateDisabled"] is False,
                "失败后允许再次点击重新生成",
            )
            require(
                failure_snapshot["downloadDisabled"] is False,
                "失败后仍可下载旧视频",
            )
            require(not failure_snapshot["issues"], "模拟失败过程没有页面错误")

            e2e.dismiss_toast_if_visible(client)
            e2e.scroll_to_selector(client, "#results")
            e2e.capture_screenshot(
                client,
                TESTS_DIR / "artifacts" / "v06-video-mock-e2e-failure-1440.png",
            )

            issues = client.evaluate("window.__testIssues || []")
            require(not issues, "全流程没有页面脚本、资源或 CSP 错误")

            evidence = {
                "checkedAt": time.strftime("%Y-%m-%d %H:%M:%S%z"),
                "test": "isolated full-stack video UI test with mock provider",
                "mockProvider": True,
                "realProviderCallsMade": 0,
                "syntheticTestVideo": {
                    "note": "testsrc 合成测试图案，不是产品视频，也不是 MiniMax-H3 真实结果",
                    "bytes": len(mock_video_bytes),
                    "sha256": mock_video_sha,
                },
                "browser": edge_version,
                "testServer": test_base,
                "isolatedRuntime": str(temp_dir.relative_to(ROOT)),
                "productionDataUntouched": None,
                "productionDataBefore": production_before,
                "statusesSeen": statuses_seen,
                "failureStatusesSeen": failure_statuses,
                "success": {
                    "requestId": request_id,
                    "providerRequestId": provider_state.last_request_id,
                    "output": {
                        "file": completed_output["file"],
                        "relativePath": completed_output["relative_path"],
                        "url": completed_output["url"],
                        "sha256": completed_output["sha256"],
                        "bytes": completed_output["bytes"],
                    },
                    "videoElement": video_play,
                    "downloadHandler": {
                        "filename": download_capture.get("filename"),
                        "blobBytes": download_capture.get("size"),
                        "blobType": download_capture.get("type"),
                        "sha256": sha256_bytes(download_bytes),
                    },
                    "notice": success_snapshot["notice"],
                },
                "failure": {
                    "requestId": failed_job["request_id"],
                    "status": failed_job["status"],
                    "error": failed_job["error"],
                    "providerStatus": failed_job["provider_status"],
                    "oldOutputPreserved": failed_video["output"] == completed_output,
                    "ui": failure_snapshot,
                },
                "screenshots": [
                    "tests/artifacts/v06-video-mock-e2e-success-1440.png",
                    "tests/artifacts/v06-video-mock-e2e-failure-1440.png",
                ],
                "issueCount": len(issues),
            }
            print("EVIDENCE_READY", flush=True)
            print(json.dumps(
                {
                    "statusesSeen": statuses_seen,
                    "failureStatusesSeen": failure_statuses,
                    "requestId": request_id,
                    "failedRequestId": failed_job["request_id"],
                    "output": completed_output["relative_path"],
                    "downloadedUrl": downloaded_urls[0],
                    "videoElement": video_play,
                    "downloadFilename": download_capture.get("filename"),
                    "downloadBytes": download_capture.get("size"),
                    "browserIssues": issues,
                },
                ensure_ascii=False,
                indent=2,
            ), flush=True)

        # 离开补丁后，验证真实数据没有变化。
        production_after = production_snapshot()
        require(production_after == production_before, "隔离测试没有改动真实产品、海报、视频状态或 outputs/videos")

        if evidence is not None:
            evidence["productionDataUntouched"] = production_after == production_before
            evidence["productionDataAfter"] = production_after
            artifact_path = TESTS_DIR / "artifacts" / "v06-video-mock-e2e-check.json"
            artifact_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"证据：{artifact_path}", flush=True)

        print(f"\n全部通过：{CHECKS} 项（本地模拟供应商，不是真实 MiniMax-H3 生成）。", flush=True)
        return 0
    except (TestFailure, e2e.CheckFailure) as error:
        print(f"\nFAIL  {error}", flush=True)
        return 1
    finally:
        if client is not None:
            client.close()

        if target is not None and edge_port is not None:
            e2e.close_target(edge_port, target.get("id", ""))

        if edge_process is not None:
            edge_process.terminate()
            try:
                edge_process.wait(timeout=5)
            except Exception:  # noqa: BLE001
                edge_process.kill()

        if test_httpd is not None:
            test_httpd.shutdown()
            test_httpd.server_close()

        if test_thread is not None:
            test_thread.join(timeout=5)

        if provider_httpd is not None:
            provider_httpd.shutdown()
            provider_httpd.server_close()

        if provider_thread is not None:
            provider_thread.join(timeout=5)

        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
