"""app.core.lifespan — FastAPI 生命周期。"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import config
from .browser import state


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.ensure_runtime_dirs()
    headless = getattr(app.state, "headless", False)
    user_id = getattr(app.state, "user_id", config.DEFAULT_USER_ID)
    state.user_id = user_id
    state_file = config.get_user_state_file(user_id)
    print(f"启动浏览器 headless={headless}, state_file={state_file}")
    await state.start(headless=headless)
    await state.ensure_page(user_id)
    print(f"默认用户 {user_id} 浏览器上下文就绪，server 启动")
    yield
    print("关闭浏览器...")
    await state.stop()
