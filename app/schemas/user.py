"""用户管理相关请求模型。"""

from pydantic import BaseModel, Field


class SwitchUserRequest(BaseModel):
    user_id: str = Field(..., description="要切换到的用户 ID，对应 app/user_state/<user_id>.json")
