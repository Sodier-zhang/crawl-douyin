"""抖音用户管理端点。"""

from fastapi import APIRouter, Request

from ...schemas.user import SwitchUserRequest
from ...services.user_service import get_user, list_users, switch_user

router = APIRouter(tags=["抖音用户管理"])


@router.get(
    "/users",
    response_description="抖音用户列表",
    summary="列出本地抖音用户",
    description="读取 app/user_state 目录下的用户登录态文件，返回当前可用用户列表。",
)
async def list_users_endpoint(request: Request):
    return list_users(request.app)


@router.get(
    "/users/{user_id}",
    response_description="单个抖音用户信息",
    summary="查看单个抖音用户",
    description="根据 user_id 查看该用户对应的本地登录态文件信息。",
)
async def get_user_endpoint(user_id: str, request: Request):
    return get_user(request.app, user_id)


@router.post(
    "/users/switch",
    response_description="切换结果",
    summary="切换当前活跃抖音用户",
    description="将服务当前使用的登录态切换为指定 user_id，并重建浏览器上下文。",
)
async def switch_user_endpoint(req: SwitchUserRequest, request: Request):
    return await switch_user(request.app, req.user_id)
