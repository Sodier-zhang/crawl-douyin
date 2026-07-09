"""登录相关请求模型。"""

from pydantic import BaseModel, Field

from ..core import config


class LoginRequest(BaseModel):
    user_id: str = Field(
        default=config.DEFAULT_USER_ID,
        description="登录态保存使用的用户 ID；对应 app/user_state/<user_id>.json",
    )
    timeout_seconds: int = Field(
        default=300,
        ge=30,
        le=1800,
        description="等待登录的总超时（秒），范围 30~1800",
    )
    force_new_account: bool = Field(
        default=False,
        description=(
            "是否强制换号。True=忽略旧 state、备份 douyin_state.json、"
            "关闭服务当前上下文、启动空白浏览器走完整重新登录流程。"
            "False=复用已有登录态，浏览器一打开即已登录。"
        ),
    )
