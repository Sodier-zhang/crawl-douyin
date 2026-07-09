"""app.core.config — 全局配置与路径。"""

from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = APP_DIR.parent

USER_STATE_DIR = APP_DIR / "user_state"
USER_INDEX_FILE = USER_STATE_DIR / "users.json"
DEFAULT_USER_ID = "default"


def get_user_state_file(user_id: str) -> Path:
    """返回某个用户 ID 对应的 storage_state 文件路径。"""
    return USER_STATE_DIR / f"{user_id}.json"


SNAPSHOT_DIR = ROOT_DIR / "snapshots"
ERROR_DIR = ROOT_DIR / "errors"
RECENT_FILE = ROOT_DIR / "recent_replies.json"

DOUYIN_MODAL_BASE = "https://www.douyin.com/user/self?from_tab_name=main&modal_id="
DOUYIN_VIDEO_BASE = "https://www.douyin.com/video/"

OP_TIMEOUT = 15_000
NAV_TIMEOUT = 30_000
MAX_SCROLLS = 12

ANTI = {
    "session_max": 5,
    "interval_min": 30,
    "interval_max": 90,
    "warmup_min": 8,
    "warmup_max": 20,
    "type_delay_min": 60,
    "type_delay_max": 160,
    "hover_min": 300,
    "hover_max": 1200,
    "reply_pool": [
        "已收到，感谢评论！",
        "感谢评论，已记录您的反馈～",
        "谢谢留言，后续会参考您的建议",
        "很不错的视角，感谢分享",
        "感谢支持，会持续优化",
        "收到，谢谢您的反馈",
    ],
}

SEL = {
    "comment_main": ".comment-mainContent",
    "comment_item": '[data-e2e="comment-item"]',
    "reply_btn": ".LpRGQ4Gi",
    "editor": ".public-DraftEditor-content",
    "placeholder": '[id^="placeholder-"]',
    "send_btn": ".commentInput-right-ct",
    "login_panel": '[id^="login-full-panel"]',
    "feed_comment_icon": '[data-e2e="feed-comment-icon"]',
    "feed_active_video": '[data-e2e="feed-active-video"]',
    "login_dialog_confirm": ".trust-login-dialog-button-confirm",
    "login_dialog_cancel": ".trust-login-dialog-button-cancel",
    "guide_mask": '#douyin-web-recommend-guide-mask, [data-e2e="recommend-guide-mask"]',
    "second_verify": '#uc-second-verify, .second-verify-mask',
}
