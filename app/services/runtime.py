"""服务层共享运行时状态。"""

import time
from copy import deepcopy

SESSION_COOLDOWN_UNTIL: float = 0.0
SESSION_COOKIES = {"sessionid", "sid_guard", "uid_tt"}

_LOGIN_STATE_TEMPLATE = {
    "in_progress": False,
    "started_at": None,
    "finished_at": None,
    "result": None,
    "message": "",
}
login_states: dict[str, dict] = {}


def get_login_state(user_id: str) -> dict:
    state = login_states.get(user_id)
    if state is None:
        state = deepcopy(_LOGIN_STATE_TEMPLATE)
        login_states[user_id] = state
    return state


def snapshot_login_states() -> dict[str, dict]:
    return {user_id: state.copy() for user_id, state in login_states.items()}


def in_cooldown() -> bool:
    return time.time() < SESSION_COOLDOWN_UNTIL


def trigger_cooldown(duration_seconds: int = 6 * 3600) -> None:
    global SESSION_COOLDOWN_UNTIL
    SESSION_COOLDOWN_UNTIL = time.time() + duration_seconds
