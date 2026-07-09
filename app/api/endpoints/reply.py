"""评论相关端点。"""

from fastapi import APIRouter, Request

from ...schemas.reply import ReplyRequest, ScrapeRequest
from ...services.reply_service import handle_reply, handle_scrape

router = APIRouter(tags=["评论操作"])


@router.post(
    "/reply",
    response_description="回复结果",
    summary="回复视频评论",
    description="针对 modal 视频页的指定评论发送回复。内置防重复、warmup、随机文案、风控熔断。",
)
async def reply_endpoint(req: ReplyRequest, request: Request):
    return await handle_reply(request.app, req)


@router.post(
    "/scrape",
    response_description="评论 ID 列表",
    summary="抓取视频可见评论 ID",
    description="打开 modal 视频，滚动加载评论区，返回当前所有可见评论的 ID 列表。",
)
async def scrape_endpoint(req: ScrapeRequest, request: Request):
    return await handle_scrape(request.app, req)
