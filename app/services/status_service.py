"""状态相关服务。"""

from datetime import datetime

from ..core import config
from ..core.browser import state
from . import runtime


async def get_status() -> dict:
    async with state.lock:
        await state.ensure_page()
        return {
            "ok": True,
            "current_video": state.current_video,
            "page_url": state.page.url if state.page else None,
            "session_replies": state.session_replies,
            "session_max": config.ANTI["session_max"],
            "in_cooldown": runtime.in_cooldown(),
            "cooldown_minutes_remaining": max(
                int((runtime.SESSION_COOLDOWN_UNTIL - datetime.now().timestamp()) / 60), 0
            ) if runtime.in_cooldown() else 0,
        }


def get_recent() -> dict:
    from ..antirisk import load_recent

    return {"ok": True, "recent": load_recent()}


async def get_login_status() -> dict:
    if state.ctx is None and state.browser is None:
        return {
            "logged_in": False,
            "reason": "浏览器未初始化",
            "login_in_progress": login_state["in_progress"],
            "login_message": login_state["message"],
        }
    async with state.lock:
        await state.ensure_page()
        all_cookies = await state.ctx.cookies("https://www.douyin.com")
        now = datetime.now().timestamp()
        cookie_map = {
            c["name"]: {
                "value": c["value"][:12] + "…" if len(c.get("value", "")) > 12 else c.get("value", ""),
                "expired": c.get("expires", -1) not in (-1, 0) and c.get("expires", 0) < now,
            }
            for c in all_cookies if c["name"] in runtime.SESSION_COOKIES
        }
        found = set(cookie_map.keys())
        expired = {k for k, v in cookie_map.items() if v["expired"]}
        valid = found - expired
        login_panel_visible = False
        if state.page:
            el = await state.page.query_selector(config.SEL["login_panel"])
            login_panel_visible = el is not None

        logged_in = (valid == runtime.SESSION_COOKIES) and not login_panel_visible
        reason = None
        missing = runtime.SESSION_COOKIES - found
        if missing:
            reason = f"缺少 cookie: {missing}"
        elif expired:
            reason = f"cookie 过期: {expired}"
        elif login_panel_visible:
            reason = "页面检测到登录弹窗"

        return {
            "logged_in": logged_in,
            "reason": reason,
            "cookies": cookie_map,
            "missing_cookies": list(missing),
            "expired_cookies": list(expired),
            "login_panel_visible": login_panel_visible,
            "login_in_progress": runtime.login_state["in_progress"],
            "login_result": runtime.login_state["result"],
            "login_message": runtime.login_state["message"],
            "login_started_at": runtime.login_state["started_at"],
            "login_finished_at": runtime.login_state["finished_at"],
            "page_url": state.page.url if state.page else None,
        }
