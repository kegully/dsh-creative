#!/usr/bin/env python3
"""网页工作台与 MCP 服务器共用的服务入口。

本模块只提供四个业务能力（以及项目索引辅助函数）的稳定入口：

  - ``read_works``              读取已登记作品的项目索引
  - ``typeset_poster``          使用现有底图做中文文字排版（可只试排不落库）
  - ``submit_video``            提交真实视频任务（会产生费用与网络请求）
  - ``query_video_status``      读取本机视频任务/成品状态

真正的运行时状态、锁和网络调用仍在 ``server.py`` 中；这里通过
``bind()`` 复用同一个 ``server`` 模块实例，避免网页与 MCP 各自复制
一套锁和状态。网页请求处理器与 MCP 工具都调用本模块，行为保持一致。
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent

if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from paths import DATA_ROOT

ROOT = DATA_ROOT
PROJECT_INDEX_FILE = ROOT / "project-index.json"
WORK_ID = "P04-001"
PROJECT_NAME = "AI-Creative"

# 延迟导入 server 时，server 模块底部会回调 bind()；使用可重入锁避免同线程死锁。
_BACKEND_LOCK = threading.RLock()
_BACKEND: dict[str, Any] | None = None


def bind(namespace: dict[str, Any]) -> None:
    """由 ``server.py`` 在模块加载完成后绑定自身命名空间。

    保存的是 namespace 引用而不是函数副本，测试中 ``mock.patch`` 替换
    ``server`` 模块属性后，服务入口仍会调用到被替换后的函数。
    """
    global _BACKEND
    with _BACKEND_LOCK:
        _BACKEND = namespace


def _backend() -> dict[str, Any]:
    global _BACKEND
    if _BACKEND is None:
        with _BACKEND_LOCK:
            if _BACKEND is None:
                import server  # 延迟导入，避免与 server.py 顶层导入形成循环

                _BACKEND = vars(server)
    return _BACKEND


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def _relative_posix(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _artifact_record(path_value: object, *, media_type: object = None) -> dict[str, Any] | None:
    if not isinstance(path_value, str) or not path_value:
        return None

    path = Path(path_value)
    if not path.is_absolute():
        path = ROOT / path

    record: dict[str, Any] = {
        "fileName": path.name,
        "relativePath": _relative_posix(path),
        "exists": path.is_file(),
    }

    if isinstance(media_type, str) and media_type:
        record["mediaType"] = media_type

    if path.is_file():
        record["bytes"] = path.stat().st_size
        record["sha256"] = _sha256_file(path)

    return record


# ---------------------------------------------------------------------------
# 项目索引
# ---------------------------------------------------------------------------


def read_project_index() -> dict[str, Any]:
    """读取 project-index.json；文件缺失时返回空索引结构。"""
    if not PROJECT_INDEX_FILE.is_file():
        return {
            "version": 1,
            "project": PROJECT_NAME,
            "updatedAt": None,
            "works": {},
        }

    return json.loads(PROJECT_INDEX_FILE.read_text(encoding="utf-8"))


def read_works(work_id: str | None = None) -> dict[str, Any]:
    """读取作品索引：不传编号时返回全部作品，传编号时返回单个作品。"""
    index = read_project_index()
    works = index.get("works") if isinstance(index.get("works"), dict) else {}

    if work_id is not None:
        work = works.get(work_id)

        if not isinstance(work, dict):
            return {
                "ok": False,
                "error": {
                    "code": "WORK_NOT_FOUND",
                    "message": f"项目索引中没有作品 {work_id}。",
                },
                "indexFile": _relative_posix(PROJECT_INDEX_FILE),
            }

        return {
            "ok": True,
            "project": index.get("project"),
            "indexFile": _relative_posix(PROJECT_INDEX_FILE),
            "work": work,
        }

    return {
        "ok": True,
        "project": index.get("project"),
        "indexFile": _relative_posix(PROJECT_INDEX_FILE),
        "updatedAt": index.get("updatedAt"),
        "works": works,
    }


def _build_styles(backend: dict[str, Any], poster_state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    styles: dict[str, dict[str, Any]] = {}
    style_order = backend.get("POSTER_STYLE_ORDER") or ("guofeng", "youth", "minimal")
    style_definitions = backend.get("POSTER_STYLES") or {}
    state_styles = poster_state.get("styles") if isinstance(poster_state.get("styles"), dict) else {}

    for style_key in style_order:
        style_state = state_styles.get(style_key) if isinstance(state_styles.get(style_key), dict) else {}
        base_record = style_state.get("base_image") if isinstance(style_state.get("base_image"), dict) else {}
        poster_record = style_state.get("poster_image") if isinstance(style_state.get("poster_image"), dict) else {}
        definitions = style_definitions.get(style_key) if isinstance(style_definitions.get(style_key), dict) else {}
        base = _artifact_record(base_record.get("relative_path") or base_record.get("file"), media_type=base_record.get("media_type"))
        poster = _artifact_record(poster_record.get("relative_path") or poster_record.get("file"), media_type=poster_record.get("media_type"))
        poster_base = poster_record.get("base_image") if isinstance(poster_record.get("base_image"), dict) else {}
        typeset_state = style_state.get("typeset") if isinstance(style_state.get("typeset"), dict) else {}
        typeset_attempt = typeset_state.get("last_attempt") if isinstance(typeset_state.get("last_attempt"), dict) else {}
        typeset_typography = typeset_attempt.get("typography") if isinstance(typeset_attempt.get("typography"), dict) else {}
        typeset_copy = typeset_typography.get("copy") if isinstance(typeset_typography.get("copy"), dict) else None

        styles[style_key] = {
            "styleKey": style_key,
            "styleName": style_state.get("name") or definitions.get("name"),
            "baseImage": base,
            "posterImage": poster,
            "baseImageHash": base.get("sha256") if isinstance(base, dict) else None,
            "posterImageHash": poster.get("sha256") if isinstance(poster, dict) else None,
            "posterSavedAt": poster_record.get("saved_at"),
            # 保留“该成品由哪一张原始底图排版而来”的对应关系。
            "posterSourceBase": {
                "file": poster_base.get("file"),
                "relativePath": poster_base.get("relative_path"),
                "sha256": poster_base.get("sha256"),
            }
            if poster_base
            else None,
            "typesetStatus": typeset_state.get("status"),
            # 当前成品排版时使用的标题/宣传语/产品信息；宣传文案之后被修改时，
            # 该字段能说明成品对应的是哪一版文案。
            "typesetCopy": typeset_copy,
        }

    return styles


def _build_videos(backend: dict[str, Any], video_state: dict[str, Any]) -> list[dict[str, Any]]:
    videos: list[dict[str, Any]] = []
    output = video_state.get("output") if isinstance(video_state.get("output"), dict) else None
    job = video_state.get("job") if isinstance(video_state.get("job"), dict) else {}

    if isinstance(output, dict):
        artifact = _artifact_record(output.get("relative_path") or output.get("file"), media_type=output.get("media_type")) or {}
        videos.append(
            {
                "requestId": output.get("request_id") or job.get("request_id"),
                "style": output.get("style"),
                "styleName": output.get("style_name"),
                "jobStatus": job.get("status"),
                "providerStatus": output.get("provider_status") or job.get("provider_status"),
                "params": output.get("params") or job.get("params"),
                "output": {
                    "file": output.get("file"),
                    "relativePath": output.get("relative_path"),
                    "mediaType": output.get("media_type"),
                    "bytes": output.get("bytes"),
                    "savedAt": output.get("saved_at"),
                    "sha256": output.get("sha256"),
                    "sha256Verified": bool(
                        artifact.get("exists") and artifact.get("sha256") == output.get("sha256")
                    ),
                },
                "sourceBaseImage": {
                    "file": (job.get("base_image") or {}).get("file") if isinstance(job.get("base_image"), dict) else None,
                    "relativePath": (job.get("base_image") or {}).get("relative_path") if isinstance(job.get("base_image"), dict) else None,
                    "sha256": (job.get("base_image") or {}).get("sha256") if isinstance(job.get("base_image"), dict) else None,
                },
            }
        )

    return videos


def _collect_trials(work_id: str) -> list[dict[str, Any]]:
    trials: list[dict[str, Any]] = []
    trial_dir = ROOT / "outputs" / "posters" / work_id

    if not trial_dir.is_dir():
        return trials

    for path in sorted(trial_dir.glob("*.png")):
        manifest = path.with_suffix(".json")
        entry = {
            "file": path.name,
            "relativePath": _relative_posix(path),
            "bytes": path.stat().st_size,
            "sha256": _sha256_file(path),
        }
        if manifest.is_file():
            entry["manifest"] = _relative_posix(manifest)
        trials.append(entry)

    return trials


def refresh_project_index(work_id: str = WORK_ID) -> dict[str, Any]:
    """从现有运行时状态重建并写入一条作品索引，不修改任何运行时文件。"""
    backend = _backend()
    profile_lock = backend.get("PROFILE_LOCK")

    if profile_lock is not None:
        with profile_lock:
            profile = backend["_load_profile_unlocked"]()
    else:  # pragma: no cover - 正常 server 模块总会提供锁
        profile = backend["_load_profile_unlocked"]()

    confirmed = profile.get("confirmedProduct") if isinstance(profile.get("confirmedProduct"), dict) else {}
    confirmed_fields = confirmed.get("fields") if isinstance(confirmed.get("fields"), dict) else {}
    product = {
        key: (value.get("value") if isinstance(value, dict) else None)
        for key, value in confirmed_fields.items()
    }
    unified = profile.get("unified") if isinstance(profile.get("unified"), dict) else {}
    promo = unified.get("promo") if isinstance(unified.get("promo"), dict) else {}
    if not promo:
        current_promo = profile.get("currentPromo") if isinstance(profile.get("currentPromo"), dict) else {}
        promo = {key: current_promo.get(key) for key in ("title", "slogan", "audience", "extra")}

    poster_state = backend["_load_poster_state"]()
    video_state = backend["_load_video_state"]()
    styles = _build_styles(backend, poster_state)
    videos = _build_videos(backend, video_state)
    now = _utc_now_iso()
    current_title = promo.get("title") if isinstance(promo.get("title"), str) else ""
    current_slogan = promo.get("slogan") if isinstance(promo.get("slogan"), str) else ""
    poster_copy_matches_promo = {
        style_key: bool(
            isinstance(style.get("typesetCopy"), dict)
            and style["typesetCopy"].get("title") == current_title
            and style["typesetCopy"].get("slogan") == current_slogan
        )
        for style_key, style in styles.items()
    }

    work = {
        "id": work_id,
        "title": product.get("name") or "未命名作品",
        "status": "completed" if product.get("name") and any(
            isinstance(style.get("posterImage"), dict) for style in styles.values()
        ) else "in_progress",
        "indexedAt": now,
        "confirmedDraft": {
            "confirmedAt": confirmed.get("confirmedAt"),
            "imageId": confirmed.get("imageId"),
            "product": product,
            "promo": promo,
            "unifiedGeneratedAt": unified.get("generatedAt"),
            "source": unified.get("source"),
        },
        # 明确保留三款风格与原始底图的对应关系（文件、路径与底图哈希）。
        "styleBaseMap": {
            style_key: {
                "styleName": style.get("styleName"),
                "baseImage": (style.get("baseImage") or {}).get("relativePath"),
                "baseFile": (style.get("baseImage") or {}).get("fileName"),
                "baseSha256": style.get("baseImageHash"),
                "posterImage": (style.get("posterImage") or {}).get("relativePath"),
                "posterFile": (style.get("posterImage") or {}).get("fileName"),
                "posterSha256": style.get("posterImageHash"),
            }
            for style_key, style in styles.items()
        },
        "styles": styles,
        # 宣传文案修改不会自动重排，这里标出当前成品是否仍对应当前文案。
        "posterCopyMatchesCurrentPromo": poster_copy_matches_promo,
        "videos": videos,
        "trials": _collect_trials(work_id),
        "runtimeSources": {
            "productProfile": ".runtime/product-profile.json",
            "posterState": ".runtime/posters/state.json",
            "videoState": ".runtime/video/state.json",
            "videoDirectory": "outputs/videos",
        },
    }

    index = read_project_index()

    if not isinstance(index.get("works"), dict):
        index["works"] = {}

    index["version"] = index.get("version") if isinstance(index.get("version"), int) else 1
    index["project"] = (
        index.get("project")
        if isinstance(index.get("project"), str) and index.get("project")
        else PROJECT_NAME
    )
    index["updatedAt"] = now
    index["works"][work_id] = work
    PROJECT_INDEX_FILE.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return work


# ---------------------------------------------------------------------------
# 网页与 MCP 共用业务入口
# ---------------------------------------------------------------------------


def get_poster_state(style_key: str | None = None) -> dict[str, Any]:
    """读取海报状态（对应 GET /api/posters）。"""
    backend = _backend()
    posters = backend["_load_poster_state"]()

    if style_key is not None:
        if style_key not in backend["POSTER_STYLES"]:
            raise backend["ApiError"](400, "INVALID_POSTER_STYLE", "未知的海报风格。")

        return {
            "ok": True,
            "style": style_key,
            "poster": posters["styles"][style_key],
            "posters": posters,
            "generation": backend["_poster_generation_summary"](),
        }

    return {
        "ok": True,
        "posters": posters,
        "generation": backend["_poster_generation_summary"](),
    }


def typeset_poster(
    style_key: str,
    *,
    persist: bool = True,
    output_path: str | None = None,
    include_base64: bool = False,
    title_override: str | None = None,
) -> dict[str, Any]:
    """中文文字排版。

    ``persist=True``（网页默认）复用 ``server._typeset_poster_for_style``，
    结果、落盘位置和状态字段与原网页接口完全一致。

    ``persist=False`` 只渲染，不在 ``.runtime`` 写入 poster_image / 状态；
    传入 ``output_path``（项目内相对路径）时写出试排 PNG，用于预览或验证。
    ``title_override`` 仅用于试排：以调用方提供的标题渲染，不修改
    ``currentPromo.title`` 或正式海报；正式路径传入该参数会被拒绝。
    """
    backend = _backend()

    if style_key not in backend["POSTER_STYLES"]:
        raise backend["ApiError"](400, "INVALID_POSTER_STYLE", "未知的海报风格。")

    if persist:
        if output_path is not None or title_override is not None:
            raise ValueError("persist=True 时不能同时指定 output_path 或 title_override。")

        return backend["_typeset_poster_for_style"](style_key)

    base_reference, base_bytes = backend["_poster_base_for_typeset"](style_key)
    prerequisites = backend["_capture_typeset_prerequisites"](title_override)
    typography = backend["_load_typography_module"]()

    try:
        rendered = typography.render_poster(
            base_bytes,
            style_key=style_key,
            copy=prerequisites["copy"],
            product=prerequisites["product"],
        )
    except typography.TypographyError as error:
        raise backend["ApiError"](error.status, error.code, error.message) from None

    image_bytes = bytes(rendered["image_bytes"])
    digest = hashlib.sha256(image_bytes).hexdigest()
    saved_path: str | None = None

    if output_path is not None:
        target = Path(output_path)
        if not target.is_absolute():
            target = ROOT / target
        target = target.resolve()

        try:
            target.relative_to(ROOT)
        except ValueError:
            raise ValueError("output_path 必须位于项目目录内。") from None

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(image_bytes)
        saved_path = target.relative_to(ROOT).as_posix()

    current_poster_hash = None
    try:
        current_state = backend["_load_poster_state"]()
        current_poster = (current_state.get("styles", {}).get(style_key) or {}).get("poster_image")
        if isinstance(current_poster, dict):
            current_poster_hash = current_poster.get("sha256")
    except Exception:  # noqa: BLE001 - 对比信息不影响试排结果
        current_poster_hash = None

    result: dict[str, Any] = {
        "ok": True,
        "style": style_key,
        "persisted": False,
        "output": {
            "relativePath": saved_path,
            "bytes": len(image_bytes),
            "width": rendered["width"],
            "height": rendered["height"],
            "sha256": digest,
        },
        "baseImage": base_reference,
        "copy": prerequisites["copy"],
        "product": prerequisites["product"],
        "typography": rendered["layout"],
        "runtimePosterSha256": current_poster_hash,
        "matchesRuntimePoster": bool(current_poster_hash and current_poster_hash == digest),
    }

    if saved_path is not None:
        manifest_path = (ROOT / saved_path).with_suffix(".json")
        manifest_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        result["manifestPath"] = _relative_posix(manifest_path)

    if include_base64:
        result["imageBase64"] = base64.b64encode(image_bytes).decode("ascii")

    return result


def submit_video(prompt: str | None = None) -> dict[str, Any]:
    """提交真实视频任务（对应 POST /api/video/generate）。

    会调用 SiliconFlow 并产生网络请求与用量；仅在明确需要生成视频时调用。
    """
    backend = _backend()
    state = backend["_start_video_generation"](prompt)
    request_id = (state.get("job") or {}).get("request_id")
    return {
        "ok": True,
        "requestId": request_id,
        "video": backend["_video_state_for_api"](state),
        "generation": backend["_video_generation_summary"](),
    }


def query_video_status(request_id: str | None = None) -> dict[str, Any]:
    """读取本机视频任务与成品状态（对应 GET /api/video），不主动提交任务。"""
    backend = _backend()
    backend["_resume_active_video_job"]()
    state = backend["_load_video_state"]()
    payload = {
        "ok": True,
        "video": backend["_video_state_for_api"](state),
        "generation": backend["_video_generation_summary"](),
    }

    if request_id is not None:
        job = state.get("job") if isinstance(state.get("job"), dict) else {}
        output = state.get("output") if isinstance(state.get("output"), dict) else {}
        payload["matched"] = bool(
            job.get("request_id") == request_id or output.get("request_id") == request_id
        )

    return payload


__all__ = [
    "PROJECT_INDEX_FILE",
    "WORK_ID",
    "bind",
    "get_poster_state",
    "query_video_status",
    "read_project_index",
    "read_works",
    "refresh_project_index",
    "submit_video",
    "typeset_poster",
]
