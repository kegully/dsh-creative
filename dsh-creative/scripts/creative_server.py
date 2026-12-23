#!/usr/bin/env python3
"""AI创意坊项目级 MCP 服务器（stdio / FastMCP）。

在上一歩的 ``workbench_service`` 与 ``server`` 之上提供四项项目工具：

  - get_project(project_id)
  - render_poster(project_id, style, title)
  - submit_video(project_id, style, motion)
  - get_video_status(project_id, request_id)

安全边界：

  * project_id 只能指向 project-index.json 中已经登记的作品；
  * style 只能是 guofeng、youth 或 minimal，且必须在该项目中登记并存在；
  * 只读取项目索引登记的底图/产物，不接受调用方传入的任意文件路径；
  * render_poster 的标题不能为空，且只生成不覆盖正式海报的试排成品；
  * submit_video 在提交前通过 MCP elicitation 请求用户确认，且禁止在
    冷却期内重复提交同一项目/风格/motion 的任务；
  * 所有日志只写入 stderr（或由环境变量指定的日志文件），stdout 只用于
    MCP 协议；日志过滤器会遮蔽常见的密钥形态；
  * 启动和调试时不会自动提交任何收费视频任务。

启动：
    python creative_server.py

依赖：``requirements.txt`` 中的 mcp（本次以 1.27.0 验证，使用 FastMCP、
Context.elicit）、Pillow、fontTools，以及项目已有的 server/workbench_service。
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import anyio
from mcp.server.fastmcp import Context, FastMCP
from PIL import Image
from pydantic import BaseModel, Field

import server as _server  # 导入即完成 workbench_service 与 server 的绑定
import video_generation
import workbench_service


SCRIPT_DIR = Path(__file__).resolve().parent

if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from paths import DATA_ROOT, START_WEB_SCRIPT

# ROOT 指用户数据目录（AI-Creative\\data），成品写入其 outputs 子目录。
ROOT = DATA_ROOT

STYLE_KEYS: tuple[str, ...] = ("guofeng", "youth", "minimal")
StyleKey = Literal["guofeng", "youth", "minimal"]
STYLE_NAMES = {
    "guofeng": "国风典雅",
    "youth": "年轻潮流",
    "minimal": "极简高级",
}
PRODUCT_FIELD_KEYS = ("name", "category", "appearance", "colors", "culture", "sellingPoints")

SUBMISSIONS_FILE = ROOT / ".runtime" / "creative-server" / "submissions.json"
POSTER_ARTIFACT_ROOT = ROOT / "outputs" / "posters"
THUMBNAIL_MAX_EDGE = 360
DEFAULT_SUBMISSION_COOLDOWN_SECONDS = 120.0
SAFE_WORK_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

# 提交门闩只包住“检查 + 选材 + 提交 + 写入记录”，注册表锁单独用于短时间读写。
SUBMISSION_GATE_LOCK = threading.Lock()
REGISTRY_LOCK = threading.RLock()

LOGGER = logging.getLogger("creative_server")


class CreativeServerError(Exception):
    """可返回给 MCP 调用的结构化业务错误。"""

    def __init__(
        self,
        code: str,
        message: str,
        status: int = 400,
        *,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = int(status)
        self.extra = extra or {}


class ConfirmVideoSubmission(BaseModel):
    """真实视频提交的确认表单；必须显式选择 true 才能继续。"""

    confirm: bool = Field(
        default=False,
        description="确认将真实调用 SiliconFlow MiniMax-H3 并可能产生费用。",
    )


class _RedactSecretsFilter(logging.Filter):
    """在日志离开进程前遮蔽常见密钥形态。"""

    _BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+")
    _SK = re.compile(r"\bsk-[A-Za-z0-9_-]{6,}\b")

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
            message = self._BEARER.sub(r"\1***", message)
            message = self._SK.sub("sk-***", message)
            record.msg = message
            record.args = ()
        except Exception:  # noqa: BLE001 - 日志过滤器不能影响业务
            record.msg = "<日志消息已省略>"
            record.args = ()
        return True


def _configure_logging() -> None:
    level_name = os.environ.get("CREATIVE_SERVER_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    LOGGER.setLevel(level)
    LOGGER.propagate = False

    for handler in list(LOGGER.handlers):
        LOGGER.removeHandler(handler)
        try:
            handler.close()
        except Exception:  # noqa: BLE001
            pass

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setLevel(level)
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(_RedactSecretsFilter())
    LOGGER.addHandler(stream_handler)

    log_file = os.environ.get("CREATIVE_SERVER_LOG_FILE", "").strip()
    if log_file:
        try:
            path = Path(log_file)
            path.parent.mkdir(parents=True, exist_ok=True)
            file_handler = logging.FileHandler(path, encoding="utf-8")
            file_handler.setLevel(level)
            file_handler.setFormatter(formatter)
            file_handler.addFilter(_RedactSecretsFilter())
            LOGGER.addHandler(file_handler)
        except OSError as error:
            LOGGER.error("无法打开 CREATIVE_SERVER_LOG_FILE：%s", error)


def _utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())


def _relative_posix(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _normalize_request_id_keys(value: Any) -> Any:
    """工具返回值中统一使用 request_id，避免混入 requestId。"""

    if isinstance(value, dict):
        return {
            ("request_id" if key == "requestId" else key): _normalize_request_id_keys(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_normalize_request_id_keys(item) for item in value]
    return value


def _error_payload(error: BaseException) -> dict[str, Any]:
    if isinstance(error, CreativeServerError):
        payload: dict[str, Any] = {
            "ok": False,
            "error": {
                "code": error.code,
                "message": error.message,
                "status": error.status,
            },
        }
        payload.update(error.extra)
        return payload

    code = getattr(error, "code", None)
    message = getattr(error, "message", None)
    status = getattr(error, "status", None)

    if isinstance(code, str) and isinstance(message, str):
        return {
            "ok": False,
            "error": {
                "code": code,
                "message": message,
                "status": int(status) if isinstance(status, int) else 500,
            },
        }

    return {
        "ok": False,
        "error": {
            "code": "CREATIVE_SERVER_ERROR",
            "message": "工具执行失败，请查看服务端 stderr 日志。",
            "status": 500,
        },
    }


def _fail(tool_name: str, error: BaseException) -> dict[str, Any]:
    if isinstance(error, (CreativeServerError,)):
        LOGGER.warning("tool=%s code=%s message=%s", tool_name, error.code, error.message)
    elif getattr(error, "code", None) or isinstance(error, _server.ApiError):
        LOGGER.warning(
            "tool=%s code=%s message=%s",
            tool_name,
            getattr(error, "code", "INTERNAL_ERROR"),
            getattr(error, "message", str(error)),
        )
    else:
        LOGGER.exception("tool=%s 发生未预期的内部错误", tool_name)
    return _error_payload(error)


def _read_project_index() -> dict[str, Any]:
    try:
        index = workbench_service.read_project_index()
    except (OSError, ValueError, TypeError) as error:
        raise CreativeServerError(
            "PROJECT_INDEX_UNAVAILABLE",
            "项目索引 project-index.json 无法读取或格式无效。",
            500,
        ) from error

    if not isinstance(index, dict) or not isinstance(index.get("works"), dict):
        raise CreativeServerError(
            "PROJECT_INDEX_INVALID",
            "项目索引缺少有效的 works 清单。",
            500,
        )

    return index


def _resolve_project(project_id: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    if not isinstance(project_id, str):
        raise CreativeServerError("PROJECT_ID_REQUIRED", "project_id 必须是文本。", 400)

    requested = project_id.strip()

    if not requested:
        raise CreativeServerError("PROJECT_ID_REQUIRED", "project_id 不能为空。", 400)

    index = _read_project_index()
    works = index["works"]

    if requested in works:
        work = works[requested]
    elif requested == index.get("project"):
        if len(works) != 1:
            raise CreativeServerError(
                "PROJECT_AMBIGUOUS",
                "该项目名对应多个已登记作品，请使用 project-index.json 中 works 的具体 project_id。",
                400,
            )
        requested, work = next(iter(works.items()))
    else:
        known = "、".join(sorted(str(key) for key in works))
        suffix = f"已登记 project_id：{known}。" if known else "项目索引中没有已登记作品。"
        raise CreativeServerError(
            "PROJECT_NOT_FOUND",
            f"未找到已登记的项目：{project_id}。{suffix}",
            404,
        )

    if not isinstance(work, dict):
        raise CreativeServerError("PROJECT_INDEX_INVALID", "登记的项目记录格式无效。", 500)

    return requested, work, index


def _validate_style(style: object) -> str:
    if not isinstance(style, str) or style not in STYLE_KEYS:
        raise CreativeServerError(
            "INVALID_POSTER_STYLE",
            "style 只能是 guofeng、youth 或 minimal。",
            400,
        )
    return style


def _validate_title(title: object) -> str:
    if not isinstance(title, str):
        raise CreativeServerError("INVALID_POSTER_TITLE", "title 必须是文本。", 400)

    cleaned = title.strip()

    if not cleaned:
        raise CreativeServerError("INVALID_POSTER_TITLE", "title 不能为空。", 400)

    return cleaned


def _validate_motion(motion: object) -> str:
    if not isinstance(motion, str):
        raise CreativeServerError("INVALID_VIDEO_MOTION", "motion 必须是文本。", 400)

    return " ".join(motion.split())


def _require_safe_work_id(work_id: str) -> None:
    if not SAFE_WORK_ID_PATTERN.fullmatch(work_id):
        raise CreativeServerError(
            "PROJECT_ID_INVALID",
            "项目编号包含不支持的字符，不能用于生成项目产物目录。",
            400,
        )


def _resolve_inside(relative_value: object, allowed_root: Path, code: str) -> Path:
    if not isinstance(relative_value, str) or not relative_value.strip():
        raise CreativeServerError(code, "登记素材缺少有效的相对路径。", 409)

    relative = relative_value.strip().replace("\\", "/")

    if Path(relative).is_absolute():
        raise CreativeServerError(code, "登记素材路径必须是项目内相对路径。", 409)

    candidate = (ROOT / relative).resolve()
    root = ROOT.resolve()

    try:
        candidate.relative_to(root)
        candidate.relative_to(allowed_root.resolve())
    except ValueError:
        raise CreativeServerError(code, "登记素材路径超出了项目允许的素材目录。", 409) from None

    return candidate


def _style_state(work: dict[str, Any], style: str) -> dict[str, Any]:
    styles = work.get("styles")

    if not isinstance(styles, dict) or style not in styles:
        raise CreativeServerError(
            "PROJECT_ASSET_NOT_REGISTERED",
            f"项目未登记 {style} 风格素材。",
            404,
        )

    style_state = styles.get(style)

    if not isinstance(style_state, dict):
        raise CreativeServerError("PROJECT_INDEX_INVALID", "项目风格记录格式无效。", 500)

    return style_state


def _style_name(work: dict[str, Any], style: str) -> str:
    style_state = _style_state(work, style)
    value = style_state.get("styleName")
    return value if isinstance(value, str) and value else STYLE_NAMES[style]


def _registered_base(work: dict[str, Any], style: str) -> dict[str, Any]:
    style_state = _style_state(work, style)
    base = style_state.get("baseImage")

    if not isinstance(base, dict):
        raise CreativeServerError(
            "PROJECT_ASSET_NOT_REGISTERED",
            f"项目未登记 {style} 风格的底图素材。",
            404,
        )

    relative_path = base.get("relativePath")
    sha256 = base.get("sha256") or style_state.get("baseImageHash")

    if not isinstance(relative_path, str) or not isinstance(sha256, str) or not sha256:
        raise CreativeServerError(
            "PROJECT_ASSET_NOT_REGISTERED",
            f"项目登记的 {style} 风格底图缺少路径或哈希。",
            409,
        )

    # styleBaseMap 是索引中便于人工查看的同一份对应关系；存在时必须一致。
    style_base_map = work.get("styleBaseMap")
    if isinstance(style_base_map, dict):
        mapped = style_base_map.get(style)

        if not isinstance(mapped, dict):
            raise CreativeServerError(
                "PROJECT_ASSET_NOT_REGISTERED",
                f"项目的 styleBaseMap 未登记 {style} 风格。",
                404,
            )

        mapped_path = mapped.get("baseImage")
        mapped_sha = mapped.get("baseSha256")

        if (
            (isinstance(mapped_path, str) and mapped_path != relative_path)
            or (isinstance(mapped_sha, str) and mapped_sha != sha256)
        ):
            raise CreativeServerError(
                "PROJECT_ASSET_MISMATCH",
                "项目索引中的风格素材记录不一致，请先刷新项目索引。",
                409,
            )

    return {
        "relative_path": relative_path,
        "sha256": sha256,
        "file_name": base.get("fileName"),
        "path": _resolve_inside(relative_path, ROOT / ".runtime", "PROJECT_ASSET_INVALID"),
    }


def _assert_registered_base(work_id: str, work: dict[str, Any], style: str) -> dict[str, Any]:
    _require_safe_work_id(work_id)
    registered = _registered_base(work, style)
    path = registered["path"]

    if not path.is_file():
        raise CreativeServerError(
            "PROJECT_ASSET_MISSING",
            f"项目登记的 {style} 风格底图文件不存在。",
            409,
        )

    actual_hash = _sha256_file(path)

    if actual_hash != registered["sha256"]:
        raise CreativeServerError(
            "PROJECT_ASSET_CHANGED",
            f"项目登记的 {style} 风格底图内容与索引哈希不一致。",
            409,
        )

    try:
        runtime_base, _ = _server._poster_base_for_typeset(style)
    except _server.ApiError as error:
        if error.code in {"POSTER_TYPESET_PREREQUISITES_MISSING", "POSTER_IMAGE_NOT_FOUND"}:
            raise CreativeServerError(
                "PROJECT_ASSET_MISSING",
                "当前工作台缺少该项目登记的底图素材，无法继续。",
                409,
            ) from None
        raise

    if (
        runtime_base.get("relative_path") != registered["relative_path"]
        or runtime_base.get("sha256") != registered["sha256"]
    ):
        raise CreativeServerError(
            "PROJECT_ASSET_MISMATCH",
            "当前工作台底图与项目索引登记的素材不一致，请先刷新项目索引。",
            409,
        )

    return registered


def _normalize_product(raw: object, code: str) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise CreativeServerError(code, "产品信息格式无效。", 409)

    normalized: dict[str, str] = {}

    for key in PRODUCT_FIELD_KEYS:
        item = raw.get(key)

        if isinstance(item, dict):
            item = item.get("value")

        if not isinstance(item, str) or not item.strip():
            raise CreativeServerError(code, "产品信息不完整，无法使用该项目素材。", 409)

        normalized[key] = " ".join(item.split())

    return normalized


def _current_product() -> dict[str, str]:
    try:
        product, _digest = _server._capture_video_product()
    except _server.ApiError as error:
        raise CreativeServerError(error.status, error.code, error.message) from None

    return _normalize_product(product, "PROJECT_RUNTIME_MISMATCH")


def _assert_product_matches_project(work: dict[str, Any], current_product: dict[str, str]) -> None:
    confirmed = work.get("confirmedDraft")
    product = confirmed.get("product") if isinstance(confirmed, dict) else None
    registered_product = _normalize_product(product, "PROJECT_INDEX_INVALID")

    if registered_product != current_product:
        raise CreativeServerError(
            "PROJECT_RUNTIME_MISMATCH",
            "当前工作台产品信息与项目索引登记不一致，请先刷新项目索引后再使用该工具。",
            409,
        )


def _asset_file_status(record: object, allowed_root: Path) -> dict[str, Any]:
    if not isinstance(record, dict):
        return {"registered": False}

    relative = record.get("relativePath") or record.get("relative_path")
    expected = record.get("sha256")
    result: dict[str, Any] = {
        "registered": True,
        "relative_path": relative if isinstance(relative, str) else None,
        "expected_sha256": expected if isinstance(expected, str) else None,
        "exists": False,
        "hash_matches": False,
    }

    if not isinstance(relative, str) or not relative:
        result["error"] = "缺少登记路径"
        return result

    try:
        path = _resolve_inside(relative, allowed_root, "PROJECT_ASSET_INVALID")
    except CreativeServerError as error:
        result["error"] = error.message
        return result

    result["exists"] = path.is_file()

    if result["exists"]:
        actual = _sha256_file(path)
        result["actual_sha256"] = actual
        result["hash_matches"] = bool(
            isinstance(expected, str) and expected and actual == expected
        )

    return result


def _assets_summary(work: dict[str, Any]) -> dict[str, Any]:
    styles = work.get("styles")

    if not isinstance(styles, dict):
        return {}

    assets: dict[str, Any] = {}

    for style in STYLE_KEYS:
        style_state = styles.get(style)

        if not isinstance(style_state, dict):
            continue

        assets[style] = {
            "style": style,
            "style_name": _style_name(work, style),
            "base_image": _asset_file_status(style_state.get("baseImage"), ROOT / ".runtime"),
            "poster_image": _asset_file_status(style_state.get("posterImage"), ROOT / ".runtime"),
        }

    return assets


def _empty_submissions() -> dict[str, Any]:
    return {
        "version": 1,
        "updatedAt": None,
        "submissions": {},
    }


def _load_submissions() -> dict[str, Any]:
    if not SUBMISSIONS_FILE.is_file():
        return _empty_submissions()

    try:
        raw = json.loads(SUBMISSIONS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise CreativeServerError(
            "SUBMISSION_REGISTRY_INVALID",
            "视频提交记录无法读取或格式无效，已拒绝继续提交或查询。",
            500,
        ) from error

    if not isinstance(raw, dict) or not isinstance(raw.get("submissions"), dict):
        raise CreativeServerError(
            "SUBMISSION_REGISTRY_INVALID",
            "视频提交记录格式无效，已拒绝继续提交或查询。",
            500,
        )

    raw.setdefault("version", 1)
    raw.setdefault("updatedAt", None)
    return raw


def _write_json_atomic(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")

    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)
    except OSError as error:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise CreativeServerError(
            "SUBMISSION_REGISTRY_IO",
            "保存视频提交记录失败。",
            500,
        ) from error

    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _save_submissions(registry: dict[str, Any]) -> None:
    registry["updatedAt"] = _utc_now_iso()
    _write_json_atomic(SUBMISSIONS_FILE, registry)


def _empty_cooldown_seconds() -> float:
    raw = os.environ.get(
        "CREATIVE_SERVER_SUBMIT_COOLDOWN_SECONDS",
        str(DEFAULT_SUBMISSION_COOLDOWN_SECONDS),
    )

    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = DEFAULT_SUBMISSION_COOLDOWN_SECONDS

    return max(0.0, min(value, 24 * 60 * 60.0))


def _submission_signature(work_id: str, style: str, motion_text: str) -> str:
    material = f"{work_id}\n{style}\n{motion_text}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _output_metadata(output: object) -> dict[str, Any] | None:
    if not isinstance(output, dict):
        return None

    return {
        "request_id": output.get("request_id"),
        "style": output.get("style"),
        "style_name": output.get("style_name"),
        "file": output.get("file"),
        "relative_path": output.get("relative_path") or output.get("relativePath"),
        "media_type": output.get("media_type") or output.get("mediaType"),
        "bytes": output.get("bytes"),
        "sha256": output.get("sha256"),
        "saved_at": output.get("saved_at") or output.get("savedAt"),
        "provider_status": output.get("provider_status") or output.get("providerStatus"),
    }


def _sync_registry_with_video(registry: dict[str, Any], video: object) -> bool:
    """把当前工作台中的任务状态回填到已由本服务器记录过的 request_id。"""

    if not isinstance(video, dict):
        return False

    submissions = registry.get("submissions")

    if not isinstance(submissions, dict):
        return False

    job = video.get("job") if isinstance(video.get("job"), dict) else {}
    output = video.get("output") if isinstance(video.get("output"), dict) else {}
    job_request_id = job.get("request_id")
    output_request_id = output.get("request_id")
    now = _utc_now_iso()
    changed = False

    for request_id, record in submissions.items():
        if not isinstance(record, dict):
            continue

        if request_id == job_request_id:
            record["status"] = job.get("status") or record.get("status") or "unknown"
            record["provider_status"] = job.get("provider_status") or record.get("provider_status")
            record["provider_reason"] = job.get("provider_reason") or ""
            record["error"] = job.get("error")
            record["updated_at"] = now
            changed = True

        if request_id == output_request_id:
            record["status"] = "succeeded"
            record["provider_status"] = (
                output.get("provider_status")
                or record.get("provider_status")
                or "Succeed"
            )
            record["output"] = _output_metadata(output)
            record["updated_at"] = now
            changed = True

    return changed


def _find_duplicate_submission(
    registry: dict[str, Any],
    signature: str,
) -> dict[str, Any] | None:
    submissions = registry.get("submissions")

    if not isinstance(submissions, dict):
        return None

    now = time.time()
    cooldown = _empty_cooldown_seconds()

    for record in submissions.values():
        if not isinstance(record, dict) or record.get("signature") != signature:
            continue

        status = record.get("status")

        if status in {"queued", "processing", "submitted"}:
            return record

        if status == "succeeded":
            submitted_epoch = record.get("submitted_epoch")

            if (
                isinstance(submitted_epoch, (int, float))
                and now - float(submitted_epoch) < cooldown
            ):
                return record

            if not isinstance(submitted_epoch, (int, float)) and cooldown > 0:
                return record

    return None


def _submissions_for_project(project_id: str) -> list[dict[str, Any]]:
    with REGISTRY_LOCK:
        registry = _load_submissions()

    records = []

    for record in registry.get("submissions", {}).values():
        if not isinstance(record, dict) or record.get("project_id") != project_id:
            continue

        records.append(
            {
                "request_id": record.get("request_id"),
                "project_id": record.get("project_id"),
                "style": record.get("style"),
                "status": record.get("status"),
                "provider_status": record.get("provider_status"),
                "artifact_id": record.get("artifact_id"),
                "submitted_at": record.get("submitted_at"),
                "updated_at": record.get("updated_at"),
            }
        )

    return sorted(records, key=lambda item: str(item.get("submitted_at") or ""), reverse=True)


def _video_artifact_id(work_id: str, style: str, sha256: str) -> str:
    return f"video-{work_id}-{style}-{sha256[:16]}"


def _video_artifact_from_output(
    work_id: str,
    style: str,
    request_id: str,
    output: object,
) -> dict[str, Any]:
    if not isinstance(output, dict):
        raise CreativeServerError("VIDEO_ARTIFACT_MISSING", "视频任务没有成品记录。", 409)

    output_request_id = output.get("request_id")

    if isinstance(output_request_id, str) and output_request_id != request_id:
        raise CreativeServerError(
            "VIDEO_ARTIFACT_MISSING",
            "当前成品记录不属于所查询的 request_id。",
            409,
        )

    relative_path = output.get("relative_path") or output.get("relativePath")
    expected_hash = output.get("sha256")
    path = _resolve_inside(relative_path, ROOT / "outputs", "VIDEO_ARTIFACT_INVALID")

    if not path.is_file():
        raise CreativeServerError(
            "VIDEO_ARTIFACT_MISSING",
            "视频任务已成功，但成品文件不存在。",
            409,
        )

    actual_hash = _sha256_file(path)

    if isinstance(expected_hash, str) and expected_hash and actual_hash != expected_hash:
        raise CreativeServerError(
            "VIDEO_ARTIFACT_MISMATCH",
            "视频成品文件哈希与任务记录不一致。",
            409,
        )

    media_type = output.get("media_type") or output.get("mediaType") or "video/mp4"
    artifact_id = _video_artifact_id(work_id, style, actual_hash)
    return {
        "artifact_id": artifact_id,
        "artifact": {
            "kind": "video",
            "artifact_id": artifact_id,
            "file": output.get("file") or path.name,
            "relative_path": _relative_posix(path),
            "media_type": media_type,
            "bytes": output.get("bytes") or path.stat().st_size,
            "sha256": actual_hash,
            "saved_at": output.get("saved_at") or output.get("savedAt"),
        },
    }


def _find_index_video(work: dict[str, Any], request_id: str) -> dict[str, Any] | None:
    videos = work.get("videos")

    if not isinstance(videos, list):
        return None

    for entry in videos:
        if not isinstance(entry, dict):
            continue

        if entry.get("requestId") == request_id or entry.get("request_id") == request_id:
            return entry

    return None


def _find_other_project_video(
    index: dict[str, Any],
    current_work_id: str,
    request_id: str,
) -> str | None:
    works = index.get("works")

    if not isinstance(works, dict):
        return None

    for work_id, work in works.items():
        if work_id == current_work_id or not isinstance(work, dict):
            continue

        if _find_index_video(work, request_id) is not None:
            return str(work_id)

    return None


def _current_request_matches_project(
    work: dict[str, Any],
    video: object,
    *,
    work_id: str,
) -> bool:
    if not isinstance(video, dict):
        return False

    selection = video.get("selection")

    if not isinstance(selection, dict):
        return False

    style = selection.get("style")

    if style not in STYLE_KEYS:
        return False

    try:
        registered = _registered_base(work, style)
    except CreativeServerError:
        return False

    selected_base = selection.get("base_image")

    if not isinstance(selected_base, dict):
        return False

    if selected_base.get("sha256") != registered["sha256"]:
        return False

    try:
        _assert_product_matches_project(work, _current_product())
    except CreativeServerError:
        return False

    return True


def _style_for_current(video: dict[str, Any], fallback: str) -> str:
    selection = video.get("selection") if isinstance(video.get("selection"), dict) else {}
    job = video.get("job") if isinstance(video.get("job"), dict) else {}
    output = video.get("output") if isinstance(video.get("output"), dict) else {}

    for value in (
        job.get("style"),
        output.get("style"),
        selection.get("style"),
        fallback,
    ):
        if value in STYLE_KEYS:
            return value

    return fallback


def _status_from_current_video(
    work_id: str,
    request_id: str,
    video: dict[str, Any],
    fallback_style: str = "",
) -> dict[str, Any] | None:
    job = video.get("job") if isinstance(video.get("job"), dict) else {}
    output = video.get("output") if isinstance(video.get("output"), dict) else {}
    job_request_id = job.get("request_id")
    output_request_id = output.get("request_id")
    style = _style_for_current(video, fallback_style)

    if job_request_id == request_id:
        status = job.get("status") if isinstance(job.get("status"), str) else "unknown"
        result: dict[str, Any] = {
            "status": status,
            "provider_status": job.get("provider_status"),
            "style": style,
            "error": job.get("error"),
            "submitted_at": job.get("submitted_at"),
            "source": "current",
            "artifact_id": None,
            "artifact": None,
            "saved": False,
        }

        if status == "succeeded":
            if output_request_id != request_id:
                raise CreativeServerError(
                    "VIDEO_ARTIFACT_MISSING",
                    "视频任务已成功，但没有对应的成品记录。",
                    409,
                )

            artifact_info = _video_artifact_from_output(
                work_id,
                style,
                request_id,
                output,
            )
            result.update(artifact_info)
            result["saved"] = True
            result["provider_status"] = output.get("provider_status") or result["provider_status"] or "Succeed"

        return result

    if output_request_id == request_id:
        result = {
            "status": "succeeded",
            "provider_status": output.get("provider_status") or "Succeed",
            "style": style,
            "error": None,
            "submitted_at": job.get("submitted_at") if job_request_id == request_id else None,
            "source": "current",
            "artifact_id": None,
            "artifact": None,
            "saved": False,
        }
        artifact_info = _video_artifact_from_output(
            work_id,
            style,
            request_id,
            output,
        )
        result.update(artifact_info)
        result["saved"] = True
        return result

    return None


def _status_from_record(
    work_id: str,
    request_id: str,
    record: dict[str, Any],
) -> dict[str, Any]:
    style = record.get("style") if record.get("style") in STYLE_KEYS else ""
    status = record.get("status") if isinstance(record.get("status"), str) else "unknown"
    result: dict[str, Any] = {
        "status": status,
        "provider_status": record.get("provider_status"),
        "style": style,
        "error": record.get("error"),
        "submitted_at": record.get("submitted_at"),
        "source": "submission",
        "artifact_id": record.get("artifact_id"),
        "artifact": None,
        "saved": False,
    }

    output = record.get("output")

    if status == "succeeded" and output is not None:
        artifact_info = _video_artifact_from_output(work_id, style, request_id, output)
        result.update(artifact_info)
        result["saved"] = True
    elif status == "succeeded" and output is None:
        raise CreativeServerError(
            "VIDEO_ARTIFACT_MISSING",
            "本地记录显示视频任务已成功，但没有对应的成品路径。",
            409,
        )

    return result


def _status_from_index_entry(
    work_id: str,
    request_id: str,
    entry: dict[str, Any],
) -> dict[str, Any]:
    style = entry.get("style") if entry.get("style") in STYLE_KEYS else ""
    status = entry.get("jobStatus") if isinstance(entry.get("jobStatus"), str) else "unknown"
    result: dict[str, Any] = {
        "status": status,
        "provider_status": entry.get("providerStatus"),
        "style": style,
        "error": entry.get("error"),
        "submitted_at": None,
        "source": "project_index",
        "artifact_id": None,
        "artifact": None,
        "saved": False,
    }

    if status == "succeeded":
        artifact_info = _video_artifact_from_output(
            work_id,
            style,
            request_id,
            entry.get("output"),
        )
        result.update(artifact_info)
        result["saved"] = True

    return result


def _request_public_record(
    work_id: str,
    request_id: str,
    record: dict[str, Any],
) -> dict[str, Any]:
    public = {
        "request_id": request_id,
        "project_id": work_id,
        "style": record.get("style"),
        "status": record.get("status"),
        "provider_status": record.get("provider_status"),
        "provider_reason": record.get("provider_reason"),
        "error": record.get("error"),
        "artifact_id": record.get("artifact_id"),
        "output": record.get("output"),
        "submitted_at": record.get("submitted_at"),
        "updated_at": record.get("updated_at"),
    }
    return _normalize_request_id_keys(public)


def _precheck_submission(
    project_id: str,
    style: StyleKey,
    motion: str,
) -> dict[str, Any]:
    requested_project_id = project_id.strip() if isinstance(project_id, str) else project_id
    work_id, work, _index = _resolve_project(project_id)
    style = _validate_style(style)
    _assert_registered_base(work_id, work, style)
    motion_text = _validate_motion(motion)
    current_product = _current_product()
    _assert_product_matches_project(work, current_product)

    try:
        current_video_payload = workbench_service.query_video_status()
    except _server.ApiError as error:
        raise CreativeServerError(error.status, error.code, error.message) from None

    current_video = current_video_payload.get("video")
    current_job = current_video.get("job") if isinstance(current_video, dict) else {}
    active_request_id = (
        current_job.get("request_id")
        if isinstance(current_job, dict)
        and current_job.get("status") in {"queued", "processing"}
        else None
    )

    signature = _submission_signature(work_id, style, motion_text)

    with REGISTRY_LOCK:
        registry = _load_submissions()
        changed = _sync_registry_with_video(registry, current_video)
        duplicate = _find_duplicate_submission(registry, signature)

        if changed:
            _save_submissions(registry)

    if active_request_id:
        raise CreativeServerError(
            "VIDEO_JOB_ACTIVE",
            "当前工作台已有视频任务正在生成，请先查询并等待完成；未提交新任务。",
            409,
            extra={
                "request_id": active_request_id,
                "submission_started": False,
            },
        )

    if duplicate is not None:
        existing_request_id = duplicate.get("request_id")
        raise CreativeServerError(
            "VIDEO_SUBMISSION_DUPLICATE",
            "相同的项目、风格和 motion 在冷却期内已有提交，已拒绝重复提交；未发起新的收费任务。",
            409,
            extra={
                "request_id": existing_request_id,
                "submission_started": False,
            },
        )

    return {
        "requested_project_id": requested_project_id,
        "work_id": work_id,
        "work": work,
        "style": style,
        "style_name": _style_name(work, style),
        "motion": motion_text,
        "motion_signature": signature,
        "product": current_product,
    }


def _render_poster_sync(
    project_id: str,
    style: StyleKey,
    title: str,
) -> dict[str, Any]:
    requested_project_id = project_id.strip() if isinstance(project_id, str) else project_id
    work_id, work, _index = _resolve_project(project_id)
    style = _validate_style(style)
    _require_safe_work_id(work_id)
    _assert_registered_base(work_id, work, style)
    current_product = _current_product()
    _assert_product_matches_project(work, current_product)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    file_name = f"{style}-{stamp}-{uuid.uuid4().hex[:8]}.png"
    output_path = POSTER_ARTIFACT_ROOT / work_id / file_name
    output_relative = _relative_posix(output_path)

    try:
        result = workbench_service.typeset_poster(
            style,
            persist=False,
            output_path=output_relative,
            title_override=title,
        )
    except ValueError as error:
        raise CreativeServerError("INVALID_POSTER_TITLE", str(error), 400) from None
    except _server.ApiError as error:
        raise CreativeServerError(error.status, error.code, error.message) from None

    output = result.get("output") if isinstance(result.get("output"), dict) else {}
    output_relative = output.get("relativePath") or output_relative
    output_sha = output.get("sha256")

    if not isinstance(output_relative, str) or not isinstance(output_sha, str):
        raise CreativeServerError(
            "POSTER_ARTIFACT_INVALID",
            "排版模块没有返回有效的成品路径或哈希。",
            500,
        )

    artifact_path = _resolve_inside(output_relative, ROOT / "outputs", "POSTER_ARTIFACT_INVALID")
    artifact_id = f"poster-{work_id}-{style}-{output_sha[:16]}"
    thumbnail_relative = ""
    thumbnail_meta: dict[str, Any] = {}
    thumbnail_uri = ""

    try:
        with Image.open(artifact_path) as opened:
            opened.load()
            image = opened.convert("RGB")
            image.thumbnail((THUMBNAIL_MAX_EDGE, THUMBNAIL_MAX_EDGE), Image.Resampling.LANCZOS)
            thumbnail_width, thumbnail_height = image.size
            thumbnail_path = artifact_path.parent / "thumbnails" / f"{artifact_id}.jpg"
            thumbnail_path.parent.mkdir(parents=True, exist_ok=True)
            image.save(thumbnail_path, format="JPEG", quality=82, optimize=True)
    except (OSError, ValueError) as error:
        raise CreativeServerError(
            "POSTER_THUMBNAIL_FAILED",
            "海报已渲染，但缩略图生成失败。",
            500,
        ) from error

    thumb_bytes = thumbnail_path.read_bytes()
    thumbnail_sha = hashlib.sha256(thumb_bytes).hexdigest()
    thumbnail_relative = _relative_posix(thumbnail_path)
    thumbnail_uri = "data:image/jpeg;base64," + base64.b64encode(thumb_bytes).decode("ascii")
    thumbnail_meta = {
        "file": thumbnail_path.name,
        "relative_path": thumbnail_relative,
        "media_type": "image/jpeg",
        "width": thumbnail_width,
        "height": thumbnail_height,
        "bytes": len(thumb_bytes),
        "sha256": thumbnail_sha,
    }

    manifest_relative = result.get("manifestPath")

    if isinstance(manifest_relative, str) and manifest_relative:
        try:
            manifest_path = _resolve_inside(manifest_relative, ROOT / "outputs", "POSTER_ARTIFACT_INVALID")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                manifest = {}
        except (OSError, ValueError, CreativeServerError):
            manifest_path = artifact_path.with_suffix(".json")
            manifest = {}

        manifest.update(
            {
                "artifact_id": artifact_id,
                "project_id": work_id,
                "title": title,
                "thumbnail": thumbnail_meta,
                "creative_server": {
                    "requested_project_id": requested_project_id,
                    "persisted": False,
                },
            }
        )
        try:
            _write_json_atomic(manifest_path, manifest)
        except CreativeServerError as error:
            LOGGER.warning("海报已生成，但写入扩展 manifest 失败：%s", error.message)

    return {
        "ok": True,
        "project_id": requested_project_id,
        "work_id": work_id,
        "workspace_project": _index.get("project"),
        "style": style,
        "style_name": _style_name(work, style),
        "title": title,
        "artifact_id": artifact_id,
        "artifact": {
            "kind": "poster",
            "artifact_id": artifact_id,
            "file": artifact_path.name,
            "relative_path": _relative_posix(artifact_path),
            "manifest_path": manifest_relative,
            "media_type": "image/png",
            "width": output.get("width"),
            "height": output.get("height"),
            "bytes": output.get("bytes"),
            "sha256": output_sha,
        },
        "thumbnail": thumbnail_uri,
        "thumbnail_meta": thumbnail_meta,
        "persisted": False,
        "matches_runtime_poster": result.get("matchesRuntimePoster"),
        "source_base": result.get("baseImage"),
        "copy": result.get("copy"),
        "note": "试排成品，不覆盖正式 poster_image 或当前项目文案。",
    }


def _submit_video_confirmed(
    project_id: str,
    style: StyleKey,
    motion: str,
) -> dict[str, Any]:
    with SUBMISSION_GATE_LOCK:
        context = _precheck_submission(project_id, style, motion)
        work_id = context["work_id"]
        style = context["style"]
        product = context["product"]
        motion_text = context["motion"]

        try:
            _server._select_video_source(style)
            prompt = video_generation.build_video_prompt(
                product,
                style,
                motion=motion_text or None,
            )
            result = workbench_service.submit_video(prompt)
        except _server.ApiError as error:
            raise CreativeServerError(error.status, error.code, error.message) from None

        request_id = result.get("requestId")

        if not isinstance(request_id, str) or not request_id:
            raise CreativeServerError(
                "VIDEO_REQUEST_ID_MISSING",
                "视频服务已返回但缺少 requestId，无法可靠查询该任务。",
                502,
            )

        video = result.get("video") if isinstance(result.get("video"), dict) else {}
        job = video.get("job") if isinstance(video.get("job"), dict) else {}
        actual_style = _style_for_current(video, style)
        now = _utc_now_iso()

        record = {
            "request_id": request_id,
            "project_id": work_id,
            "style": actual_style,
            "signature": context["motion_signature"],
            "motion_sha256": context["motion_signature"],
            "status": job.get("status") or "queued",
            "provider_status": job.get("provider_status"),
            "error": job.get("error"),
            "artifact_id": None,
            "output": None,
            "submitted_at": now,
            "submitted_epoch": time.time(),
            "updated_at": now,
        }
        registry_recorded = True
        registry_warning = ""

        try:
            with REGISTRY_LOCK:
                registry = _load_submissions()
                registry.setdefault("submissions", {})[request_id] = record
                _save_submissions(registry)
        except CreativeServerError as error:
            registry_recorded = False
            registry_warning = error.message
            LOGGER.error("视频任务 request_id=%s 已提交，但本地记录写入失败：%s", request_id, error.message)

        payload: dict[str, Any] = {
            "ok": True,
            "project_id": context["requested_project_id"],
            "work_id": work_id,
            "style": actual_style,
            "style_name": _style_name(context["work"], actual_style),
            "request_id": request_id,
            "status": record["status"],
            "provider_status": record["provider_status"],
            "submitted_at": now,
            "confirmed": True,
            "recorded": registry_recorded,
            "artifact_id": None,
            "artifact": None,
            "submission_started": True,
            "note": "真实视频任务已提交；请使用 request_id 查询，不要重复提交。",
        }

        if registry_warning:
            payload["warning"] = registry_warning

        return payload


mcp = FastMCP(
    "ai-creative-project-server",
    instructions=(
        "AI创意坊项目级工具：只允许访问 project-index.json 中已登记的项目与素材。"
        "render_poster 只生成试排成品与缩略图，不覆盖正式海报；"
        "submit_video 会提交真实 SiliconFlow MiniMax-H3 任务并可能产生费用，"
        "调用前必须获得用户明确要求，且工具会通过 MCP elicitation 再次确认。"
        "任何网络提交前都不要推荐或自动重试；查询任务请使用 get_video_status。"
    ),
)


@mcp.tool()
def get_project(project_id: str) -> dict[str, Any]:
    """读取已登记项目及其素材清单，不访问网络。"""
    try:
        requested = project_id.strip() if isinstance(project_id, str) else project_id
        work_id, work, index = _resolve_project(project_id)
        normalized_work = _normalize_request_id_keys(work)
        submissions: list[dict[str, Any]] = []
        submissions_warning = ""

        try:
            submissions = _submissions_for_project(work_id)
        except CreativeServerError as error:
            submissions_warning = error.message
            LOGGER.warning("读取项目视频提交记录失败：%s", error.message)

        payload: dict[str, Any] = {
            "ok": True,
            "project_id": requested,
            "work_id": work_id,
            "workspace_project": index.get("project"),
            "index_file": _relative_posix(workbench_service.PROJECT_INDEX_FILE),
            "data_root": str(ROOT),
            "start_web_script_path": str(START_WEB_SCRIPT),
            "start_web_script": {
                "path": str(START_WEB_SCRIPT),
                "exists": START_WEB_SCRIPT.is_file(),
                "auto_executed": False,
            },
            "project": normalized_work,
            "work": normalized_work,
            "assets": _assets_summary(work),
            "submissions": _normalize_request_id_keys(submissions),
        }

        if submissions_warning:
            payload["submissions_warning"] = submissions_warning

        LOGGER.info("tool=get_project project_id=%s work_id=%s", requested, work_id)
        return payload
    except Exception as error:  # noqa: BLE001
        return _fail("get_project", error)


@mcp.tool()
async def render_poster(project_id: str, style: StyleKey, title: str) -> dict[str, Any]:
    """为已登记项目风格渲染带指定标题的试排海报，并返回成品标识与缩略图。

    style 只能是 guofeng、youth 或 minimal；title 不能为空。
    只读取项目索引登记的底图与当前已确认产品信息，不覆盖正式 poster_image 或文案。
    """
    try:
        title = _validate_title(title)
        style = _validate_style(style)
        payload = await anyio.to_thread.run_sync(_render_poster_sync, project_id, style, title)
        LOGGER.info(
            "tool=render_poster project_id=%s style=%s title_len=%d artifact_id=%s",
            project_id,
            style,
            len(title),
            payload.get("artifact_id"),
        )
        return payload
    except Exception as error:  # noqa: BLE001
        return _fail("render_poster", error)


def _confirmation_message(context: dict[str, Any]) -> str:
    motion_text = context.get("motion") or "使用默认镜头运动"
    return (
        f"即将为项目 {context['work_id']}（{context['style_name']}）提交真实的 "
        "SiliconFlow MiniMax-H3 视频生成任务。\n"
        f"镜头运动要求：{motion_text}\n"
        "该操作会产生网络请求，并可能产生平台用量或费用。"
        "只有选择确认后才会提交；拒绝或取消不会调用视频服务。"
    )


@mcp.tool()
async def submit_video(
    project_id: str,
    style: StyleKey,
    motion: str,
    ctx: Context,
) -> dict[str, Any]:
    """为用户明确要求的项目/风格镜头运动提交真实 MiniMax-H3 视频任务。

    调用前必须先等待用户确认；本工具还会通过 MCP elicitation 再次请求确认。
    存在活动任务、相同参数处于冷却期或用户未确认时均不会提交。
    返回值统一使用 request_id 字段。
    """
    try:
        context = _precheck_submission(project_id, style, motion)
        message = _confirmation_message(context)

        try:
            confirmation = await ctx.elicit(message, ConfirmVideoSubmission)
        except Exception as error:  # noqa: BLE001
            LOGGER.warning(
                "tool=submit_video 用户确认不可用（project_id=%s style=%s）：%s",
                context.get("work_id"),
                context.get("style"),
                type(error).__name__,
            )
            raise CreativeServerError(
                "VIDEO_CONFIRMATION_UNAVAILABLE",
                "当前 MCP 客户端不支持或未完成 elicitation 确认，未提交视频任务。"
                "请使用支持 elicitation 的客户端，或在本地工作台由用户点击生成按钮。",
                409,
                extra={"submission_started": False, "confirmation_required": True},
            ) from None

        action = getattr(confirmation, "action", None)
        data = getattr(confirmation, "data", None)
        confirmed = getattr(data, "confirm", None)

        if isinstance(data, dict):
            confirmed = data.get("confirm")

        if action != "accept" or confirmed is not True:
            LOGGER.info(
                "tool=submit_video 用户未确认 project_id=%s style=%s action=%s",
                context.get("work_id"),
                context.get("style"),
                action,
            )
            raise CreativeServerError(
                "VIDEO_SUBMISSION_NOT_CONFIRMED",
                "用户未明确确认，未提交真实视频任务。",
                409,
                extra={"submission_started": False, "confirmation_required": True},
            )

        LOGGER.info(
            "tool=submit_video 用户已确认 project_id=%s style=%s",
            context.get("work_id"),
            context.get("style"),
        )

        payload = await anyio.to_thread.run_sync(
            _submit_video_confirmed,
            project_id,
            style,
            motion,
        )

        LOGGER.info(
            "tool=submit_video submitted request_id=%s project_id=%s style=%s",
            payload.get("request_id"),
            payload.get("work_id"),
            payload.get("style"),
        )
        return payload
    except CreativeServerError as error:
        return _fail("submit_video", error)
    except Exception as error:  # noqa: BLE001
        return _fail("submit_video", error)


@mcp.tool()
def get_video_status(project_id: str, request_id: str) -> dict[str, Any]:
    """按原 request_id 查询所属项目的视频任务状态与成品标识。

    只接受该项目索引/本机提交记录中登记的 request_id；成功时校验已保存文件并
    返回 artifact_id。查询不提交新任务。
    """
    try:
        requested = project_id.strip() if isinstance(project_id, str) else project_id
        work_id, work, index = _resolve_project(project_id)

        if not isinstance(request_id, str) or not request_id.strip():
            raise CreativeServerError("INVALID_REQUEST_ID", "request_id 不能为空。", 400)

        request_id = request_id.strip()

        try:
            current_payload = workbench_service.query_video_status(request_id)
        except _server.ApiError as error:
            raise CreativeServerError(error.status, error.code, error.message) from None

        current_matched = bool(current_payload.get("matched"))
        current_video = current_payload.get("video") if isinstance(current_payload.get("video"), dict) else {}
        index_entry = _find_index_video(work, request_id)
        other_index_owner = _find_other_project_video(index, work_id, request_id)

        with REGISTRY_LOCK:
            registry = _load_submissions()
            record = registry.get("submissions", {}).get(request_id)
            record_owner_mismatch = bool(
                isinstance(record, dict) and record.get("project_id") != work_id
            )
            changed = _sync_registry_with_video(registry, current_video)
            current_owned = False

            if current_matched:
                selection = current_video.get("selection")
                fallback_style = ""

                if isinstance(selection, dict) and selection.get("style") in STYLE_KEYS:
                    fallback_style = selection["style"]

                if selection and current_video.get("selection"):
                    current_owned = _current_request_matches_project(
                        work,
                        current_video,
                        work_id=work_id,
                    )

            if record_owner_mismatch:
                raise CreativeServerError(
                    "VIDEO_REQUEST_PROJECT_MISMATCH",
                    "该 request_id 属于其他项目，不能从当前项目访问。",
                    403,
                )

            if other_index_owner and index_entry is None:
                raise CreativeServerError(
                    "VIDEO_REQUEST_PROJECT_MISMATCH",
                    "该 request_id 登记在其他项目中，不能从当前项目访问。",
                    403,
                )

            if record is None and index_entry is None and not current_owned:
                raise CreativeServerError(
                    "VIDEO_REQUEST_NOT_FOUND",
                    f"项目 {work_id} 中没有登记该 request_id：{request_id}。",
                    404,
                )

            if record is None:
                if index_entry is not None:
                    status_record = _status_from_index_entry(work_id, request_id, index_entry)
                else:
                    fallback_style = ""
                    selection = current_video.get("selection")
                    if isinstance(selection, dict) and selection.get("style") in STYLE_KEYS:
                        fallback_style = selection["style"]
                    status_record = _status_from_current_video(
                        work_id,
                        request_id,
                        current_video,
                        fallback_style,
                    )

                    if status_record is None:
                        raise CreativeServerError(
                            "VIDEO_REQUEST_NOT_FOUND",
                            f"没有找到 request_id：{request_id}。",
                            404,
                        )
            else:
                status_record = _status_from_record(work_id, request_id, record)

                if current_matched:
                    current_status = _status_from_current_video(
                        work_id,
                        request_id,
                        current_video,
                        record.get("style") if record.get("style") in STYLE_KEYS else "",
                    )

                    if current_status is not None:
                        status_record = current_status

            if record is not None and isinstance(record, dict):
                record["status"] = status_record.get("status") or record.get("status")
                record["provider_status"] = status_record.get("provider_status")
                record["error"] = status_record.get("error")
                record["artifact_id"] = status_record.get("artifact_id")
                record["updated_at"] = _utc_now_iso()

                if status_record.get("saved") and status_record.get("artifact"):
                    artifact = status_record["artifact"]
                    record["output"] = {
                        "file": artifact.get("file"),
                        "relative_path": artifact.get("relative_path"),
                        "media_type": artifact.get("media_type"),
                        "bytes": artifact.get("bytes"),
                        "sha256": artifact.get("sha256"),
                        "saved_at": artifact.get("saved_at"),
                        "request_id": request_id,
                        "style": status_record.get("style"),
                    }

                changed = True

            if changed:
                _save_submissions(registry)

        status_payload: dict[str, Any] = {
            "ok": True,
            "project_id": requested,
            "work_id": work_id,
            "style": status_record.get("style"),
            "request_id": request_id,
            "status": status_record.get("status"),
            "provider_status": status_record.get("provider_status"),
            "artifact_id": status_record.get("artifact_id"),
            "artifact": status_record.get("artifact"),
            "saved": bool(status_record.get("saved")),
            "error": status_record.get("error"),
            "submitted_at": status_record.get("submitted_at"),
            "source": status_record.get("source"),
            "checked_at": _utc_now_iso(),
        }

        if status_payload["status"] in {"queued", "processing"}:
            status_payload["message"] = "任务仍在生成中，请稍后按同一 request_id 查询。"
        elif status_payload["status"] == "succeeded":
            status_payload["message"] = "视频任务成功，成品文件已保存。"
        elif status_payload["status"] == "failed":
            status_payload["message"] = "视频任务失败，请查看 error 字段中的具体原因。"
        else:
            status_payload["message"] = "任务状态待确认。"

        LOGGER.info(
            "tool=get_video_status project_id=%s work_id=%s request_id=%s status=%s source=%s",
            requested,
            work_id,
            request_id,
            status_payload.get("status"),
            status_payload.get("source"),
        )
        return _normalize_request_id_keys(status_payload)
    except Exception as error:  # noqa: BLE001
        return _fail("get_video_status", error)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    _configure_logging()
    LOGGER.info(
        "creative_server 启动（stdio）；已登记项目工具：get_project、render_poster、"
        "submit_video、get_video_status；submit_video 需要 elicitation 用户确认。"
    )
    mcp.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
