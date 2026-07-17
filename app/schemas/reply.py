"""评论相关请求模型。"""

from pydantic import BaseModel, Field


class ReplyRequest(BaseModel):
    user_id: str | None = Field(
        default=None,
        description="目标抖音用户 ID；留空时使用服务当前活跃用户",
    )
    video_id: str = Field(..., description="抖音视频 ID（modal_id，对应 /user/self?modal_id=<id>）")
    comment_id: str = Field(..., description="评论 ID（对应 DOM 中 #tooltip_<comment_id>）")
    reply_text: str | None = Field(
        default=None,
        description="回复文案；留空时从 ANTI.reply_pool 随机抽取（防风控）",
    )
    warmup: bool | None = Field(
        default=None,
        description="单请求 warmup 开关：True=先看视频再回；False=跳过；None=跟随服务启动参数",
    )


class ScrapeRequest(BaseModel):
    user_id: str | None = Field(
        default=None,
        description="目标抖音用户 ID；留空时使用服务当前活跃用户",
    )
    video_id: str = Field(..., description="抖音视频 ID")
    warmup: bool | None = Field(
        default=None,
        description="单请求 warmup 开关；None=跟随服务启动参数",
    )
