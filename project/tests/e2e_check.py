#!/usr/bin/env python3
"""AI创意坊 v0.6——浏览器端验收脚本（含真实图片识别、宣传初稿、数据持久化、海报与视频入口检查）。

默认连接到 http://127.0.0.1:8000/，并通过 Chrome DevTools Protocol 驱动无头 Edge
完成以下检查：
  0. 服务预检：DSH 桥接、模型状态、SiliconFlow 海报配置摘要、静态资源保护与接口参数校验；
  1. 页面、字段与按钮初始状态；
  2. 真实产品图片上传、预览与本机图片持久化；
  3. 真实模型识别产品信息并自动生成四字段宣传初稿；
  4. 可操作的“需确认”字段标记、确认按钮与确认前校验；
  5. 原始识别结果、当前产品资料、已确认产品信息、统一产品数据分别保存；
  6. 产品修改使确认失效、重新确认、宣传修改更新统一数据；
  7. 页面刷新后从本机恢复全部数据与图片预览；
  8. 手动重新生成宣传初稿、更换/移除图片后的状态重置；
  9. 缺少确认产品或图片时点击海报入口会被阻止并说明原因；视频入口因未选素材而禁用并保持空播放位；
  10. 多视口布局、页面脚本错误与资源加载检查。

依赖：
   - 已启动 AI创意坊：python server.py
   - 已启动 DSH，并已安装启用工作区的 dsh-bridge 识别桥接插件；
   - pip install websockets；
   - Microsoft Edge。

注意：脚本开始时会调用 DELETE /api/product-profile、DELETE /api/posters 与 DELETE /api/video
清空本机产品资料、海报记录与视频素材/任务记录，结束后也会再次清空，以便进行可重复验收。
请勿对含有手工数据、已生成海报或视频成品的本机工作台直接运行（删除视频记录不会删除
outputs/videos 中已下载的成品文件）。

用法：
  python tests/e2e_check.py
  python tests/e2e_check.py --url http://127.0.0.1:8000/ --debug-port 9333

不传 --debug-port 时，脚本会尝试自行启动一个临时的无头 Edge 并在结束后关闭。
"""

from __future__ import annotations

import argparse
import base64
import copy
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:
    from websockets.sync.client import connect
except ImportError as error:  # pragma: no cover - 给人看的提示
    print("缺少 websockets，请先执行：pip install websockets", file=sys.stderr)
    raise SystemExit(2) from error

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS_DIR = ROOT / "tests" / "artifacts"
FIXTURE_IMAGE = ROOT / "tests" / "fixtures" / "reupload-product.png"
ORIGINAL_IMAGE = ROOT / "4.1产品图片.jpg"

APP_TITLE = "AI创意坊——多模态内容生成工作台"
FIELD_LABELS = [
    "产品名称",
    "产品类别",
    "外观特征",
    "主要颜色",
    "文化元素",
    "产品卖点",
    "宣传标题",
    "宣传语",
    "目标受众",
    "其他宣传补充信息",
]
FIELD_CASES = [
    ("product-name", "产品名称", "青花缠枝莲纹品茗杯"),
    ("product-category", "产品类别", "陶瓷茶具"),
    ("product-appearance", "外观特征", "白瓷胎体，敞口深腹，圈足，外壁绘青花缠枝莲纹"),
    ("product-colors", "主要颜色", "青花蓝、釉白"),
    ("product-culture", "文化元素", "青花瓷烧制技艺、缠枝莲纹"),
    ("product-selling-points", "产品卖点", "釉面温润，纹饰细腻，适合日常品茗与礼赠"),
    ("promo-title", "宣传标题", "一盏青花，慢品东方"),
    ("promo-slogan", "宣传语", "把千年的蓝，留在掌心"),
    ("promo-audience", "目标受众", "喜爱东方美学与茶文化的中青年消费者"),
    ("promo-extra", "其他宣传补充信息", "适合茶席、礼赠等场景传播；语气清雅克制。"),
]
PRODUCT_FIELD_META = {
    "name": ("product-name", "产品名称"),
    "category": ("product-category", "产品类别"),
    "appearance": ("product-appearance", "外观特征"),
    "colors": ("product-colors", "主要颜色"),
    "culture": ("product-culture", "文化元素"),
    "sellingPoints": ("product-selling-points", "产品卖点"),
}
PROMO_FIELDS = {
    "promo-title": "一盏青花，慢品东方",
    "promo-slogan": "把千年的蓝，留在掌心",
    "promo-audience": "喜爱东方美学与茶文化的中青年消费者",
    "promo-extra": "适合茶席、礼赠等场景传播；语气清雅克制。",
}
ACTION_LABELS = {
    "recognition": "识别产品信息",
    "poster": "生成海报底图",
    "video": "生成宣传视频",
}
DESKTOP_VIEWPORTS = [
    (1920, 1080),
    (1440, 1000),
    (1366, 768),
    (1280, 800),
    (1024, 768),
]
EXTRA_VIEWPORTS = [
    (768, 1024),
    (390, 844),
]

INIT_SCRIPT = """
window.__testIssues = [];
window.__testFetchLog = [];
window.addEventListener('error', function (event) {
  if (event.target && event.target !== window) {
    window.__testIssues.push('资源加载失败: ' + (event.target.tagName || '') + ' ' + (event.target.src || event.target.href || ''));
  } else {
    window.__testIssues.push('脚本错误: ' + (event.message || 'unknown'));
  }
}, true);
window.addEventListener('unhandledrejection', function (event) {
  var reason = event.reason;
  window.__testIssues.push('未处理的 Promise 拒绝: ' + (reason && reason.message ? reason.message : String(reason)));
});
document.addEventListener('securitypolicyviolation', function (event) {
  window.__testIssues.push('CSP 拦截: ' + event.violatedDirective + ' ' + event.blockedURI);
});
(function () {
  var originalFetch = window.fetch.bind(window);
  window.fetch = async function () {
    var args = arguments;
    var response = await originalFetch.apply(window, args);
    try {
      var input = args[0];
      var url = typeof input === 'string' ? input : (input && input.url) || '';
      var isRecognize = url.endsWith('/api/recognize');
      var isStatus = url.endsWith('/api/recognition/status');
      if (isRecognize || isStatus) {
        var clone = response.clone();
        var body = null;
        try { body = await clone.json(); } catch (error) { body = null; }
        window.__testFetchLog.push({
          url: url,
          kind: isRecognize ? 'recognize' : 'status',
          status: response.status,
          body: body,
        });
      }
    } catch (error) {
      // 测试日志记录失败不应影响应用请求
    }
    return response;
  };
})();
"""

SNAPSHOT_SCRIPT = r"""
(() => {
  const $ = (id) => document.getElementById(id);
  const noticeTone = (el) => {
    if (el.classList.contains('inline-notice--success')) return 'success';
    if (el.classList.contains('inline-notice--error')) return 'error';
    return 'warning';
  };
  const notice = (id) => {
    const el = $(id);
    return {
      hidden: el.hidden,
      title: el.querySelector('strong')?.textContent.trim() || '',
      text: el.querySelector('p')?.textContent.trim() || '',
      tone: noticeTone(el),
    };
  };
  const img = $('imagePreview');
  const fields = {};
  document.querySelectorAll('.field input, .field textarea').forEach((el) => {
    fields[el.id] = el.value;
  });
  const fieldsEditable = [...document.querySelectorAll('.field input, .field textarea')].every(
    (el) => !el.disabled && !el.readOnly
  );
  const actionButtons = [...document.querySelectorAll('[data-action]')].map((button) => {
    const rect = button.getBoundingClientRect();
    return {
      action: button.dataset.action,
      label: button.querySelector('strong')?.textContent.trim() || '',
      subtitle: button.querySelector('.action-text small')?.textContent.trim() || '',
      badge: button.querySelector('.action-badge')?.textContent.trim() || '',
      disabled: button.disabled,
      busy: button.getAttribute('aria-busy') === 'true',
      busyClass: button.classList.contains('is-busy'),
      width: Math.round(rect.width),
      height: Math.round(rect.height),
    };
  });
  const downloadButtons = [...document.querySelectorAll('.download-button')].map((button) => ({
    disabled: button.disabled,
    text: button.textContent.trim(),
  }));
  const toastEl = document.querySelector('.toast');
  const fieldFlags = {};
  document.querySelectorAll('[data-review-flag]').forEach((el) => {
    fieldFlags[el.dataset.reviewFlag] = !el.hidden;
  });
  const labels = [...document.querySelectorAll('.field label')].map((el) => {
    const clone = el.cloneNode(true);
    clone.querySelectorAll('.field-flag').forEach((child) => child.remove());
    return clone.textContent.trim();
  });
  const statusPill = $('modelStatusPill');
  const toastTone = !toastEl
    ? null
    : toastEl.classList.contains('toast--success')
      ? 'success'
      : toastEl.classList.contains('toast--error')
        ? 'error'
        : 'warning';

  return {
    title: document.title,
    readyState: document.readyState,
    labels: labels,
    fields,
    fieldsEditable,
    fieldFlags,
    needsReviewFieldCount: document.querySelectorAll('.field.is-needs-review').length,
    image: {
      status: $('imageStatus').textContent.trim(),
      previewHidden: $('previewPane').hidden,
      previewMetaHidden: $('previewMeta').hidden,
      dropzoneHidden: $('uploadTrigger').hidden,
      samplesHidden: $('uploadSamples').hidden,
      errorHidden: $('uploadError').hidden,
      error: $('uploadError').textContent.trim(),
      name: $('imageName').textContent.trim(),
      info: $('imageInfo').textContent.trim(),
      complete: img.complete,
      naturalWidth: img.naturalWidth,
      naturalHeight: img.naturalHeight,
      src: img.src,
      alt: img.alt,
      inputValue: $('imageInput').value,
      inputFiles: $('imageInput').files ? $('imageInput').files.length : 0,
    },
    actions: actionButtons,
    statuses: {
      recognition: $('recognitionStatus').textContent.trim(),
      poster: $('posterStatus').textContent.trim(),
      video: $('videoStatus').textContent.trim(),
    },
    notices: {
      recognition: notice('recognitionNotice'),
      poster: notice('posterNotice'),
      video: notice('videoNotice'),
    },
    availability: {
      modelStatus: $('modelStatusText').textContent.trim(),
      modelStatusVariant: statusPill.classList.contains('status-pill--ready')
        ? 'ready'
        : statusPill.classList.contains('status-pill--error')
          ? 'error'
          : statusPill.classList.contains('status-pill--pending')
            ? 'pending'
            : '',
      recognitionBadge: $('recognitionBadge').textContent.trim(),
      recognitionBadgeClass: $('recognitionBadge').className,
      actionBarTag: $('actionBarTag').textContent.trim(),
    },
    stageBadges: [...document.querySelectorAll('.stage-badge')].map((el) => el.textContent.trim()),
    posterCount: document.querySelectorAll('.poster-card').length,
    generatedMediaCount: document.querySelectorAll(
      '.poster-stage img:not([hidden]), .poster-stage video, .poster-stage canvas, #resultVideo[src]'
    ).length,
    downloads: downloadButtons,
    video: {
      hidden: $('resultVideo').hidden,
      src: $('resultVideo').getAttribute('src') || '',
      currentSrc: $('resultVideo').currentSrc || '',
      placeholderHidden: $('videoPlaceholder').hidden,
    },
    toast: toastEl
      ? {
          visible: toastEl.classList.contains('is-visible'),
          tone: toastTone,
          title: toastEl.querySelector('.toast__title')?.textContent.trim() || '',
          message: toastEl.querySelector('.toast__message')?.textContent.trim() || '',
        }
      : null,
  };
})()
"""


class CheckFailure(AssertionError):
    """验收项不满足时使用。"""


def require(condition: bool, label: str) -> None:
    if not condition:
        raise CheckFailure(label)
    print(f"  PASS  {label}", flush=True)


def section(label: str) -> None:
    print(f"\n[{label}]", flush=True)


def js(selector: str) -> str:
    return json.dumps(selector, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 本地 HTTP / 浏览器启动
# ---------------------------------------------------------------------------

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def fetch_bytes(url: str, method: str = "GET", timeout: float = 5.0) -> bytes:
    request = urllib.request.Request(url, method=method)
    with OPENER.open(request, timeout=timeout) as response:
        return response.read()


def fetch_json(url: str, method: str = "GET", timeout: float = 5.0):
    return json.loads(fetch_bytes(url, method=method, timeout=timeout).decode("utf-8"))


def request_status(url: str, data: bytes | None = None, headers: dict | None = None, timeout: float = 10.0) -> tuple[int, bytes]:
    request = urllib.request.Request(
        url,
        data=data,
        headers=headers or ({"Content-Type": "application/json"} if data is not None else {}),
        method="POST" if data is not None else "GET",
    )

    try:
        with OPENER.open(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def find_edge(explicit_path: str | None) -> str | None:
    candidates = []
    if explicit_path:
        candidates.append(explicit_path)
    env_path = os.environ.get("EDGE_PATH")
    if env_path:
        candidates.append(env_path)
    found = shutil.which("msedge")
    if found:
        candidates.append(found)
    for env_name in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(env_name)
        if not base:
            continue
        candidates.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
    candidates.extend(
        [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ]
    )
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def wait_for_debug_port(port: int, process: subprocess.Popen | None = None, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            raise RuntimeError(f"浏览器提前退出，退出码 {process.returncode}。")
        try:
            return fetch_json(f"http://127.0.0.1:{port}/json/version", timeout=1.0)
        except Exception as error:  # noqa: BLE001 - 轮询时记录最后一次错误
            last_error = error
            time.sleep(0.2)
    raise RuntimeError(f"未能在 {timeout:.0f} 秒内连接到浏览器调试端口 {port}：{last_error}")


def create_target(port: int, url: str) -> dict:
    encoded = urllib.parse.quote(url, safe="")
    endpoint = f"http://127.0.0.1:{port}/json/new?{encoded}"
    try:
        return fetch_json(endpoint, method="PUT")
    except urllib.error.HTTPError as error:
        if error.code in {405, 501}:
            return fetch_json(endpoint, method="GET")
        raise


def close_target(port: int, target_id: str) -> None:
    try:
        fetch_bytes(f"http://127.0.0.1:{port}/json/close/{target_id}", timeout=2.0)
    except Exception:  # noqa: BLE001 - 清理失败不影响验收结果
        pass


# ---------------------------------------------------------------------------
# CDP 封装
# ---------------------------------------------------------------------------


class CdpClient:
    def __init__(self, websocket_url: str) -> None:
        self.websocket = connect(websocket_url, max_size=None, open_timeout=10)
        self._next_id = 0

    def close(self) -> None:
        try:
            self.websocket.close()
        except Exception:  # noqa: BLE001 - 清理
            pass

    def call(self, method: str, params: dict | None = None, timeout: float = 30.0) -> dict:
        self._next_id += 1
        command_id = self._next_id
        self.websocket.send(json.dumps({"id": command_id, "method": method, "params": params or {}}))

        while True:
            message = json.loads(self.websocket.recv(timeout=timeout))

            if message.get("id") != command_id:
                continue

            if "error" in message:
                raise RuntimeError(f"CDP {method} 失败：{message['error']}")

            return message.get("result", {})

    def evaluate(self, expression: str, timeout: float = 30.0):
        result = self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
            timeout=timeout,
        )

        if "exceptionDetails" in result:
            description = result["exceptionDetails"].get("exception", {}).get("description")
            raise RuntimeError(f"页面脚本执行异常：{description or result['exceptionDetails']}")

        return result.get("result", {}).get("value")


# ---------------------------------------------------------------------------
# 页面操作与验收工具
# ---------------------------------------------------------------------------


def snapshot(client: CdpClient) -> dict:
    return client.evaluate(SNAPSHOT_SCRIPT)


def action_entry(state: dict, action: str) -> dict:
    for entry in state["actions"]:
        if entry["action"] == action:
            return entry
    raise CheckFailure(f"找不到操作按钮：{action}")


def wait_state(client: CdpClient, predicate, label: str, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout

    while True:
        last = snapshot(client)
        if predicate(last):
            return last

        if time.monotonic() >= deadline:
            raise CheckFailure(f"等待超时：{label}")

        time.sleep(0.12)


def wait_for_document_ready(client: CdpClient, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        ready = client.evaluate(
            "document.readyState === 'complete' && document.title === "
            + json.dumps(APP_TITLE, ensure_ascii=False)
            + " && document.querySelectorAll('[data-action]').length === 3"
        )

        if ready:
            return

        time.sleep(0.12)

    raise CheckFailure("等待工作台页面加载超时")


def set_viewport(client: CdpClient, width: int, height: int) -> None:
    client.call(
        "Emulation.setDeviceMetricsOverride",
        {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False},
    )
    client.call("Page.bringToFront")
    time.sleep(0.18)


def bring_to_front(client: CdpClient) -> None:
    client.call("Page.bringToFront")
    time.sleep(0.06)


def click(client: CdpClient, selector: str) -> None:
    bring_to_front(client)
    info = client.evaluate(
        f"""(() => {{
          const el = document.querySelector({js(selector)});
          if (!el) return null;
          el.scrollIntoView({{ block: 'center', inline: 'center', behavior: 'instant' }});
          const rect = el.getBoundingClientRect();
          return {{
            x: rect.left + rect.width / 2,
            y: rect.top + rect.height / 2,
            width: rect.width,
            height: rect.height,
            disabled: Boolean(el.disabled),
          }};
        }})()"""
    )

    if not info or info["width"] <= 0 or info["height"] <= 0:
        raise CheckFailure(f"找不到可点击元素：{selector}")
    if info["disabled"]:
        raise CheckFailure(f"元素处于禁用状态，无法点击：{selector}")

    time.sleep(0.12)
    client.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": info["x"], "y": info["y"]})
    client.call(
        "Input.dispatchMouseEvent",
        {"type": "mousePressed", "x": info["x"], "y": info["y"], "button": "left", "clickCount": 1},
    )
    client.call(
        "Input.dispatchMouseEvent",
        {"type": "mouseReleased", "x": info["x"], "y": info["y"], "button": "left", "clickCount": 1},
    )


def click_and_read_immediate_state(client: CdpClient, selector: str) -> dict:
    """同步点击按钮并在同一段脚本里读取点击后的即时状态。"""
    bring_to_front(client)
    info = client.evaluate(
        f"""(() => {{
          const button = document.querySelector({js(selector)});
          if (!button) return null;
          button.scrollIntoView({{ block: 'center', inline: 'center', behavior: 'instant' }});
          if (button.disabled) return {{ error: 'disabled' }};
          button.click();
          return {{
            disabled: button.disabled,
            ariaBusy: button.getAttribute('aria-busy'),
            busyClass: button.classList.contains('is-busy'),
            badge: button.querySelector('.action-badge')?.textContent.trim() || '',
            subtitle: button.querySelector('.action-text small')?.textContent.trim() || '',
            status: document.getElementById('recognitionStatus').textContent.trim(),
            noticeHidden: document.getElementById('recognitionNotice').hidden,
            noticeTitle: document.getElementById('recognitionNoticeTitle').textContent.trim(),
          }};
        }})()"""
    )

    if not info or info.get("error") == "disabled":
        raise CheckFailure(f"无法点击元素：{selector}")
    return info


def type_into(client: CdpClient, selector: str, text: str, label: str) -> None:
    focused = client.evaluate(
        f"""(() => {{
          const el = document.querySelector({js(selector)});
          if (!el) return false;
          el.focus();
          if (typeof el.select === 'function') el.select();
          return document.activeElement === el;
        }})()"""
    )

    if not focused:
        raise CheckFailure(f"无法聚焦输入框：{label}")

    client.call("Input.insertText", {"text": text})
    time.sleep(0.04)
    actual = client.evaluate(f"document.querySelector({js(selector)}).value")

    if actual != text:
        raise CheckFailure(f"字段“{label}”未能成功输入：期望 {text!r}，实际 {actual!r}")


def set_file_input(client: CdpClient, file_path: Path) -> None:
    if not file_path.is_file():
        raise CheckFailure(f"测试文件不存在：{file_path}")

    document = client.call("DOM.getDocument", {"depth": 1})
    node = client.call(
        "DOM.querySelector",
        {"nodeId": document["root"]["nodeId"], "selector": "#imageInput"},
    )

    if not node.get("nodeId"):
        raise CheckFailure("找不到图片文件输入框 #imageInput")

    client.call(
        "DOM.setFileInputFiles",
        {"files": [str(file_path.resolve())], "nodeId": node["nodeId"]},
    )


def capture_screenshot(client: CdpClient, path: Path) -> None:
    bring_to_front(client)
    time.sleep(0.2)
    result = client.call("Page.captureScreenshot", {"format": "png", "fromSurface": True}, timeout=30.0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(base64.b64decode(result["data"]))


def capture_full_page(client: CdpClient, path: Path, width: int = 1440) -> None:
    set_viewport(client, width, 900)
    client.evaluate("window.scrollTo({ top: 0, behavior: 'instant' })")
    time.sleep(0.15)
    height = int(client.evaluate("Math.max(document.documentElement.scrollHeight, document.body.scrollHeight)"))
    height = max(900, min(height, 8000))
    set_viewport(client, width, height)
    time.sleep(0.25)
    capture_screenshot(client, path)
    set_viewport(client, width, 1000)


def scroll_to_selector(client: CdpClient, selector: str, offset: int = 86) -> None:
    bring_to_front(client)
    client.evaluate(
        f"""(() => {{
          const el = document.querySelector({js(selector)});
          if (!el) return;
          const top = el.getBoundingClientRect().top + window.scrollY - {offset};
          window.scrollTo({{ top, behavior: 'instant' }});
        }})()"""
    )
    time.sleep(0.2)


def dismiss_toast(client: CdpClient) -> None:
    if client.evaluate("Boolean(document.querySelector('.toast__close'))"):
        click(client, ".toast__close")
        wait_state(client, lambda s: s["toast"] is None, "关闭全局提示", timeout=3.0)


def layout_report(client: CdpClient) -> dict:
    return client.evaluate(
        r"""
        (() => {
          const vw = window.innerWidth;
          const offenders = [];
          for (const el of document.querySelectorAll('body *')) {
            const style = getComputedStyle(el);
            if (style.display === 'none' || style.visibility === 'hidden' || style.position === 'fixed') continue;
            const rect = el.getBoundingClientRect();
            if (rect.width > 0 && rect.height > 0 && (rect.right > vw + 1 || rect.left < -1)) {
              const cls = typeof el.className === 'string' && el.className ? '.' + el.className.trim().split(/\s+/)[0] : '';
              offenders.push(el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + cls);
              if (offenders.length >= 6) break;
            }
          }
          const actions = [...document.querySelectorAll('[data-action]')].map((button) => {
            const rect = button.getBoundingClientRect();
            return {
              action: button.dataset.action,
              width: Math.round(rect.width),
              height: Math.round(rect.height),
              fits: rect.left >= -1 && rect.right <= vw + 1,
            };
          });
          return {
            width: vw,
            scrollWidth: document.documentElement.scrollWidth,
            documentOverflow: document.documentElement.scrollWidth > vw + 1,
            offenders,
            actions,
            pageTitleVisible: Boolean(document.querySelector('#hero-title')),
          };
        })()
        """
    )


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# v0.6 页面快照与接口辅助
# ---------------------------------------------------------------------------

V03_SNAPSHOT_SCRIPT = r"""
(() => {
  const $ = (id) => document.getElementById(id);
  const txt = (id) => {
    const el = $(id);
    return el ? el.textContent.trim() : '';
  };
  const noticeTone = (el) => {
    if (el.classList.contains('inline-notice--success')) return 'success';
    if (el.classList.contains('inline-notice--error')) return 'error';
    if (el.classList.contains('inline-notice--info')) return 'info';
    return 'warning';
  };
  const notice = (id) => {
    const el = $(id);
    if (!el) return { hidden: true, title: '', text: '', tone: 'warning' };
    return {
      hidden: el.hidden,
      title: el.querySelector('strong')?.textContent.trim() || '',
      text: el.querySelector('p')?.textContent.trim() || '',
      tone: noticeTone(el),
    };
  };
  const pillVariant = (id) => {
    const el = $(id);
    if (!el) return '';
    return ['neutral', 'ready', 'pending', 'error'].find((variant) => el.classList.contains('pill--' + variant)) || '';
  };
  const fields = {};
  document.querySelectorAll('.field input, .field textarea').forEach((el) => {
    fields[el.id] = el.value;
  });
  const fieldsEditable = [...document.querySelectorAll('.field input, .field textarea')].every(
    (el) => !el.disabled && !el.readOnly
  );
  const fieldFlags = {};
  const flagButtons = {};
  document.querySelectorAll('[data-review-flag]').forEach((el) => {
    fieldFlags[el.dataset.reviewFlag] = !el.hidden;
    flagButtons[el.dataset.reviewFlag] = {
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || '',
      ariaLabel: el.getAttribute('aria-label') || '',
      disabled: Boolean(el.disabled),
      hidden: Boolean(el.hidden),
      insideLabel: Boolean(el.closest('label')),
    };
  });
  const labels = [...document.querySelectorAll('.field label')].map((el) => el.textContent.trim());
  const actions = [...document.querySelectorAll('[data-action]')].map((button) => {
    const rect = button.getBoundingClientRect();
    return {
      action: button.dataset.action,
      label: button.querySelector('strong')?.textContent.trim() || '',
      subtitle: button.querySelector('.action-text small')?.textContent.trim() || '',
      badge: button.querySelector('.action-badge')?.textContent.trim() || '',
      disabled: Boolean(button.disabled),
      busy: button.getAttribute('aria-busy') === 'true',
      busyClass: button.classList.contains('is-busy'),
      width: Math.round(rect.width),
      height: Math.round(rect.height),
    };
  });
  const downloadButtons = [...document.querySelectorAll('.download-button')].map((button) => ({
    disabled: Boolean(button.disabled),
    text: button.textContent.trim(),
  }));
  const toastEl = document.querySelector('.toast');
  const toastTone = !toastEl
    ? null
    : toastEl.classList.contains('toast--success')
      ? 'success'
      : toastEl.classList.contains('toast--error')
        ? 'error'
        : 'warning';
  const dataItem = (statusId, metaId) => ({
    status: txt(statusId),
    state: $(statusId)?.dataset.state || '',
    meta: txt(metaId),
  });
  let previewKeys = [];
  let previewParseError = '';
  try {
    const previewRaw = $('productDataPreview')?.textContent || '';
    previewKeys = Object.keys(JSON.parse(previewRaw));
  } catch (error) {
    previewParseError = String(error);
  }
  const img = $('imagePreview');

  return {
    title: document.title,
    readyState: document.readyState,
    labels,
    fields,
    fieldsEditable,
    fieldFlags,
    flagButtons,
    needsReviewFieldCount: document.querySelectorAll('.field.is-needs-review').length,
    image: {
      status: txt('imageStatus'),
      previewHidden: Boolean($('previewPane')?.hidden),
      previewMetaHidden: Boolean($('previewMeta')?.hidden),
      dropzoneHidden: Boolean($('uploadTrigger')?.hidden),
      samplesHidden: Boolean($('uploadSamples')?.hidden),
      errorHidden: Boolean($('uploadError')?.hidden),
      error: txt('uploadError'),
      name: txt('imageName'),
      info: txt('imageInfo'),
      complete: Boolean(img?.complete),
      naturalWidth: Number(img?.naturalWidth || 0),
      naturalHeight: Number(img?.naturalHeight || 0),
      src: img?.src || '',
      alt: img?.alt || '',
      inputValue: $('imageInput')?.value || '',
      inputFiles: $('imageInput')?.files ? $('imageInput').files.length : 0,
    },
    actions,
    statuses: {
      recognition: txt('recognitionStatus'),
      promo: txt('promoStatus'),
      poster: txt('posterStatus'),
      video: txt('videoStatus'),
    },
    notices: {
      recognition: notice('recognitionNotice'),
      promo: notice('promoNotice'),
      poster: notice('posterNotice'),
      video: notice('videoNotice'),
    },
    availability: {
      modelStatus: txt('modelStatusText'),
      modelStatusVariant: $('modelStatusPill')?.classList.contains('status-pill--ready')
        ? 'ready'
        : $('modelStatusPill')?.classList.contains('status-pill--error')
          ? 'error'
          : $('modelStatusPill')?.classList.contains('status-pill--pending')
            ? 'pending'
            : '',
      recognitionBadge: txt('recognitionBadge'),
      recognitionBadgeClass: $('recognitionBadge')?.className || '',
      actionBarTag: txt('actionBarTag'),
    },
    data: {
      savePill: txt('saveStatePill'),
      saveVariant: pillVariant('saveStatePill'),
      retryHidden: Boolean($('retrySaveButton')?.hidden),
      retryDisabled: Boolean($('retrySaveButton')?.disabled),
      items: {
        original: dataItem('originalRecognitionStatus', 'originalRecognitionMeta'),
        current: dataItem('currentDataStatus', 'saveStateText'),
        confirmed: dataItem('confirmedProductStatus', 'confirmedProductMeta'),
        unified: dataItem('unifiedDataStatus', 'unifiedDataMeta'),
      },
      previewOpen: Boolean($('dataPreviewDetails')?.open),
      previewKeys,
      previewParseError,
    },
    confirm: {
      text: txt('confirmProductButtonText'),
      disabled: Boolean($('confirmProductButton')?.disabled),
      confirmedClass: Boolean($('confirmProductButton')?.classList.contains('is-confirmed')),
      buttonTitle: $('confirmProductButton')?.title || '',
    },
    promo: {
      status: txt('promoStatus'),
      statusVariant: pillVariant('promoStatus'),
      buttonText: txt('generatePromoButtonText'),
      buttonDisabled: Boolean($('generatePromoButton')?.disabled),
      buttonTitle: $('generatePromoButton')?.title || '',
      filledCount: ['promo-title', 'promo-slogan', 'promo-audience', 'promo-extra'].filter((id) => {
        const input = $(id);
        return Boolean(input && input.value.trim());
      }).length,
      extraField: Boolean($('promo-extra')),
      notice: notice('promoNotice'),
    },
    stageBadges: [...document.querySelectorAll('.stage-badge')].map((el) => el.textContent.trim()),
    posterCount: document.querySelectorAll('.poster-card').length,
    generatedMediaCount: document.querySelectorAll(
      '.poster-stage img:not([hidden]), .poster-stage video, .poster-stage canvas, #resultVideo[src]'
    ).length,
    downloads: downloadButtons,
    video: {
      hidden: Boolean($('resultVideo')?.hidden),
      src: $('resultVideo')?.getAttribute('src') || '',
      currentSrc: $('resultVideo')?.currentSrc || '',
      placeholderHidden: Boolean($('videoPlaceholder')?.hidden),
    },
    videoSources: [...document.querySelectorAll('[data-video-source]')].map((button) => ({
      style: button.dataset.videoSource || '',
      disabled: Boolean(button.disabled),
      label: button.textContent.trim(),
      pressed: button.getAttribute('aria-pressed') === 'true',
      title: button.title || '',
    })),
    videoControls: {
      promptDisabled: Boolean($('videoPrompt')?.disabled),
      generateDisabled: Boolean($('videoGenerateButton')?.disabled),
      downloadDisabled: Boolean($('videoDownload')?.disabled),
      referenceHidden: Boolean($('videoReferenceImage')?.hidden),
    },
    toast: toastEl
      ? {
          visible: toastEl.classList.contains('is-visible'),
          tone: toastTone,
          title: toastEl.querySelector('.toast__title')?.textContent.trim() || '',
          message: toastEl.querySelector('.toast__message')?.textContent.trim() || '',
        }
      : null,
    testIssues: window.__testIssues || [],
    fetchLog: window.__testFetchLog || [],
  };
})()
"""

PRODUCT_KEYS = ["name", "category", "appearance", "colors", "culture", "sellingPoints"]
PROMO_KEYS = ["title", "slogan", "audience", "extra"]


def v03_snapshot(client: CdpClient) -> dict:
    return client.evaluate(V03_SNAPSHOT_SCRIPT)


def v03_action_entry(state: dict, action: str) -> dict:
    for entry in state["actions"]:
        if entry["action"] == action:
            return entry
    raise CheckFailure(f"找不到操作按钮：{action}")


def wait_v03(client: CdpClient, predicate, label: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout

    while True:
        last = v03_snapshot(client)
        if predicate(last):
            return last

        if time.monotonic() >= deadline:
            raise CheckFailure(f"等待超时：{label}")

        time.sleep(0.12)


def api_json(app_url: str, method: str, path: str, payload=None, timeout: float = 20.0):
    url = app_url.rstrip("/") + "/" + path.lstrip("/")
    data = None
    headers = {"Accept": "application/json"}

    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = urllib.request.Request(url, data=data, headers=headers, method=method)

    try:
        with OPENER.open(request, timeout=timeout) as response:
            raw = response.read()
            status = response.status
    except urllib.error.HTTPError as error:
        raw = error.read()
        status = error.code

    try:
        parsed = json.loads(raw.decode("utf-8"))
    except Exception:
        parsed = None

    return status, parsed


def get_profile(app_url: str) -> dict:
    status, payload = api_json(app_url, "GET", "/api/product-profile")
    require(status == 200 and payload and payload.get("ok") is True, "读取本机产品资料")
    profile = payload.get("profile")
    require(isinstance(profile, dict), "产品资料返回 JSON 对象")
    return profile


def reset_profile(app_url: str) -> dict:
    status, payload = api_json(app_url, "DELETE", "/api/product-profile")
    require(status == 200 and payload and payload.get("ok") is True, "清空本机产品资料")
    profile = payload.get("profile")
    require(isinstance(profile, dict) and profile.get("image") is None and profile.get("revision") == 0, "清空后产品资料处于初始状态")
    return profile


def reset_posters(app_url: str) -> dict:
    status, payload = api_json(app_url, "DELETE", "/api/posters")
    require(status == 200 and payload and payload.get("ok") is True, "清空本机海报记录")

    status, payload = api_json(app_url, "GET", "/api/posters")
    require(status == 200 and payload and payload.get("ok") is True, "读取清空后的海报状态")
    posters = payload.get("posters") or {}
    styles = posters.get("styles") or {}

    for style_key in ("guofeng", "youth", "minimal"):
        entry = styles.get(style_key) or {}
        require(
            entry.get("status") == "idle"
            and entry.get("base_image") is None
            and entry.get("poster_image") is None
            and (entry.get("typeset") or {}).get("status") == "idle",
            f"清空后 {style_key} 无残留海报",
        )

    return posters


def reset_video(app_url: str) -> dict:
    status, payload = api_json(app_url, "DELETE", "/api/video")
    require(status == 200 and payload and payload.get("ok") is True, "清空本机视频素材与任务记录")

    status, payload = api_json(app_url, "GET", "/api/video")
    require(status == 200 and payload and payload.get("ok") is True, "读取清空后的视频状态")
    video = payload.get("video") or {}
    job = video.get("job") or {}
    selection = video.get("selection") or {}
    require(
        selection.get("style") is None
        and video.get("output") is None
        and job.get("status") == "idle",
        "清空后视频状态处于初始状态",
    )
    return video


def wait_server_profile(app_url: str, predicate, label: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    last = None

    while True:
        status, payload = api_json(app_url, "GET", "/api/product-profile")
        if status == 200 and payload and payload.get("ok") is True:
            last = payload.get("profile")
            if isinstance(last, dict) and predicate(last):
                return last
        if time.monotonic() >= deadline:
            raise CheckFailure(f"等待服务端产品资料超时：{label}")
        time.sleep(0.18)


def validate_profile_shape(profile: dict, label: str) -> None:
    for key in [
        "version",
        "revision",
        "updatedAt",
        "image",
        "originalRecognition",
        "currentProduct",
        "currentPromo",
        "promoDraft",
        "promoOwnership",
        "confirmedProduct",
        "unified",
    ]:
        if key not in profile:
            raise CheckFailure(f"{label} 缺少字段：{key}")

    current = profile.get("currentProduct")
    if not isinstance(current, dict) or set(current.keys()) != set(PRODUCT_KEYS):
        raise CheckFailure(f"{label} 的 currentProduct 字段集合不正确")

    for key in PRODUCT_KEYS:
        item = current.get(key)
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("value"), str)
            or not isinstance(item.get("needsReview"), bool)
        ):
            raise CheckFailure(f"{label} 的 currentProduct.{key} 结构不正确")

    promo = profile.get("currentPromo")
    if not isinstance(promo, dict) or set(promo.keys()) != set(PROMO_KEYS):
        raise CheckFailure(f"{label} 的 currentPromo 字段集合不正确")

    for key in PROMO_KEYS:
        if not isinstance(promo.get(key), str):
            raise CheckFailure(f"{label} 的 currentPromo.{key} 必须是字符串")


def require_profile_shape(profile: dict, label: str) -> None:
    validate_profile_shape(profile, label)
    print(f"  PASS  {label} 的数据结构完整", flush=True)


def reload_page(client: CdpClient, app_url: str) -> None:
    token = f"reload={int(time.time() * 1000)}"
    client.call("Page.navigate", {"url": app_url + "?" + token})
    deadline = time.monotonic() + 15.0

    while time.monotonic() < deadline:
        if client.evaluate(f"location.search.includes({json.dumps(token)})"):
            break
        time.sleep(0.06)
    else:
        raise CheckFailure("页面刷新导航未生效")

    wait_for_document_ready(client)


def scroll_to_top(client: CdpClient) -> None:
    client.evaluate("window.scrollTo({ top: 0, behavior: 'instant' })")
    time.sleep(0.12)


def page_version_text(client: CdpClient) -> dict:
    return client.evaluate(
        """(() => ({
          version: document.querySelector('.version-chip')?.textContent.trim() || '',
          footer: [...document.querySelectorAll('.app-footer p')].map((el) => el.textContent.trim()).join(' | '),
          description: document.querySelector('meta[name="description"]')?.getAttribute('content') || '',
        }))()"""
    )


# ---------------------------------------------------------------------------
# v0.6 验收步骤
# ---------------------------------------------------------------------------


def test_service_preflight(app_url: str) -> None:
    section("0. 服务预检")
    health = fetch_json(app_url + "api/health")
    require(health.get("version") == "0.6.0", "服务端版本为 0.6.0")
    capabilities = health.get("capabilities") or {}
    require(
        capabilities.get("recognition") is True and capabilities.get("promoDraft") is True,
        "服务端声明已接入识别与宣传初稿能力",
    )
    require(
        capabilities.get("poster") is True
        and capabilities.get("posterTypography") is True
        and capabilities.get("video") is True,
        "服务端声明海报底图、中文文字排版与视频已接入",
    )
    video_generation = health.get("videoGeneration") or {}
    require(
        video_generation.get("available") is True
        and video_generation.get("model") == "MiniMaxAI/MiniMax-H3"
        and video_generation.get("duration") == 5
        and video_generation.get("resolution") == "480p"
        and video_generation.get("ratio") == "9:16"
        and video_generation.get("output_directory") == "outputs/videos",
        "服务端声明 MiniMax-H3 视频配置与 outputs/videos 保存目录",
    )
    require(
        isinstance(video_generation.get("api_key_configured"), bool),
        "视频配置摘要只暴露 API Key 是否已配置，不返回密钥值",
    )
    poster_generation = health.get("posterGeneration") or {}
    require(poster_generation.get("model") == "Kwai-Kolors/Kolors", "海报模型为 Kwai-Kolors/Kolors")
    require(
        isinstance(poster_generation.get("api_key_configured"), bool),
        "海报配置摘要只暴露 API Key 是否已配置，不返回密钥值",
    )
    require(
        poster_generation.get("max_per_minute") == 2 and poster_generation.get("max_per_day") == 400,
        "海报本地限流摘要为每 Key 每分钟 2 张、每天 400 张",
    )
    require(
        (poster_generation.get("typography") or {}).get("available") is True
        and bool((poster_generation.get("typography") or {}).get("styles")),
        "服务端声明海报文字排版可用并返回字体/字号/颜色/位置设置",
    )

    recognition = fetch_json(app_url + "api/recognition/status")
    require(recognition.get("connected") is True, "DSH 识别桥接已连接")
    require(
        bool(recognition.get("provider")) and bool(recognition.get("model")),
        "识别状态包含当前提供方与模型",
    )

    reset_profile(app_url)
    reset_posters(app_url)
    reset_video(app_url)

    status_code, payload = api_json(app_url, "POST", "/api/posters/generate", {"style": "not-a-style"})
    require(
        status_code == 400 and (payload or {}).get("error", {}).get("code") == "INVALID_POSTER_STYLE",
        "海报生成接口拒绝未知风格",
    )
    status_code, payload = api_json(app_url, "POST", "/api/posters/typeset", {"style": "not-a-style"})
    require(
        status_code == 400 and (payload or {}).get("error", {}).get("code") == "INVALID_POSTER_STYLE",
        "海报文字排版接口拒绝未知风格",
    )
    status_code, _ = request_status(app_url + "api/posters/image?style=guofeng&kind=base")
    require(status_code == 404, "尚无海报时海报图片接口返回 404")

    empty_profile = get_profile(app_url)
    require(
        empty_profile.get("image") is None
        and empty_profile.get("originalRecognition") is None
        and empty_profile.get("confirmedProduct") is None
        and empty_profile.get("unified") is None,
        "本机产品资料为空状态",
    )
    require(
        all(item["value"] == "" and item["needsReview"] is False for item in empty_profile["currentProduct"].values()),
        "空状态的当前产品字段结构化且无内容",
    )

    status_code, _ = request_status(app_url + "api/product-profile/image")
    require(status_code == 404, "尚无图片时图片接口返回 404")

    status_code, payload = api_json(app_url, "POST", "/api/promo-draft", {"product": {}})
    require(
        status_code == 400 and (payload or {}).get("error", {}).get("code") == "INVALID_PROFILE",
        "宣传初稿接口拒绝无效产品字段",
    )

    status_code, payload = api_json(app_url, "PUT", "/api/product-profile", {"currentProduct": {}})
    require(
        status_code == 400 and (payload or {}).get("error", {}).get("code") == "INVALID_PROFILE",
        "资料保存接口拒绝不完整请求",
    )

    for protected_path in (
        ".runtime/dsh-bridge.json",
        ".runtime/posters/state.json",
        ".runtime/video/state.json",
        ".env",
        "server.py",
        "video_generation.py",
        "tests/e2e_check.py",
        "tests/poster_check.py",
        "tests/typography_check.py",
        "tests/video_check.py",
        ".gitignore",
    ):
        status_code, _ = request_status(app_url + protected_path)
        require(status_code == 404, f"静态服务不公开 {protected_path}")

    status_code, _ = request_status(app_url + "api/not-a-real-endpoint")
    require(status_code == 404, "未知 API 路径返回 404")


def test_initial_state(client: CdpClient, artifacts: Path) -> None:
    section("1. 页面初始状态")
    state = wait_v03(
        client,
        lambda s: s["availability"]["modelStatusVariant"] == "ready"
        and s["fieldsEditable"]
        and not any(action["busy"] for action in s["actions"])
        and s["data"]["savePill"] == "尚未保存"
        and s["statuses"]["video"] == "待选素材",
        "页面初始化完成",
        timeout=20.0,
    )

    require(state["title"] == APP_TITLE, "页面标题正确")
    require(state["labels"] == FIELD_LABELS, "十个字段标签齐全且顺序正确")
    require(all(value == "" for value in state["fields"].values()), "初始字段全部为空")
    require(state["fieldsEditable"], "初始字段可编辑")
    require(state["fieldFlags"] and all(not visible for visible in state["fieldFlags"].values()), "初始没有需确认标记")
    require(state["needsReviewFieldCount"] == 0, "初始没有需确认字段高亮")

    flag_buttons = state["flagButtons"]
    require(
        len(flag_buttons) == 6
        and all(button["tag"] == "button" and button["type"] == "button" for button in flag_buttons.values()),
        "六个需确认标记都是可操作按钮",
    )
    require(
        all(button["ariaLabel"] and not button["insideLabel"] for button in flag_buttons.values()),
        "需确认按钮有可读标签且不嵌套在 label 中",
    )

    require(state["image"]["status"] == "未上传", "初始图片状态为未上传")
    require(
        state["image"]["previewHidden"]
        and not state["image"]["dropzoneHidden"]
        and not state["image"]["samplesHidden"],
        "初始显示上传入口与示例图入口",
    )
    require(state["statuses"]["recognition"] == "未识别", "初始识别状态正确")
    require(state["statuses"]["promo"] == "未生成", "初始宣传状态正确")
    require(state["statuses"]["poster"] == "尚未生成", "初始海报状态为尚未生成")
    require(state["statuses"]["video"] == "待选素材", "初始视频状态为待选素材")
    require(not state["confirm"]["disabled"] and state["confirm"]["text"] == "确认产品信息", "确认产品信息按钮可见且可操作")
    require(state["promo"]["buttonDisabled"] and state["promo"]["extraField"], "宣传初稿按钮在无产品信息时禁用，且包含补充信息字段")
    require(state["promo"]["filledCount"] == 0, "四个宣传字段初始为空")

    data = state["data"]
    require(data["savePill"] == "尚未保存", "初始保存状态为尚未保存")
    require(data["items"]["original"]["status"] == "尚未生成", "初始原始识别结果状态正确")
    require(data["items"]["current"]["status"] == "尚未保存", "初始当前产品资料状态正确")
    require(data["items"]["confirmed"]["status"] == "未确认", "初始确认状态正确")
    require(data["items"]["unified"]["status"] == "未生成", "初始统一数据状态正确")

    recognition_action = v03_action_entry(state, "recognition")
    require(recognition_action["subtitle"] == "识图 · 填字段 · 写初稿", "识别按钮提示已包含宣传初稿阶段")
    require(recognition_action["badge"] == "已接入", "识别按钮显示已接入")
    require(v03_action_entry(state, "poster")["badge"] == "待确认", "海报按钮等待产品确认")
    require(
        v03_action_entry(state, "video")["badge"] == "待选素材"
        and v03_action_entry(state, "video")["disabled"] is True,
        "视频按钮在未选择素材时显示待选素材并禁用",
    )
    require(
        v03_action_entry(state, "video")["subtitle"] == "MiniMax-H3 · 5 秒 480p 9:16",
        "视频按钮副标题标明 MiniMax-H3 与默认规格",
    )
    require(
        v03_action_entry(state, "poster")["subtitle"] == "Kolors · 依次生成三款底图",
        "海报按钮副标题标明 Kolors 与三款底图",
    )
    require(state["availability"]["modelStatus"] == "DeepSeek 识别已连接", "页眉显示模型已连接")
    require(not state["testIssues"], "初始页面没有脚本、资源或 CSP 错误")

    version_info = page_version_text(client)
    require(version_info["version"] == "工作台 v0.6", "页面版本标识为 v0.6")
    require(
        "v0.6" in version_info["footer"]
        and "宣传初稿" in version_info["footer"]
        and "Kolors" in version_info["footer"]
        and "文字排版" in version_info["footer"]
        and "MiniMax-H3" in version_info["footer"]
        and "宣传视频" in version_info["footer"],
        "页脚说明已更新到 v0.6 并标明海报、文字排版与视频能力",
    )
    require(
        "宣传初稿" in version_info["description"]
        and "Kolors" in version_info["description"]
        and "分层排版" in version_info["description"]
        and "MiniMax-H3" in version_info["description"],
        "页面描述已包含宣传初稿、Kolors 海报、中文分层排版与 MiniMax-H3 视频能力",
    )

    require(state["posterCount"] == 3, "海报卡片仍为三种风格")
    require(state["generatedMediaCount"] == 0, "初始没有可见的生成媒体")
    require(
        len(state["videoSources"]) == 3
        and all(
            source["disabled"] is True
            and source["label"] == "选作视频素材"
            and source["pressed"] is False
            for source in state["videoSources"]
        ),
        "没有海报底图时三个选作视频素材按钮均禁用",
    )
    require(
        state["videoControls"]["promptDisabled"] is True
        and state["videoControls"]["generateDisabled"] is True
        and state["videoControls"]["downloadDisabled"] is True
        and state["videoControls"]["referenceHidden"] is True,
        "未选择视频素材时提示词、生成和下载入口禁用且不显示参考首帧",
    )
    require(
        state["video"]["hidden"] is True
        and state["video"]["placeholderHidden"] is False
        and not state["video"]["src"]
        and not state["video"]["currentSrc"],
        "初始视频区只显示占位，没有视频源",
    )
    require(
        client.evaluate("Boolean(document.getElementById('posterTypesetButton'))"),
        "页面包含海报文字排版按钮",
    )
    require(
        client.evaluate("document.getElementById('posterTypesetButton').disabled"),
        "没有底图时文字排版按钮禁用",
    )
    require(
        client.evaluate("document.getElementById('posterTypesetStatus').textContent.trim()") == "等待底图",
        "没有底图时文字排版状态为等待底图",
    )
    require(
        state["downloads"] and all(button["disabled"] for button in state["downloads"]),
        "未生成结果时下载按钮禁用",
    )

    capture_screenshot(client, artifacts / "v03-01-initial-1440.png")

    e2e_click(client, '[data-action="recognition"]')
    state = wait_v03(
        client,
        lambda s: not s["notices"]["recognition"]["hidden"]
        and "请先上传产品图片" in s["notices"]["recognition"]["title"]
        and not v03_action_entry(s, "recognition")["busy"],
        "未上传图片时点击识别的提示",
        timeout=5.0,
    )
    require(state["fieldsEditable"] is True, "未上传图片的空操作不会锁定字段")
    require(state["data"]["savePill"] == "尚未保存", "未上传图片的空操作不会写入产品资料")
    dismiss_toast_if_visible(client)


def dismiss_toast_if_visible(client: CdpClient) -> None:
    if client.evaluate("Boolean(document.querySelector('.toast'))"):
        e2e_click(client, ".toast__close")
        wait_until(client, "!document.querySelector('.toast')", "关闭全局提示", timeout=3.0)


def wait_until(client: CdpClient, expression: str, label: str, timeout: float = 10.0):
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        value = client.evaluate(expression)
        if value:
            return value
        time.sleep(0.08)

    raise CheckFailure(f"等待超时：{label}")


def e2e_click(client: CdpClient, selector: str) -> None:
    click(client, selector)


def test_upload_real_image(client: CdpClient, artifacts: Path, app_url: str) -> None:
    section("2. 上传真实产品图片与本机持久化")
    set_file_input(client, ORIGINAL_IMAGE)
    state = wait_v03(
        client,
        lambda s: s["image"]["status"] == "已上传"
        and not s["image"]["previewHidden"]
        and s["image"]["naturalWidth"] > 0
        and s["data"]["savePill"] == "已保存"
        and s["fieldsEditable"],
        "真实图片上传完成",
        timeout=30.0,
    )

    require(state["image"]["name"] == ORIGINAL_IMAGE.name, "图片预览显示原文件名")
    require(state["image"]["naturalWidth"] == 790 and state["image"]["naturalHeight"] == 790, "图片按原始尺寸预览")
    require(state["image"]["previewMetaHidden"] is False and state["image"]["dropzoneHidden"] is True, "上传后展示文件信息")
    require(state["image"]["samplesHidden"] is True, "上传后隐藏示例图入口")
    require(state["image"]["errorHidden"], "上传完成后没有上传错误")
    require(state["statuses"]["recognition"] == "未识别", "上传图片后识别状态仍为未识别")
    require(state["data"]["savePill"] == "已保存", "图片保存状态为已保存")
    require(state["data"]["items"]["current"]["status"] == "已保存", "数据面板显示当前资料已保存")

    profile = wait_server_profile(
        app_url,
        lambda p: p.get("image") is not None
        and p["image"].get("name") == ORIGINAL_IMAGE.name
        and p.get("updatedAt") is not None,
        "图片元数据写入产品资料",
    )
    validate_profile_shape(profile, "上传图片后的产品资料")
    image = profile["image"]
    require(image["width"] == 790 and image["height"] == 790, "产品资料记录图片尺寸")
    require(image["mediaType"] == "image/jpeg", "产品资料记录图片类型")
    require(image["bytes"] == ORIGINAL_IMAGE.stat().st_size, "产品资料记录图片字节数")
    require(image["url"].startswith("/api/product-profile/image?v="), "产品资料记录图片接口地址")
    require(profile["originalRecognition"] is None, "上传图片不会伪造识别结果")
    require(profile["confirmedProduct"] is None and profile["unified"] is None, "上传图片后尚未确认")
    require(profile["promoDraft"] is None, "上传图片后没有宣传初稿")
    require(image["id"], "图片有独立标识")

    status_code, image_bytes = request_status(app_url + "api/product-profile/image")
    require(status_code == 200, "图片接口返回已保存的产品图片")
    require(image_bytes == ORIGINAL_IMAGE.read_bytes(), "图片接口返回的字节与原文件一致")

    require(not state["testIssues"], "上传图片后没有页面错误")
    scroll_to_top(client)
    capture_screenshot(client, artifacts / "v03-02-uploaded-1440.png")


def test_real_recognition(client: CdpClient, artifacts: Path, app_url: str) -> dict:
    section("3. 真实产品识别与宣传初稿")
    e2e_click(client, '[data-action="recognition"]')
    busy_state = wait_v03(
        client,
        lambda s: v03_action_entry(s, "recognition")["busy"] and not s["fieldsEditable"],
        "识别与初稿生成忙碌状态",
        timeout=6.0,
    )
    require("正在" in v03_action_entry(busy_state, "recognition")["subtitle"], "忙碌时识别按钮显示进行中文案")
    require(busy_state["image"]["status"] == "已上传", "识别过程保留图片状态")

    state = wait_v03(
        client,
        lambda s: not v03_action_entry(s, "recognition")["busy"]
        and s["fieldsEditable"]
        and s["promo"]["status"] == "AI 初稿"
        and not s["notices"]["promo"]["hidden"]
        and s["notices"]["promo"]["title"] == "宣传初稿已生成"
        and s["data"]["savePill"] == "已保存",
        "产品识别与宣传初稿完成",
        timeout=180.0,
    )

    recognition_action = v03_action_entry(state, "recognition")
    require(not recognition_action["busy"] and recognition_action["subtitle"] == "识图 · 填字段 · 写初稿", "识别结束后恢复按钮状态")
    require(state["promo"]["filledCount"] == 4, "识别后四个宣传字段全部填入")
    require(state["promo"]["notice"]["tone"] == "success", "宣传初稿生成成功提示可见")
    require(state["statuses"]["recognition"] in {"待人工确认", "待补全", "待确认"}, "识别后产品信息进入待确认流程")
    require(not state["notices"]["recognition"]["hidden"], "识别后显示产品信息状态提示")
    require(state["notices"]["recognition"]["tone"] != "error", "产品识别没有报错")
    require(not state["confirm"]["disabled"] and state["confirm"]["text"] == "确认产品信息", "识别后可继续确认产品信息")
    require(state["data"]["items"]["original"]["status"] == "已保存", "数据面板显示原始识别结果已保存")
    require(state["data"]["items"]["current"]["status"] == "已保存", "数据面板显示当前资料已保存")
    require(state["data"]["items"]["unified"]["status"] == "未生成", "识别后尚未生成统一产品数据")

    profile = wait_server_profile(
        app_url,
        lambda p: p.get("originalRecognition") is not None
        and p.get("promoDraft") is not None
        and p.get("confirmedProduct") is None
        and p["promoOwnership"] == "auto",
        "识别结果与宣传初稿写入产品资料",
    )
    validate_profile_shape(profile, "识别后的产品资料")

    original = profile["originalRecognition"]
    current = profile["currentProduct"]
    promo = profile["currentPromo"]
    require(original.get("fields") and set(original["fields"].keys()) == set(PRODUCT_KEYS), "原始识别结果包含六个产品字段")
    require(original.get("imageId") == profile["image"]["id"], "原始识别结果关联当前图片")
    require(original.get("recognizedAt"), "原始识别结果记录识别时间")
    require(original.get("meta", {}).get("provider") and original.get("meta", {}).get("model"), "原始识别结果记录模型信息")
    require(original["fields"] == current, "识别后原始结果与当前产品资料一致")

    for key in PROMO_KEYS:
        require(promo[key].strip() != "", f"宣传初稿字段 {key} 非空")
    require(profile["promoDraft"]["fields"] == promo, "宣传初稿记录与当前宣传内容一致")
    require(profile["promoDraft"]["generatedAt"], "宣传初稿记录生成时间")
    require(profile["promoDraft"]["meta"].get("provider") and profile["promoDraft"]["meta"].get("model"), "宣传初稿记录模型信息")
    require(profile["confirmedProduct"] is None and profile["unified"] is None, "识别后尚未确认产品信息")

    for key in PRODUCT_KEYS:
        field_id = PRODUCT_FIELD_META[key][0]
        require(state["fields"][field_id] == current[key]["value"], f"识别结果已回填界面：{PRODUCT_FIELD_META[key][1]}")
        require(state["fieldFlags"][key] is current[key]["needsReview"], f"需确认标记与识别结果一致：{key}")

    for key in PROMO_KEYS:
        field_id = {"title": "promo-title", "slogan": "promo-slogan", "audience": "promo-audience", "extra": "promo-extra"}[key]
        require(state["fields"][field_id] == promo[key], f"宣传初稿已填入界面：{key}")

    log = state["fetchLog"]
    recognition_logs = [entry for entry in log if entry.get("kind") == "recognize"]
    require(
        recognition_logs and any(entry.get("status") == 200 and (entry.get("body") or {}).get("ok") is True for entry in recognition_logs),
        "浏览器记录了成功的识别请求",
    )
    require(not state["testIssues"], "识别完成后没有页面错误")

    dismiss_toast_if_visible(client)
    scroll_to_selector(client, "#productForm")
    capture_screenshot(client, artifacts / "v03-03-recognized-product-1440.png")
    scroll_to_selector(client, "#promo-content")
    capture_screenshot(client, artifacts / "v03-04-recognized-promo-1440.png")
    scroll_to_selector(client, "#product-data")
    capture_screenshot(client, artifacts / "v03-05-recognized-data-1440.png")
    return profile


def test_review_and_confirmation(client: CdpClient, artifacts: Path, app_url: str, recognized: dict) -> dict:
    section("4. 人工确认、确认校验与数据分层")
    profile = get_profile(app_url)
    require(profile["confirmedProduct"] is None and profile["image"] is not None, "人工确认前尚未确认且图片存在")
    original_before = copy.deepcopy(profile["originalRecognition"])

    controlled_product = {
        "name": {"value": "", "needsReview": True},
        "category": {"value": "陶瓷茶具", "needsReview": True},
        "appearance": {"value": "白瓷胎体，敞口深腹，圈足，外壁绘青花缠枝莲纹", "needsReview": False},
        "colors": {"value": "青花蓝、釉白", "needsReview": False},
        "culture": {"value": "缠枝莲纹", "needsReview": False},
        "sellingPoints": {"value": "釉面温润，适合日常品茗与礼赠", "needsReview": False},
    }
    payload = {
        "originalRecognition": profile["originalRecognition"],
        "currentProduct": controlled_product,
        "currentPromo": profile["currentPromo"],
        "promoDraft": profile["promoDraft"],
        "promoOwnership": profile["promoOwnership"],
        "confirmedProduct": None,
    }
    status_code, saved = api_json(app_url, "PUT", "/api/product-profile", payload)
    require(status_code == 200 and saved and saved.get("ok") is True, "调试验收状态：写入受控产品信息")
    updated = saved["profile"]
    require(updated["confirmedProduct"] is None and updated["currentProduct"] == controlled_product, "受控状态含两个待确认字段")
    require(updated["originalRecognition"] == original_before, "写入当前资料不改变原始识别结果")

    reload_page(client, app_url)
    state = wait_v03(
        client,
        lambda s: s["fieldsEditable"]
        and s["image"]["status"] == "已上传"
        and s["data"]["savePill"] == "已保存"
        and s["fieldFlags"]["name"] is True
        and s["fieldFlags"]["category"] is True
        and not v03_action_entry(s, "recognition")["busy"],
        "从本机恢复受控产品状态",
        timeout=25.0,
    )

    require(state["fields"]["product-name"] == "", "空名称等待用户补充")
    require(state["fields"]["product-category"] == "陶瓷茶具", "当前产品字段从本机恢复")
    require(state["fieldFlags"] == {
        "name": True,
        "category": True,
        "appearance": False,
        "colors": False,
        "culture": False,
        "sellingPoints": False,
    }, "需确认标记从本机恢复")
    require(state["needsReviewFieldCount"] == 2, "两个字段显示需确认高亮")
    require(state["statuses"]["recognition"] == "待人工确认", "恢复后进入待人工确认状态")
    require("需确认" in state["notices"]["recognition"]["text"], "提示说明需确认字段数量")
    require(state["data"]["items"]["original"]["status"] == "已保存", "恢复后原始识别结果仍已保存")
    require(state["data"]["items"]["current"]["status"] == "已保存", "恢复后当前资料仍已保存")
    require(state["promo"]["status"] == "AI 初稿", "恢复后宣传初稿状态正确")
    require(state["promo"]["notice"]["hidden"] is True, "恢复后没有遗留初稿提示")

    e2e_click(client, "#confirmProductButton")
    state = wait_v03(
        client,
        lambda s: not s["notices"]["recognition"]["hidden"]
        and s["notices"]["recognition"]["title"] == "还有 2 项产品信息待处理",
        "确认按钮阻止未完成信息",
        timeout=5.0,
    )
    require("产品名称（未填写）" in state["notices"]["recognition"]["text"], "校验提示列出未填写字段")
    require("产品类别（需确认）" in state["notices"]["recognition"]["text"], "校验提示列出需确认字段")
    require(state["fieldFlags"]["name"] and state["fieldFlags"]["category"], "校验失败不消除需确认标记")
    require(not state["confirm"]["disabled"], "校验失败后确认按钮仍可重试")
    require(client.evaluate("document.activeElement?.id || ''") == "product-name", "校验失败后聚焦第一个待处理字段")
    require(get_profile(app_url)["confirmedProduct"] is None, "校验失败不写入已确认产品信息")
    dismiss_toast_if_visible(client)

    e2e_click(client, '[data-review-flag="name"]')
    state = wait_v03(
        client,
        lambda s: s["notices"]["recognition"]["title"] == '请先填写“产品名称”' and s["fieldFlags"]["name"] is True,
        "空字段不能点击需确认消除",
        timeout=5.0,
    )
    require(client.evaluate("document.activeElement?.id || ''") == "product-name", "空字段确认后聚焦输入框")
    require("不能仅凭点击确认" in state["notices"]["recognition"]["text"], "空字段提示说明不能直接确认")
    dismiss_toast_if_visible(client)

    e2e_click(client, '[data-review-flag="category"]')
    state = wait_v03(
        client,
        lambda s: s["fieldFlags"]["category"] is False and s["fieldFlags"]["name"] is True,
        "非空字段可人工确认",
        timeout=8.0,
    )
    require("识别完成，部分字段需确认" in state["notices"]["recognition"]["title"], "接受一个字段后仍提示剩余待确认字段")
    wait_server_profile(
        app_url,
        lambda p: p["currentProduct"]["category"]["needsReview"] is False
        and p["currentProduct"]["name"]["needsReview"] is True,
        "人工确认结果保存到当前产品资料",
    )

    require(state["fields"]["product-category"] == "陶瓷茶具", "确认当前值后字段内容不变")
    type_into(client, "#product-name", "青花缠枝莲纹品茗杯", "产品名称")
    state = wait_v03(
        client,
        lambda s: s["fieldFlags"]["name"] is False
        and s["statuses"]["recognition"] == "待确认"
        and not s["confirm"]["disabled"],
        "必填名称填写后进入待确认",
        timeout=8.0,
    )
    require(state["data"]["items"]["confirmed"]["status"] == "待确认", "数据面板提示产品信息待确认")
    wait_server_profile(
        app_url,
        lambda p: p["currentProduct"]["name"]["value"] == "青花缠枝莲纹品茗杯"
        and p["currentProduct"]["name"]["needsReview"] is False
        and p["confirmedProduct"] is None,
        "用户修改实时更新当前产品资料",
    )

    e2e_click(client, "#confirmProductButton")
    state = wait_v03(
        client,
        lambda s: s["statuses"]["recognition"] == "已确认"
        and s["data"]["savePill"] == "已保存"
        and s["confirm"]["disabled"]
        and s["confirm"]["text"] == "产品信息已确认",
        "产品信息确认完成",
        timeout=20.0,
    )
    require(all(not visible for visible in state["fieldFlags"].values()), "确认后不再显示需确认标记")
    require(state["needsReviewFieldCount"] == 0, "确认后清除需确认高亮")
    require(state["data"]["items"]["confirmed"]["status"] == "已确认", "数据面板显示已确认")
    require(state["data"]["items"]["unified"]["status"] == "已生成", "数据面板显示统一数据已生成")
    require(state["notices"]["recognition"]["tone"] == "success", "确认成功提示可见")

    confirmed_profile = wait_server_profile(
        app_url,
        lambda p: p.get("confirmedProduct") is not None and p.get("unified") is not None,
        "确认数据与统一数据写入",
    )
    validate_profile_shape(confirmed_profile, "确认后的产品资料")
    confirmed = confirmed_profile["confirmedProduct"]
    unified = confirmed_profile["unified"]
    require(confirmed_profile["originalRecognition"] == original_before, "确认后原始识别结果保持原样")
    require(confirmed["imageId"] == confirmed_profile["image"]["id"], "确认数据关联当前图片")
    require(all(not item["needsReview"] and item["value"].strip() for item in confirmed["fields"].values()), "确认后的六个字段均非空且无需确认")
    require(confirmed["fields"] == confirmed_profile["currentProduct"], "确认快照与当前产品资料一致")
    require(
        unified["product"] == {key: confirmed["fields"][key]["value"] for key in PRODUCT_KEYS},
        "统一数据的 product 与确认快照一致",
    )
    require(unified["promo"] == confirmed_profile["currentPromo"], "统一数据的 promo 与当前宣传内容一致")
    require(unified["image"]["id"] == confirmed_profile["image"]["id"], "统一数据关联当前图片")
    require(
        unified["source"]["confirmedAt"] == confirmed["confirmedAt"]
        and unified["source"]["recognition"]["provider"] == original_before["meta"].get("provider")
        and unified["source"]["recognition"]["model"] == original_before["meta"].get("model"),
        "统一数据记录来源与确认时间",
    )

    e2e_click(client, "#dataPreviewDetails summary")
    time.sleep(0.15)
    preview = json.loads(client.evaluate("document.getElementById('productDataPreview').textContent"))
    require(
        {"image", "originalRecognition", "currentProduct", "currentPromo", "confirmedProduct", "unified"} <= set(preview),
        "数据快照包含原始、当前、确认与统一数据",
    )
    require(preview["originalRecognition"] == original_before, "数据快照保留原始识别结果")
    require(preview["confirmedProduct"]["fields"]["name"]["value"] == "青花缠枝莲纹品茗杯", "数据快照包含确认后的产品名称")

    conflict_current = copy.deepcopy(confirmed_profile["currentProduct"])
    conflict_current["colors"]["value"] = "不应直接写入"
    conflict_payload = {
        "originalRecognition": confirmed_profile["originalRecognition"],
        "currentProduct": conflict_current,
        "currentPromo": confirmed_profile["currentPromo"],
        "promoDraft": confirmed_profile["promoDraft"],
        "promoOwnership": confirmed_profile["promoOwnership"],
        "confirmedProduct": confirmed_profile["confirmedProduct"],
    }
    status_code, conflict_response = api_json(app_url, "PUT", "/api/product-profile", conflict_payload)
    require(
        status_code == 409 and (conflict_response or {}).get("error", {}).get("code") == "PROFILE_CONFLICT",
        "服务端拒绝未清除确认信息的冲突修改",
    )
    still_confirmed = get_profile(app_url)
    require(still_confirmed["confirmedProduct"] is not None, "冲突请求不会破坏已确认数据")
    require(still_confirmed["currentProduct"]["colors"]["value"] != "不应直接写入", "冲突请求不会改变当前产品资料")

    dismiss_toast_if_visible(client)
    capture_screenshot(client, artifacts / "v03-06-confirmed-product-1440.png")
    scroll_to_selector(client, "#product-data")
    capture_screenshot(client, artifacts / "v03-07-confirmed-data-1440.png")

    type_into(client, "#product-colors", "白色、青花蓝", "主要颜色")
    state = wait_v03(
        client,
        lambda s: s["statuses"]["recognition"] == "待重新确认"
        and s["notices"]["recognition"]["title"] == "确认已失效"
        and not s["confirm"]["disabled"]
        and s["data"]["items"]["unified"]["status"] == "未生成",
        "产品修改使确认失效",
        timeout=8.0,
    )
    require(state["data"]["items"]["confirmed"]["status"] == "待重新确认", "修改产品字段后确认状态失效")
    require(state["fields"]["product-colors"] == "白色、青花蓝", "产品字段修改即时生效")
    wait_server_profile(
        app_url,
        lambda p: p["currentProduct"]["colors"]["value"] == "白色、青花蓝"
        and p["confirmedProduct"] is None
        and p["unified"] is None,
        "确认失效同步到本机资料",
    )

    e2e_click(client, "#confirmProductButton")
    state = wait_v03(
        client,
        lambda s: s["statuses"]["recognition"] == "已确认" and s["data"]["savePill"] == "已保存",
        "修改后重新确认",
        timeout=20.0,
    )
    reconfirmed = wait_server_profile(
        app_url,
        lambda p: p.get("confirmedProduct") is not None
        and p.get("unified") is not None
        and p["unified"]["product"]["colors"] == "白色、青花蓝",
        "重新确认后的统一数据",
    )
    require(reconfirmed["originalRecognition"] == original_before, "重新确认后原始识别结果仍不变")
    require(reconfirmed["unified"]["product"]["colors"] == "白色、青花蓝", "重新确认后的统一数据包含最新产品修改")
    require(state["data"]["items"]["confirmed"]["status"] == "已确认", "重新确认后数据面板显示已确认")

    dismiss_toast_if_visible(client)
    extra_text = "适合茶席与礼赠场景，传播语气清雅克制。"
    type_into(client, "#promo-extra", extra_text, "其他宣传补充信息")
    state = wait_v03(
        client,
        lambda s: s["statuses"]["recognition"] == "已确认"
        and s["promo"]["status"] == "已手动修改"
        and s["confirm"]["disabled"]
        and s["data"]["savePill"] == "已保存",
        "修改宣传内容不使产品确认失效",
        timeout=10.0,
    )
    require(state["data"]["items"]["confirmed"]["status"] == "已确认", "修改宣传内容后确认保持有效")
    require(state["data"]["items"]["unified"]["status"] == "已生成", "修改宣传内容后统一数据继续存在")
    unified_profile = wait_server_profile(
        app_url,
        lambda p: p["currentPromo"]["extra"] == extra_text
        and p.get("confirmedProduct") is not None
        and (p.get("unified") or {}).get("promo", {}).get("extra") == extra_text
        and p["promoOwnership"] == "user",
        "宣传修改同步到统一数据",
    )
    require(unified_profile["unified"]["product"] == reconfirmed["unified"]["product"], "宣传修改不改变统一数据中的产品信息")
    require(unified_profile["confirmedProduct"] is not None, "宣传修改不破坏确认快照")
    require(unified_profile["promoOwnership"] == "user", "手动编辑宣传字段记录为用户所有")

    scroll_to_selector(client, "#promo-content")
    capture_screenshot(client, artifacts / "v03-08-promo-edited-1440.png")
    return unified_profile


def test_persistence_and_promo_generation(client: CdpClient, artifacts: Path, app_url: str) -> dict:
    section("5. 刷新恢复与重新生成宣传初稿")
    before = get_profile(app_url)
    require(before["confirmedProduct"] is not None, "刷新前产品信息已确认")

    reload_page(client, app_url)
    state = wait_v03(
        client,
        lambda s: s["fieldsEditable"]
        and s["image"]["status"] == "已上传"
        and s["data"]["savePill"] == "已保存"
        and s["statuses"]["recognition"] == "已确认"
        and s["data"]["items"]["unified"]["status"] == "已生成"
        and s["fields"]["product-name"] == "青花缠枝莲纹品茗杯"
        and s["fields"]["promo-extra"] == "适合茶席与礼赠场景，传播语气清雅克制。",
        "刷新后恢复确认数据与宣传内容",
        timeout=25.0,
    )
    require(state["fieldFlags"] == {
        "name": False,
        "category": False,
        "appearance": False,
        "colors": False,
        "culture": False,
        "sellingPoints": False,
    }, "刷新后不显示需确认标记")
    require(state["confirm"]["disabled"] and state["confirm"]["text"] == "产品信息已确认", "刷新后保持已确认状态")
    require(state["promo"]["status"] == "已手动修改", "刷新后宣传内容仍标记为已手动修改")
    require(state["data"]["items"]["original"]["status"] == "已保存", "刷新后原始识别结果仍保存")
    require(state["data"]["items"]["current"]["status"] == "已保存", "刷新后当前资料仍保存")
    require(state["data"]["items"]["confirmed"]["status"] == "已确认", "刷新后已确认产品信息仍存在")
    require(state["data"]["items"]["unified"]["status"] == "已生成", "刷新后统一数据仍存在")
    require(state["image"]["naturalWidth"] == 790 and state["data"]["retryHidden"] is True, "刷新后图片预览恢复且无保存重试提示")
    require(not state["testIssues"], "刷新后没有页面错误")

    capture_full_page(client, artifacts / "v03-09-restored-full-1440.png", 1440)

    e2e_click(client, "#generatePromoButton")
    busy_state = wait_v03(
        client,
        lambda s: s["promo"]["status"] == "生成中…" and not s["fieldsEditable"],
        "重新生成宣传初稿忙碌状态",
        timeout=6.0,
    )
    require(busy_state["confirm"]["disabled"], "生成宣传初稿时保持产品确认状态")

    state = wait_v03(
        client,
        lambda s: s["fieldsEditable"]
        and s["promo"]["status"] == "AI 初稿"
        and s["promo"]["notice"]["title"] == "宣传初稿已生成"
        and s["promo"]["filledCount"] == 4
        and s["data"]["savePill"] == "已保存"
        and s["statuses"]["recognition"] == "已确认",
        "重新生成宣传初稿完成",
        timeout=180.0,
    )
    require(state["confirm"]["disabled"] and state["confirm"]["text"] == "产品信息已确认", "重新生成宣传初稿不使产品确认失效")
    require(state["data"]["items"]["unified"]["status"] == "已生成", "重新生成宣传初稿后统一数据仍存在")
    require(state["promo"]["notice"]["tone"] == "success", "重新生成成功提示可见")

    generated = wait_server_profile(
        app_url,
        lambda p: p["promoOwnership"] == "auto"
        and p.get("promoDraft") is not None
        and p.get("confirmedProduct") is not None
        and (p.get("unified") or {}).get("promo") == p.get("currentPromo"),
        "重新生成的宣传初稿同步到统一数据",
    )
    require(generated["promoDraft"]["fields"] == generated["currentPromo"], "新宣传初稿与当前宣传字段一致")
    require(generated["promoDraft"]["meta"].get("provider") and generated["promoDraft"]["meta"].get("model"), "新宣传初稿记录模型信息")
    require(
        all(generated["currentPromo"][key].strip() for key in PROMO_KEYS),
        "新宣传初稿四个字段均非空",
    )
    require(generated["unified"]["product"] == before["unified"]["product"], "重新生成宣传初稿不改变确认产品信息")
    require(generated["originalRecognition"] == before["originalRecognition"], "重新生成宣传初稿不改变原始识别结果")

    dismiss_toast_if_visible(client)
    scroll_to_selector(client, "#promo-content")
    capture_screenshot(client, artifacts / "v03-10-promo-regenerated-1440.png")
    return generated


def test_image_change(client: CdpClient, artifacts: Path, app_url: str) -> None:
    section("6. 更换与移除图片的状态重置")
    before = get_profile(app_url)
    require(before["confirmedProduct"] is not None and before["originalRecognition"] is not None, "更换图片前存在识别与确认数据")
    previous_product = copy.deepcopy(before["currentProduct"])
    previous_promo = copy.deepcopy(before["currentPromo"])

    set_file_input(client, FIXTURE_IMAGE)
    state = wait_v03(
        client,
        lambda s: s["image"]["status"] == "已上传"
        and FIXTURE_IMAGE.name in s["image"]["name"]
        and s["data"]["savePill"] == "已保存"
        and not any(action["busy"] for action in s["actions"]),
        "更换图片后保存完成",
        timeout=30.0,
    )
    state = wait_v03(
        client,
        lambda s: s["fieldsEditable"]
        and s["data"]["savePill"] == "已保存"
        and s["statuses"]["recognition"] == "未识别"
        and s["fieldFlags"]["name"] is False
        and s["fieldFlags"]["category"] is False,
        "更换图片后的重置状态",
        timeout=15.0,
    )

    after_upload = wait_server_profile(
        app_url,
        lambda p: p.get("image") is not None
        and p["image"].get("name") == FIXTURE_IMAGE.name
        and p.get("originalRecognition") is None
        and p.get("confirmedProduct") is None
        and p.get("unified") is None
        and p.get("promoDraft") is None,
        "更换图片清除旧识别与确认",
    )
    require(after_upload["currentProduct"] == previous_product, "更换图片保留当前产品信息并清除需确认标记")
    require(after_upload["currentPromo"] == previous_promo, "更换图片保留宣传内容")
    require(after_upload["promoOwnership"] == "auto", "更换图片保留宣传内容所有权状态")
    require(all(not item["needsReview"] for item in after_upload["currentProduct"].values()), "更换图片后需确认标记全部清除")
    require(state["data"]["items"]["original"]["status"] == "尚未生成", "更换图片后原始识别结果清空")
    require(state["data"]["items"]["confirmed"]["status"] == "待确认", "更换图片后确认失效")
    require(state["data"]["items"]["unified"]["status"] == "未生成", "更换图片后统一数据清空")
    require(state["statuses"]["promo"] == "待更新", "更换图片后宣传初稿标记为待更新")
    require(state["notices"]["recognition"]["title"] == "图片已更换", "更换图片有明确提示")
    require(state["notices"]["recognition"]["tone"] == "info", "更换图片提示为信息提示")
    require(not state["confirm"]["disabled"], "更换图片后需要重新确认")
    require(state["promo"]["filledCount"] == 4, "更换图片后宣传字段仍保留")

    fixture_bytes = FIXTURE_IMAGE.read_bytes()
    status_code, image_bytes = request_status(app_url + "api/product-profile/image")
    require(status_code == 200 and image_bytes == fixture_bytes, "更换后的图片持久化到本机")

    e2e_click(client, "#removeImageButton")
    state = wait_v03(
        client,
        lambda s: s["image"]["status"] == "未上传"
        and not s["image"]["dropzoneHidden"]
        and s["data"]["savePill"] == "已保存"
        and s["notices"]["recognition"]["title"] == "图片已移除"
        and s["fieldsEditable"] is True,
        "移除图片后的重置状态",
        timeout=20.0,
    )

    after_remove = wait_server_profile(
        app_url,
        lambda p: p.get("image") is None
        and p.get("originalRecognition") is None
        and p.get("confirmedProduct") is None
        and p.get("unified") is None
        and p.get("promoDraft") is None,
        "移除图片清除识别与确认",
    )
    require(
        after_remove["currentProduct"] == {
            key: {"value": previous_product[key]["value"], "needsReview": False}
            for key in PRODUCT_KEYS
        },
        "移除图片保留当前产品信息",
    )
    require(after_remove["currentPromo"] == previous_promo, "移除图片保留宣传内容")
    require(state["data"]["items"]["original"]["status"] == "尚未生成", "移除图片后原始识别结果清空")
    require(state["data"]["items"]["confirmed"]["status"] == "待确认", "移除图片后确认失效")
    require(state["data"]["items"]["unified"]["status"] == "未生成", "移除图片后统一数据清空")
    require(state["statuses"]["promo"] == "待更新", "移除图片后宣传初稿标记为待更新")
    require(state["notices"]["recognition"]["tone"] == "info", "移除图片提示为信息提示")
    require(state["image"]["name"] == "" and state["image"]["errorHidden"], "移除图片后预览与错误提示清空")
    require(not state["confirm"]["disabled"], "移除图片后仍可继续确认保留的产品信息")

    status_code, _ = request_status(app_url + "api/product-profile/image")
    require(status_code == 404, "移除图片后图片接口返回 404")


def test_poster_and_video_guards(client: CdpClient, artifacts: Path) -> None:
    section("7. 海报前置保护与视频入口保护")

    e2e_click(client, '[data-action="poster"]')
    state = wait_v03(
        client,
        lambda s: not s["notices"]["poster"]["hidden"]
        and s["notices"]["poster"]["title"] == "暂时无法生成海报底图"
        and s["toast"]
        and s["toast"]["title"] == "暂时无法生成海报底图"
        and not v03_action_entry(s, "poster")["busy"],
        "缺少确认产品时点击海报入口被阻止",
        timeout=5.0,
    )
    require(
        state["notices"]["poster"]["text"].startswith("请先完成并确认产品信息"),
        "海报入口说明必须先确认产品信息",
    )
    require(state["statuses"]["poster"] == "尚未生成", "被阻止时海报状态保持尚未生成")
    require(state["posterCount"] == 3, "海报保持三种风格卡片")
    require(state["generatedMediaCount"] == 0, "被阻止时没有生成任何海报媒体")
    require(
        state["downloads"] and all(button["disabled"] for button in state["downloads"]),
        "被阻止后下载按钮保持禁用",
    )
    dismiss_toast_if_visible(client)

    state = v03_snapshot(client)
    require(
        state["statuses"]["video"] == "待选素材"
        and v03_action_entry(state, "video")["badge"] == "待选素材"
        and v03_action_entry(state, "video")["disabled"] is True,
        "未选择视频素材时视频入口禁用并保持待选素材",
    )
    require(
        all(source["disabled"] for source in state["videoSources"]),
        "缺少海报底图时选作视频素材按钮全部禁用",
    )
    require(
        state["videoControls"]["promptDisabled"] is True
        and state["videoControls"]["generateDisabled"] is True
        and state["videoControls"]["downloadDisabled"] is True
        and state["videoControls"]["referenceHidden"] is True,
        "视频提示词、生成和下载入口保持禁用且没有参考首帧",
    )
    require(
        state["notices"]["video"]["hidden"] is True,
        "没有视频素材选择时不会误报视频生成状态",
    )
    require(
        state["posterCount"] == 3 and state["generatedMediaCount"] == 0,
        "视频入口保护不会伪造海报或视频媒体",
    )
    require(
        state["downloads"] and all(button["disabled"] for button in state["downloads"]),
        "无素材时下载按钮保持禁用",
    )
    require(
        not state["video"]["src"]
        and not state["video"]["currentSrc"]
        and state["video"]["placeholderHidden"] is False,
        "视频区域没有伪造的视频源且保留空播放位",
    )
    dismiss_toast_if_visible(client)

    scroll_to_selector(client, "#results")
    capture_screenshot(client, artifacts / "v06-poster-guard-video-precondition-1440.png")


def test_responsive_layout(client: CdpClient, artifacts: Path) -> None:
    section("8. 多视口布局")
    client.evaluate("document.getElementById('dataPreviewDetails').open = false;")

    for width, height in DESKTOP_VIEWPORTS + EXTRA_VIEWPORTS:
        set_viewport(client, width, height)
        time.sleep(0.25)
        report = layout_report(client)
        require(report["documentOverflow"] is False, f"{width}px 视口没有页面横向溢出")
        require(not report["offenders"], f"{width}px 视口没有越界元素")
        require(all(action["fits"] for action in report["actions"]), f"{width}px 视口操作按钮全部可见")
        require(report["pageTitleVisible"], f"{width}px 视口页面正常渲染")

    set_viewport(client, 1440, 1000)
    require(client.evaluate("getComputedStyle(document.querySelector('.data-grid')).gridTemplateColumns.split(' ').length") == 4, "桌面端数据管理为四列")
    set_viewport(client, 768, 1024)
    require(client.evaluate("getComputedStyle(document.querySelector('.data-grid')).gridTemplateColumns.split(' ').length") == 2, "平板端数据管理为两列")
    set_viewport(client, 390, 844)
    require(client.evaluate("getComputedStyle(document.querySelector('.data-grid')).gridTemplateColumns.split(' ').length") == 1, "手机端数据管理为单列")
    set_viewport(client, 1440, 1000)

    capture_full_page(client, artifacts / "v03-12-responsive-390.png", 390)
    scroll_to_selector(client, "#product-data")
    capture_screenshot(client, artifacts / "v03-13-layout-1440.png")


def test_runtime_health(client: CdpClient, app_url: str) -> None:
    section("9. 页面运行健康")
    issues = client.evaluate("window.__testIssues || []")
    require(not issues, "整个验收过程没有页面脚本、资源或 CSP 错误")
    fetch_log = client.evaluate("window.__testFetchLog || []")
    require(all(entry.get("status", 0) < 400 for entry in fetch_log), "页面记录的接口请求均成功")
    status_code, _ = request_status(app_url + "api/product-profile/image")
    require(status_code == 404, "移除图片后刷新健康检查仍无图片")
    require(client.evaluate("document.title") == APP_TITLE, "页面标题保持正确")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AI创意坊 v0.6 浏览器端验收（含真实图片识别、数据持久化、海报与视频入口检查）")
    parser.add_argument("--url", default="http://127.0.0.1:8000/", help="工作台访问地址")
    parser.add_argument(
        "--debug-port",
        type=int,
        default=None,
        help="连接已启动的无头 Edge 调试端口；不传则脚本自行启动 Edge",
    )
    parser.add_argument("--edge-path", default=None, help="msedge.exe 的完整路径")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    args = parse_args(argv)
    app_url = args.url.rstrip("/") + "/"
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    preflight_ok = False

    try:
        test_service_preflight(app_url)
        preflight_ok = True
    except CheckFailure as error:
        print(f"\n服务预检未通过：{error}", flush=True)
        print("请确认工作台已启动（python server.py），且 DSH 与“AI创意坊识别桥接”插件正在运行。", file=sys.stderr, flush=True)
        return 2

    launched_process: subprocess.Popen | None = None
    profile_dir: Path | None = None
    debug_port = args.debug_port
    target: dict | None = None
    client: CdpClient | None = None

    try:
        if debug_port is None:
            edge_path = find_edge(args.edge_path)

            if not edge_path:
                print("找不到 Microsoft Edge，请通过 --edge-path 指定 msedge.exe。", file=sys.stderr)
                return 2

            debug_port = free_port()
            profile_dir = ROOT / "tests" / f".edge-profile-e2e-{os.getpid()}"
            shutil.rmtree(profile_dir, ignore_errors=True)
            launched_process = subprocess.Popen(
                [
                    edge_path,
                    "--headless=new",
                    f"--remote-debugging-port={debug_port}",
                    f"--user-data-dir={profile_dir}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-gpu",
                    "--hide-scrollbars",
                    "--remote-allow-origins=*",
                    "--window-size=1440,1000",
                    "--force-device-scale-factor=1",
                    "about:blank",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        version = wait_for_debug_port(debug_port, launched_process)
        print(f"浏览器：{version.get('Browser', '未知')}，调试端口 {debug_port}", flush=True)
        print(f"工作台：{app_url}", flush=True)

        target = create_target(debug_port, "about:blank")
        client = CdpClient(target["webSocketDebuggerUrl"])

        client.call("Page.enable")
        client.call("Runtime.enable")
        client.call("DOM.enable")
        client.call("Page.addScriptToEvaluateOnNewDocument", {"source": INIT_SCRIPT})
        set_viewport(client, 1440, 1000)
        client.call("Page.navigate", {"url": app_url})

        wait_for_document_ready(client)
        wait_state(
            client,
            lambda s: s["readyState"] == "complete" and s["title"] == APP_TITLE,
            "页面导航与脚本初始化",
            timeout=15.0,
        )
        bring_to_front(client)

        test_initial_state(client, ARTIFACTS_DIR)
        test_upload_real_image(client, ARTIFACTS_DIR, app_url)
        recognized = test_real_recognition(client, ARTIFACTS_DIR, app_url)
        test_review_and_confirmation(client, ARTIFACTS_DIR, app_url, recognized)
        test_persistence_and_promo_generation(client, ARTIFACTS_DIR, app_url)
        test_image_change(client, ARTIFACTS_DIR, app_url)
        test_poster_and_video_guards(client, ARTIFACTS_DIR)
        test_responsive_layout(client, ARTIFACTS_DIR)
        test_runtime_health(client, app_url)

        print("\n全部验收项通过。", flush=True)
        print(f"截图已保存到：{ARTIFACTS_DIR}", flush=True)
        return 0

    except CheckFailure as error:
        print(f"\n验收失败：{error}", flush=True)
        if client is not None:
            try:
                failure_path = ARTIFACTS_DIR / "failure.png"
                capture_screenshot(client, failure_path)
                state = snapshot(client)
                print(f"失败时状态：{json.dumps(state, ensure_ascii=False)[:2500]}", file=sys.stderr, flush=True)
                issues = client.evaluate("window.__testIssues || []")
                if issues:
                    print(f"页面问题：{issues}", file=sys.stderr, flush=True)
                fetch_log = client.evaluate("window.__testFetchLog")
                print(f"浏览器请求记录：{json.dumps(fetch_log, ensure_ascii=False)[:2500]}", file=sys.stderr, flush=True)
            except Exception:  # noqa: BLE001 - 失败诊断不覆盖原始错误
                pass
        return 1
    except Exception as error:  # noqa: BLE001
        print(f"\n验收执行出错：{type(error).__name__}: {error}", file=sys.stderr, flush=True)
        if client is not None:
            try:
                capture_screenshot(client, ARTIFACTS_DIR / "failure.png")
            except Exception:  # noqa: BLE001
                pass
        return 1
    finally:
        if client is not None:
            client.close()
        if debug_port is not None and target is not None:
            close_target(debug_port, target.get("id", ""))
        if launched_process is not None:
            launched_process.terminate()
            try:
                launched_process.wait(timeout=5)
            except Exception:  # noqa: BLE001
                launched_process.kill()
        if profile_dir is not None:
            shutil.rmtree(profile_dir, ignore_errors=True)
        if preflight_ok:
            try:
                status_code, payload = api_json(app_url, "DELETE", "/api/product-profile")
                if status_code == 200 and payload and payload.get("ok") is True:
                    print("测试结束后已清空本机产品资料。", flush=True)
                status_code, payload = api_json(app_url, "DELETE", "/api/posters")
                if status_code == 200 and payload and payload.get("ok") is True:
                    print("测试结束后已清空本机海报记录。", flush=True)
                status_code, payload = api_json(app_url, "DELETE", "/api/video")
                if status_code == 200 and payload and payload.get("ok") is True:
                    print("测试结束后已清空本机视频素材与任务记录（不删除 outputs/videos 成品）。", flush=True)
            except Exception:  # noqa: BLE001 - 清理失败不覆盖验收结果
                pass


if __name__ == "__main__":
    raise SystemExit(main())
