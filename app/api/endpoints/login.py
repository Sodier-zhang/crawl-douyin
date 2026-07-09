"""登录相关端点。"""

from fastapi import APIRouter

from ...schemas.login import LoginRequest
from ...services.login_service import cancel_login, start_login

router = APIRouter(tags=["登录管理"])


@router.post(
    "/login",
    response_description="登录任务启动结果",
    summary="触发手动登录",
    description=(
        "在已运行的服务上启动一次手动登录。会弹出一个非无头浏览器窗口。\n\n"
        "- 默认 (force_new_account=False)：复用已有 douyin_state.json，人在浏览器中仅需确认。\n"
        "- force_new_account=True：备份旧 state 为 douyin_state.bak.json，启动空白浏览器，"
        "需要用户在浏览器中先退出旧账号再重新扫码/选号。完成后服务上下文也会重建。"
    ),
)
async def login_endpoint(req: LoginRequest):
    return await start_login(req)


@router.post(
    "/login/cancel",
    response_description="取消结果",
    summary="取消正在进行的登录任务",
    description="发送取消信号，后台任务在下一次轮询点会退出。不会强制关闭浏览器窗口。",
)
async def login_cancel_endpoint():
    return cancel_login()
