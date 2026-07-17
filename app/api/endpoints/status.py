"""状态相关端点。"""

from fastapi import APIRouter, Query

from ...services.status_service import get_recent, get_status

router = APIRouter(tags=["状态与诊断"])


@router.get(
    "/status",
    response_description="服务运行状态",
    summary="查询服务状态",
    description="返回浏览器上下文、当前视频、本会话已回复数、冷却状态。",
)
async def status(user_id: str | None = Query(default=None)):
    return await get_status(user_id)


@router.get(
    "/recent",
    response_description="最近回复历史",
    summary="查询最近回复历史",
    description="返回本会话内所有已成功回复的评论记录（comment_id + 时间 + 文案）。",
)
async def recent():
    return get_recent()
