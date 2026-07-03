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

    async def start(self, headless: bool = False) -> None:
        if self.pw is not None:
            log.warning("browser already started")
            return
        self.pw = await async_playwright().start()
        self.browser = await self.pw.chromium.launch(headless=headless, args=["--no-sandbox"])

    async def new_context(self) -> BrowserContext:
        if not self.ctx:
            storage_state = str(config.STATE_FILE) if config.STATE_FILE.exists() else None
            kw = {"viewport": {"width": 1440, "height": 900}}
            if storage_state:
                kw["storage_state"] = storage_state
            self.ctx = await self.browser.new_context(**kw)
            self.page = await self.ctx.new_page()
        return self.ctx

    async def stop(self) -> None:
        """关闭浏览器并保存 cookie。"""
        if self.ctx:
            try:
                if config.STATE_FILE:
                    await self.ctx.storage_state(path=str(config.STATE_FILE))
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
