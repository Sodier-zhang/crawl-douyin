"""抖音用户管理服务。"""

from datetime import datetime

from fastapi import FastAPI, HTTPException

from ..core import config
from ..core.browser import state


def _serialize_user_file(path, current_user_id: str) -> dict:
    stat = path.stat()
    user_id = path.stem
    return {
        "user_id": user_id,
        "state_file": str(path),
        "is_active": user_id == current_user_id,
        "size_bytes": stat.st_size,
        "updated_at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
    }


def list_users(app: FastAPI) -> dict:
    config.USER_STATE_DIR.mkdir(parents=True, exist_ok=True)
    current_user_id = getattr(app.state, "user_id", config.DEFAULT_USER_ID)
    files = sorted(
        p for p in config.USER_STATE_DIR.glob("*.json")
        if p.name != config.USER_INDEX_FILE.name
    )
    return {
        "ok": True,
        "current_user_id": current_user_id,
        "users": [_serialize_user_file(path, current_user_id) for path in files],
    }


def get_user(app: FastAPI, user_id: str) -> dict:
    state_file = config.get_user_state_file(user_id)
    if not state_file.exists():
        raise HTTPException(status_code=404, detail={"error": f"用户 {user_id} 不存在"})
    current_user_id = getattr(app.state, "user_id", config.DEFAULT_USER_ID)
    return {
        "ok": True,
        "user": _serialize_user_file(state_file, current_user_id),
    }


async def switch_user(app: FastAPI, user_id: str) -> dict:
    state_file = config.get_user_state_file(user_id)
    if not state_file.exists():
        raise HTTPException(
            status_code=404,
            detail={"error": f"用户 {user_id} 不存在，未找到 {state_file.name}"},
        )

    async with state.lock:
        app.state.user_id = user_id
        state.user_id = user_id
        if state.ctx is not None:
            try:
                await state.ctx.close()
            except Exception:
                pass
        state.ctx = None
        state.page = None
        state.current_video = None
        await state.ensure_page()

    return {
        "ok": True,
        "msg": f"已切换到用户 {user_id}",
        "current_user_id": user_id,
        "state_file": str(state_file),
    }
