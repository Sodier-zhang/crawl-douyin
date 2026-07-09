"""服务层共享运行时状态。"""

import time

SESSION_COOLDOWN_UNTIL: float = 0.0
SESSION_COOKIES = {"sessionid", "sid_guard", "uid_tt"}

login_state = {
    "in_progress": False,
    "started_at": None,
    "finished_at": None,
    "result": None,
    "message": "",
}


def in_cooldown() -> bool:
    return time.time() < SESSION_COOLDOWN_UNTIL


def trigger_cooldown(duration_seconds: int = 6 * 3600) -> None:
    global SESSION_COOLDOWN_UNTIL
    SESSION_COOLDOWN_UNTIL = time.time() + duration_seconds
