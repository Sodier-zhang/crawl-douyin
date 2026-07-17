"""状态相关服务。"""

from datetime import datetime

from ..core import config
from ..core.browser import state
from . import runtime


async def _serialize_session_status(user_id: str) -> dict:
    session = state.get_session(user_id)
    async with session.lock:
        page = await state.ensure_page(user_id)
        return {
            "user_id": user_id,
            "current_video": session.current_video,
            "page_url": page.url if page else None,
            "session_replies": session.session_replies,
            "session_max": config.ANTI["session_max"],
        }


def _list_local_user_ids() -> list[str]:
    config.USER_STATE_DIR.mkdir(parents=True, exist_ok=True)
    file_user_ids = {
        path.stem
        for path in config.USER_STATE_DIR.glob("*.json")
        if path.name != config.USER_INDEX_FILE.name
    }
    login_state_user_ids = set(runtime.snapshot_login_states().keys())
    default_user_ids = {state.user_id} if state.user_id else set()
    return sorted(file_user_ids | set(state.active_user_ids()) | login_state_user_ids | default_user_ids)


async def _get_single_login_status(user_id: str) -> dict:
    login_state = runtime.get_login_state(user_id)
    if state.pw is None:
        return {
            "logged_in": False,
            "reason": "浏览器未初始化",
            "login_in_progress": login_state["in_progress"],
            "login_message": login_state["message"],
            "login_result": login_state["result"],
            "login_started_at": login_state["started_at"],
            "login_finished_at": login_state["finished_at"],
            "page_url": None,
            "user_id": user_id,
        }

    session = state.sessions.get(user_id)
    if session is None or session.ctx is None or session.page is None or session.page.is_closed():
        return {
            "logged_in": False,
            "reason": "当前用户没有活动中的浏览器会话",
            "login_in_progress": login_state["in_progress"],
            "login_message": login_state["message"],
            "login_result": login_state["result"],
            "login_started_at": login_state["started_at"],
            "login_finished_at": login_state["finished_at"],
            "page_url": None,
            "user_id": user_id,
        }

    async with session.lock:
        all_cookies = await session.ctx.cookies("https://www.douyin.com")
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
        if session.page:
            el = await session.page.query_selector(config.SEL["login_panel"])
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
            "login_in_progress": login_state["in_progress"],
            "login_result": login_state["result"],
            "login_message": login_state["message"],
            "login_started_at": login_state["started_at"],
            "login_finished_at": login_state["finished_at"],
            "page_url": session.page.url if session.page else None,
            "user_id": user_id,
        }


async def get_status(user_id: str | None = None) -> dict:
    if user_id:
        session_status = await _serialize_session_status(user_id)
        return {
            "ok": True,
            **session_status,
            "in_cooldown": runtime.in_cooldown(),
            "cooldown_minutes_remaining": max(
                int((runtime.SESSION_COOLDOWN_UNTIL - datetime.now().timestamp()) / 60), 0
            ) if runtime.in_cooldown() else 0,
        }

    sessions = []
    for active_user_id in state.active_user_ids():
        sessions.append(await _serialize_session_status(active_user_id))
    return {
        "ok": True,
        "default_user_id": state.user_id,
        "browser_ready": any(state.has_active_browser(user_id) for user_id in state.active_user_ids()),
        "sessions": sessions,
        "in_cooldown": runtime.in_cooldown(),
        "cooldown_minutes_remaining": max(
            int((runtime.SESSION_COOLDOWN_UNTIL - datetime.now().timestamp()) / 60), 0
        ) if runtime.in_cooldown() else 0,
    }


def get_recent() -> dict:
    from ..antirisk import load_recent

    return {"ok": True, "recent": load_recent()}


async def get_login_status() -> dict:
    user_ids = _list_local_user_ids()
    users = []
    for local_user_id in user_ids:
        status = await _get_single_login_status(local_user_id)
        users.append({
            "user_id": local_user_id,
            "logged_in": bool(status.get("logged_in")),
        })
    return {
        "ok": True,
        "users": users,
    }
