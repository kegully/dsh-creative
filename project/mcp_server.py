#!/usr/bin/env python3
"""AI创意坊 MCP 服务器（stdio）。

本服务器只作为 ``workbench_service`` 的 MCP 适配层，不复制业务逻辑。
网页工作台与 MCP 调用同一组函数，因此读取作品、中文排版、视频状态查询
与视频提交的行为完全一致。

启动：
    python mcp_server.py

可用工具：
    read_works              读取 project-index.json 中的作品索引
    get_poster_state        读取三款海报状态
    typeset_poster          使用现有底图做中文排版（默认只试排，不写运行时状态）
    query_video_status      读取本机视频任务与成品状态（不主动提交任务）
    submit_video            提交真实 MiniMax-H3 视频任务（有网络请求与费用）
    refresh_project_index   从现有运行时状态重建 project-index.json
"""

from __future__ import annotations

import server as _server  # noqa: F401 - 导入即完成 workbench_service 的运行时绑定
from mcp.server.fastmcp import FastMCP

import workbench_service

mcp = FastMCP(
    "ai-creative-workbench",
    instructions=(
        "AI创意坊本地工作台工具。读取作品索引和海报/视频状态不会产生网络请求；"
        "typeset_poster 默认只试排不覆盖运行时成品；submit_video 会向 SiliconFlow "
        "提交真实任务并产生费用，只有用户明确要求生成视频时才调用。"
    ),
)


def _error_payload(error: BaseException) -> dict:
    return {
        "ok": False,
        "error": {
            "code": getattr(error, "code", type(error).__name__),
            "message": str(error),
            "status": getattr(error, "status", 500),
        },
    }


@mcp.tool()
def read_works(work_id: str | None = None) -> dict:
    """读取已登记作品的项目索引；传入 work_id（如 P04-001）时返回单个作品。"""
    try:
        return workbench_service.read_works(work_id)
    except Exception as error:  # noqa: BLE001 - 返回结构化错误给 MCP 客户端
        return _error_payload(error)


@mcp.tool()
def get_poster_state(style_key: str | None = None) -> dict:
    """读取三款海报状态；传入 style_key（guofeng/youth/minimal）时聚焦该风格。"""
    try:
        return workbench_service.get_poster_state(style_key)
    except Exception as error:  # noqa: BLE001
        return _error_payload(error)


@mcp.tool()
def typeset_poster(
    style_key: str,
    persist: bool = False,
    output_path: str | None = None,
) -> dict:
    """用现有原始底图与已确认文案做中文排版。

    persist=false（默认）只试排，不修改 .runtime 中的 poster_image 与状态；
    可传 output_path（项目内相对路径，如 outputs/posters/P04-001/trial.png）
    写出试排 PNG。persist=true 时与网页 POST /api/posters/typeset 完全一致。
    """
    try:
        return workbench_service.typeset_poster(
            style_key,
            persist=persist,
            output_path=output_path,
        )
    except Exception as error:  # noqa: BLE001
        return _error_payload(error)


@mcp.tool()
def query_video_status(request_id: str | None = None) -> dict:
    """读取本机视频任务状态与成品信息（对应 GET /api/video），不会提交新任务。"""
    try:
        return workbench_service.query_video_status(request_id)
    except Exception as error:  # noqa: BLE001
        return _error_payload(error)


@mcp.tool()
def submit_video(prompt: str | None = None) -> dict:
    """提交真实视频任务（对应 POST /api/video/generate）。

    会调用 SiliconFlow MiniMax-H3 并产生网络请求与费用，只有用户明确要求时调用。
    prompt 为空时使用当前已选素材的提示词。
    """
    try:
        return workbench_service.submit_video(prompt)
    except Exception as error:  # noqa: BLE001
        return _error_payload(error)


@mcp.tool()
def refresh_project_index(work_id: str = "P04-001") -> dict:
    """从当前产品档案、海报状态和视频状态重建并写入 project-index.json。"""
    try:
        work = workbench_service.refresh_project_index(work_id)
        return {"ok": True, "indexFile": "project-index.json", "work": work}
    except Exception as error:  # noqa: BLE001
        return _error_payload(error)


if __name__ == "__main__":
    mcp.run()
