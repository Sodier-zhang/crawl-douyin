"""抖音用户管理端点。"""

from fastapi import APIRouter, Request

from ...schemas.user import SwitchUserRequest
from ...services.user_service import list_users, switch_user

router = APIRouter(tags=["抖音用户管理"])


@router.get(
    "/users",
    response_description="当前活跃帐户",
    summary="当前活跃帐户",
    description="返回当前活跃帐户的信息。",
)
async def list_users_endpoint(request: Request):
    return list_users(request.app)


@router.post(
    "/users/switch",
    response_description="切换结果",
    summary="切换当前活跃抖音用户",
    description="将服务当前使用的登录态切换为指定 user_id，并重建浏览器上下文。",
)
async def switch_user_endpoint(req: SwitchUserRequest, request: Request):
    return await switch_user(request.app, req.user_id)
