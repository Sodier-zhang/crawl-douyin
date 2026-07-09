"""app.browser — 浏览器会话生命周期管理。

提供单例 Browser/Context/Page，所有评论操作共用，避免反复启动 Chromium。
"""

import asyncio
import logging
from playwright.async_api import (
    async_playwright,
    Browser,
    BrowserContext,
    Page,
    Playwright,
)

from . import config

log = logging.getLogger("douyin")


class BrowserState:
    """全局共享的浏览器会话状态。"""

    pw: Playwright | None = None
    browser: Browser | None = None
    ctx: BrowserContext | None = None
    page: Page | None = None
    lock: asyncio.Lock = asyncio.Lock()
    # 当前已打开的视频 ID（独立页缓存用，切视频才重新导航）
    current_video: str | None = None
    session_replies: int = 0  # 本会话已回复条数（防风控 session_max）
    headless: bool = False
    user_id: str = config.DEFAULT_USER_ID

    async def start(self, headless: bool = False) -> None:
        self.headless = headless
        if self.pw is not None:
            log.warning("browser already started")
            return
        self.pw = await async_playwright().start()
        self.browser = await self.pw.chromium.launch(headless=headless, args=["--no-sandbox"])

    async def new_context(self) -> BrowserContext:
        if self.browser is None or not self.browser.is_connected():
            if self.pw is None:
                self.pw = await async_playwright().start()
            self.browser = await self.pw.chromium.launch(
                headless=self.headless,
                args=["--no-sandbox"],
            )
        if not self.ctx:
            state_file = config.get_user_state_file(self.user_id)
            storage_state = str(state_file) if state_file.exists() else None
            kw = {"viewport": {"width": 1440, "height": 900}}
            if storage_state:
                kw["storage_state"] = storage_state
            self.ctx = await self.browser.new_context(**kw)
            self.page = await self.ctx.new_page()
        return self.ctx

    async def ensure_page(self) -> Page:
        """确保当前有可用 Page；若已被关闭则自动重建。"""
        browser_closed = self.browser is None or not self.browser.is_connected()
        page_closed = self.page is None or self.page.is_closed()
        if not browser_closed and not page_closed and self.ctx is not None:
            return self.page

        if page_closed or browser_closed:
            log.warning("检测到 page/context/browser 已关闭，正在重建浏览器上下文")

        if self.ctx is not None:
            try:
                await self.ctx.close()
            except Exception:
                pass
        self.ctx = None
        self.page = None
        self.current_video = None

        await self.new_context()
        return self.page

    async def stop(self) -> None:
        """关闭浏览器并保存 cookie。"""
        if self.ctx:
            try:
                state_file = config.get_user_state_file(self.user_id)
                await self.ctx.storage_state(path=str(state_file))
            except Exception as e:
                log.warning(f"保存 storage_state 失败: {e}")
            try:
                await self.ctx.close()
            except Exception:
                pass
        if self.browser:
            try:
                await self.browser.close()
            except Exception:
                pass
        if self.pw:
            try:
                await self.pw.stop()
            except Exception:
                pass
        self.pw = self.browser = self.ctx = self.page = None
        self.current_video = None
        self.session_replies = 0


# 全局单例
state = BrowserState()
