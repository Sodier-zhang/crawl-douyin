"""登录相关端点。"""

from fastapi import APIRouter, Path, Query

from ...schemas.login import LoginRequest
from ...services.status_service import get_login_status
from ...services.login_service import start_login

router = APIRouter(tags=["登录管理"])


@router.post(
    "/login",
    response_description="登录任务启动结果",
    summary="在本地添加新帐号",
    description=(
        "在已运行的服务上为本地新增一个抖音帐号。会弹出一个非无头浏览器窗口。\n\n"
        "- 默认 (force_new_account=False)：如果该 user_id 已有本地登录态，则直接复用。\n"
        "- force_new_account=True：清空该 user_id 旧登录态，打开空白浏览器，"
        "需要用户重新扫码/选号完成该帐号的本地添加。"
    ),
)
async def login_endpoint(req: LoginRequest):
    return await start_login(req)


@router.post(
    "/login/{user_id}",
    response_description="快捷登录任务启动结果",
    summary="输入用户ID，直接返回用户的抖音界面",
    description=(
        "适合在 Swagger 中直接输入 user_id，打开该用户对应的独立浏览器并进入抖音界面。\n\n"
        "- `user_id`：目标用户 ID，对应 `app/user_state/<user_id>.json`\n"
        "- `timeout_seconds`：等待登录超时，默认 300 秒\n"
        "- `force_new_account`：是否清空该用户旧登录态后重新登录，默认 False"
    ),
)
async def login_by_user_id_endpoint(
    user_id: str = Path(..., description="目标用户 ID，如 1001"),
    timeout_seconds: int = Query(default=300, ge=30, le=1800, description="等待登录超时（秒）"),
    force_new_account: bool = Query(default=False, description="是否强制换号"),
):
    req = LoginRequest(
        user_id=user_id,
        timeout_seconds=timeout_seconds,
        force_new_account=force_new_account,
    )
    return await start_login(req)


@router.get(
    "/login_status",
    response_description="本地帐户可登录状态",
    summary="查询本地帐户可登录状态",
    description="直接返回当前所有本地帐户的 user_id 和对应可登录状态（true/false）。",
)
async def login_status_endpoint():
    return await get_login_status()
