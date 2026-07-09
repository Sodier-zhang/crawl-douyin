"""app.config — 全局配置与路径。

所有路径都基于 app/ 目录解析，方便复制整个 app 文件夹到其他工程即可复现。
默认目录布局：
    app/                    # 本包
    app/user_state/            # 多用户登录态目录
    app/user_state/users.json  # 用户索引/元信息
    app/user_state/<user_id>.json  # 每个用户各自的 storage_state
    snapshots/              # 调试快照（失败/出错时自动保存）
    errors/                 # 错误报告（同上）
    recent_replies.json     # 已回复过的 cid 历史（防同一评论重复刷）
"""

from pathlib import Path

# ── 路径（基于本文件所在目录的上一级：项目根）──────────────────────────────────

# app/config.py 位于 app/ 目录，所以 .parent.parent 是项目根
APP_DIR   = Path(__file__).parent
ROOT_DIR  = APP_DIR.parent

USER_STATE_DIR  = APP_DIR / "user_state"    # 多用户登录态目录
USER_INDEX_FILE = USER_STATE_DIR / "users.json"  # 用户索引/元信息
DEFAULT_USER_ID = "default"


def get_user_state_file(user_id: str) -> Path:
    """返回某个用户 ID 对应的 storage_state 文件路径。"""
    return USER_STATE_DIR / f"{user_id}.json"

SNAPSHOT_DIR   = ROOT_DIR / "snapshots"             # DOM/截图快照
ERROR_DIR      = ROOT_DIR / "errors"                # 错误报告
RECENT_FILE    = ROOT_DIR / "recent_replies.json"   # 已回复 cid 记录

DOUYIN_MODAL_BASE = "https://www.douyin.com/user/self?from_tab_name=main&modal_id="
DOUYIN_VIDEO_BASE = "https://www.douyin.com/video/"

# ── 超时与重试 ─────────────────────────────────────────────────────────────

OP_TIMEOUT   = 15_000   # 单步 DOM 操作超时 ms
NAV_TIMEOUT  = 30_000   # 导航/页面加载超时 ms
MAX_SCROLLS  = 12       # 找评论最大滚动次数


# ── 防风控参数 ─────────────────────────────────────────────────────────────
# 抖音对高频/重复的自动评论拦截很敏感。以下参数用来模拟真人节奏。
# 进视频后第一回复须 #uc-second-verify（滑块/短信）一旦出现即触发 SecureVerifyDetected，
# 服务会立即停止后续评论，避免封号。

ANTI = {
    # 单次会话最多连续回复数（不是请求数，是按"按视频累积"）
    "session_max":      5,
    # 每条回复之间的随机间隔（秒）
    "interval_min":     30,
    "interval_max":     90,
    # 进入页面/打开评论区后的“挂机”时间（秒）—— 模拟先看看视频再评论
    "warmup_min":       8,
    "warmup_max":       20,
    # keyboard.type 的随机抖动范围（ms/字符）
    "type_delay_min":   60,
    "type_delay_max":   160,
    # 点击前 hover 的随机时长（ms）
    "hover_min":        300,
    "hover_max":        1200,
    # 默认文案候选池（reply_text 未指定时随机抽取）
    "reply_pool": [
        "已收到，感谢评论！",
        "感谢评论，已记录您的反馈～",
        "谢谢留言，后续会参考您的建议",
        "很不错的视角，感谢分享",
        "感谢支持，会持续优化",
        "收到，谢谢您的反馈",
    ],
}


# ── DOM 选择器 ─────────────────────────────────────────────────────────────
# 同时覆盖独立页与 modal 视频：modal 进入后需手动点击评论区图标，且有额外遮罩。

SEL = {
    # ── 共用 ──────────────────────────────────────────────────
    "comment_main": ".comment-mainContent",
    "comment_item": '[data-e2e="comment-item"]',
    "reply_btn":    ".LpRGQ4Gi",
    "editor":       ".public-DraftEditor-content",
    "placeholder":  '[id^="placeholder-"]',
    "send_btn":     ".commentInput-right-ct",
    "login_panel":  '[id^="login-full-panel"]',

    # ── modal 专用 ───────────────────────────────────────────
    # "modal_reply_target": '.comment-input-container .PPsJmqBy',  # 旧版 DOM，已废弃
    "feed_comment_icon":         '[data-e2e="feed-comment-icon"]',
    "feed_active_video":         '[data-e2e="feed-active-video"]',
    "login_dialog_confirm":      ".trust-login-dialog-button-confirm",
    "login_dialog_cancel":       ".trust-login-dialog-button-cancel",
    "guide_mask":                '#douyin-web-recommend-guide-mask, [data-e2e="recommend-guide-mask"]',

    # ── 风控二次验证 ─────────────────────────────────────────
    "second_verify":             '#uc-second-verify, .second-verify-mask',
}
