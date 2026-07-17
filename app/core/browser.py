"""app.core.browser — 浏览器会话生命周期管理。"""

import asyncio
import logging
from dataclasses import dataclass, field

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    async_playwright,
)

from . import config

log = logging.getLogger("douyin")


@dataclass
class UserSession:
    """单个 user_id 对应的一套独立浏览器上下文。"""

    user_id: str
    browser: Browser | None = None
    ctx: BrowserContext | None = None
    page: Page | None = None
    current_video: str | None = None
    session_replies: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class BrowserState:
    """全局共享 Playwright 运行时 + 多用户独立浏览器池。"""

    pw: Playwright | None = None
    sessions: dict[str, UserSession]
    launch_lock: asyncio.Lock
    headless: bool = False
    user_id: str = config.DEFAULT_USER_ID

    def __init__(self) -> None:
        self.sessions = {}
        self.launch_lock = asyncio.Lock()

    async def start(self, headless: bool = False) -> None:
        self.headless = headless
        await self._ensure_playwright()

    async def _ensure_playwright(self) -> Playwright:
        async with self.launch_lock:
            if self.pw is None:
                self.pw = await async_playwright().start()
            return self.pw

    def get_session(self, user_id: str | None = None) -> UserSession:
        resolved_user_id = user_id or self.user_id
        session = self.sessions.get(resolved_user_id)
        if session is None:
            session = UserSession(user_id=resolved_user_id)
            self.sessions[resolved_user_id] = session
        return session

    async def new_context(
        self,
        user_id: str | None = None,
        *,
        force_recreate: bool = False,
    ) -> BrowserContext:
        session = self.get_session(user_id)
        pw = await self._ensure_playwright()

        if force_recreate and session.ctx is not None:
            await self.close_session(session.user_id, save_state=False)
            session = self.get_session(session.user_id)

        browser_closed = session.browser is None or not session.browser.is_connected()
        page_closed = session.page is None or session.page.is_closed()
        if not browser_closed and session.ctx is not None and not page_closed:
            return session.ctx

        if session.browser is None or not session.browser.is_connected():
            session.browser = await pw.chromium.launch(
                headless=self.headless,
                args=["--no-sandbox"],
            )

        if session.ctx is not None:
            try:
                await session.ctx.close()
            except Exception:
                pass

        state_file = config.get_user_state_file(session.user_id)
        storage_state = str(state_file) if state_file.exists() else None
        kw = {"viewport": {"width": 1440, "height": 900}}
        if storage_state:
            kw["storage_state"] = storage_state
        session.ctx = await session.browser.new_context(**kw)
        session.page = await session.ctx.new_page()
        session.current_video = None
        return session.ctx

    async def ensure_page(self, user_id: str | None = None) -> Page:
        session = self.get_session(user_id)
        browser_closed = session.browser is None or not session.browser.is_connected()
        page_closed = session.page is None or session.page.is_closed()
        if not browser_closed and not page_closed and session.ctx is not None:
            return session.page

        log.warning("检测到 user=%s 的独立 page/context/browser 不可用，正在重建", session.user_id)
        await self.new_context(session.user_id, force_recreate=True)
        return self.get_session(session.user_id).page

    async def close_session(self, user_id: str, *, save_state: bool = True) -> None:
        session = self.sessions.get(user_id)
        if session is None:
            return

        if session.ctx is not None:
            if save_state:
                try:
                    state_file = config.get_user_state_file(user_id)
                    state_file.parent.mkdir(parents=True, exist_ok=True)
                    await session.ctx.storage_state(path=str(state_file))
                except Exception as exc:
                    log.warning("保存 user=%s 的 storage_state 失败: %s", user_id, exc)
            try:
                await session.ctx.close()
            except Exception:
                pass

        if session.browser is not None:
            try:
                await session.browser.close()
            except Exception:
                pass

        session.browser = None
        session.ctx = None
        session.page = None
        session.current_video = None

    def active_user_ids(self) -> list[str]:
        return sorted(
            user_id
            for user_id, session in self.sessions.items()
            if session.ctx is not None and session.page is not None
        )

    def has_active_browser(self, user_id: str | None = None) -> bool:
        session = self.sessions.get(user_id or self.user_id)
        return bool(session and session.browser is not None and session.browser.is_connected())

    async def stop(self) -> None:
        for user_id in list(self.sessions):
            await self.close_session(user_id)
        self.sessions.clear()
        if self.pw:
            try:
                await self.pw.stop()
            except Exception:
                pass
        self.pw = None


state = BrowserState()
