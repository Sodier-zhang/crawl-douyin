"""FastAPI 标准入口。"""

from fastapi import FastAPI

from .api.router import api_router
from .core.lifespan import lifespan

app = FastAPI(
    title="Douyin Auto Reply Server",
    description="""
**抖音 Web 自动评论回复服务**，基于 Playwright + FastAPI。

## 主要能力
- **回复视频评论** (`POST /reply`)：针对 modal 形态视频页的指定评论
- **抓取评论列表** (`POST /scrape`)：获取当前视频页可见评论 ID
- **服务状态** (`GET /status`)：浏览器上下文、当前视频、本会话已回复数
- **最近回复历史** (`GET /recent`)
- **登录管理** (`POST /login` / `GET /login_status` / `POST /login/cancel`)
""",
    version="1.0.0",
    openapi_tags=[
        {"name": "评论操作", "description": "针对视频评论的回复与抓取"},
        {"name": "状态与诊断", "description": "服务运行状态与历史记录"},
        {"name": "登录管理", "description": "触发、查询、取消手动登录/换号"},
        {"name": "抖音用户管理", "description": "查看本地用户列表、查看单个用户、切换当前活跃用户"},
    ],
    lifespan=lifespan,
)
app.include_router(api_router)
