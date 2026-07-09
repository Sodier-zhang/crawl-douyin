"""API 路由聚合。"""

from fastapi import APIRouter

from .endpoints.login import router as login_router
from .endpoints.reply import router as reply_router
from .endpoints.status import router as status_router
from .endpoints.users import router as users_router

api_router = APIRouter()
api_router.include_router(reply_router)
api_router.include_router(status_router)
api_router.include_router(login_router)
api_router.include_router(users_router)
