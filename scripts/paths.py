#!/usr/bin/env python3
"""AI创意坊组合包的共享路径与首次使用准备。

本模块只依赖 Python 标准库，供网页服务、MCP 服务器与排版模块共同导入：

* 程序与静态资源位于组合包安装目录（由 ``__file__`` 定位），不要求用户复制到别处；
* 用户数据位于 ``AI-Creative\\data``（默认 ``~ / "AI-Creative" / "data"``）；
* 首次导入时把组合包内已授权的样例数据与相对路径索引复制到数据目录，
  已存在的文件一律跳过，后续启动不再覆盖或补回用户删除的文件；
* 支持 ``AI_CREATIVE_DATA_DIR`` 环境变量覆盖数据目录，便于测试与迁移。
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PACKAGE_ROOT = SCRIPT_DIR.parent
STATIC_ROOT = PACKAGE_ROOT
SAMPLE_ROOT = PACKAGE_ROOT / "samples"
START_WEB_SCRIPT = PACKAGE_ROOT / "start_web.cmd"
FONT_DIR = PACKAGE_ROOT / "assets" / "fonts"


def _default_ai_creative_home() -> Path:
    try:
        home = Path.home()
    except RuntimeError:  # pragma: no cover - 极端环境缺少用户目录
        raw = os.environ.get("USERPROFILE") or os.environ.get("HOME") or os.path.expanduser("~")
        home = Path(raw)
    return home.expanduser() / "AI-Creative"


def _resolve_data_root() -> Path:
    override = os.environ.get("AI_CREATIVE_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()

    home_override = os.environ.get("AI_CREATIVE_HOME", "").strip()
    if home_override:
        return (Path(home_override).expanduser() / "data").resolve()

    return (_default_ai_creative_home() / "data").resolve()


def _resolve_user_home() -> Path:
    """AI-Creative 根目录（.venv 与 data 的父目录）。"""
    home_override = os.environ.get("AI_CREATIVE_HOME", "").strip()
    if home_override:
        return Path(home_override).expanduser().resolve()
    return DATA_ROOT.parent


DATA_ROOT = _resolve_data_root()
USER_HOME = _resolve_user_home()
OUTPUT_ROOT = DATA_ROOT / "outputs"
RUNTIME_ROOT = DATA_ROOT / ".runtime"
SEED_MARKER = DATA_ROOT / ".dsh-creative-first-use.json"


def _copy_new_file(source: Path, target: Path) -> bool:
    """以独占方式复制文件；目标已存在时返回 False，绝不覆盖。"""
    target.parent.mkdir(parents=True, exist_ok=True)

    try:
        descriptor = os.open(
            target,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
            0o644,
        )
    except FileExistsError:
        return False

    try:
        with os.fdopen(descriptor, "wb") as output, source.open("rb") as input_stream:
            shutil.copyfileobj(input_stream, output, length=1024 * 1024)
    except BaseException:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    return True


def _seed_samples() -> list[str]:
    copied: list[str] = []

    if not SAMPLE_ROOT.is_dir():
        return copied

    data_root = DATA_ROOT.resolve()

    for source in sorted(SAMPLE_ROOT.rglob("*")):
        if not source.is_file():
            continue

        relative = source.relative_to(SAMPLE_ROOT)
        target = DATA_ROOT / relative

        # 样例仅来自组合包内，仍检查目标路径不越出数据目录。
        try:
            target.resolve().relative_to(data_root)
        except ValueError as error:
            raise RuntimeError(f"样例路径越出数据目录：{relative}") from error

        if _copy_new_file(source, target):
            copied.append(relative.as_posix())

    return copied


def _write_seed_marker(copied: list[str]) -> None:
    payload = {
        "version": 1,
        "seededAt": datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z"),
        "dataRoot": str(DATA_ROOT),
        "copied": copied,
    }
    temporary = SEED_MARKER.with_name(
        f"{SEED_MARKER.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp"
    )

    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, SEED_MARKER)
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def ensure_first_use() -> list[str]:
    """创建数据目录，并在首次使用时复制未与用户文件冲突的样例。

    返回本次实际复制（目标原先不存在）的相对路径列表；已准备过时返回空列表。
    """
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    RUNTIME_ROOT.mkdir(parents=True, exist_ok=True)

    if SEED_MARKER.is_file():
        return []

    copied = _seed_samples()
    _write_seed_marker(copied)
    return copied


# 导入即准备首次使用数据。网页与 MCP 任一方先启动都会完成同样的准备，
# 不需要等待另一方启动。并发启动时独占创建保证不会覆盖对方或用户的文件。
SEEDED_FILES = ensure_first_use()


__all__ = [
    "DATA_ROOT",
    "FONT_DIR",
    "OUTPUT_ROOT",
    "PACKAGE_ROOT",
    "RUNTIME_ROOT",
    "SAMPLE_ROOT",
    "SCRIPT_DIR",
    "SEEDED_FILES",
    "START_WEB_SCRIPT",
    "STATIC_ROOT",
    "USER_HOME",
    "ensure_first_use",
]
