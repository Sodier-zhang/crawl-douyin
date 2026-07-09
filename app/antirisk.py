"""app.antirisk — 防风控辅助工具。

集中实现：
  - 随机文案抽取
  - 检测抖音二次验证弹窗（#uc-second-verify）
  - 模拟真人点击（hover + 抖动）
  - 最近回复历史读写（用于跨会话去重）
"""

import json
import random
from pathlib import Path

from .core import config


class SecondVerifyError(RuntimeError):
    """检测到 #uc-second-verify —— 已被风控，必须中止后续操作。"""


# ── 文案 ─────────────────────────────────────────────────────────────────────

def pick_reply_text(explicit: str | None) -> str:
    """返回回复文案：优先外部指定，否则从候选池随机抽取。"""
    if explicit:
        return explicit
    return random.choice(config.ANTI["reply_pool"])


# ── DOM 检测 ─────────────────────────────────────────────────────────────────

async def detect_second_verify(page) -> bool:
    """检查页面是否出现 #uc-second-verify / second-verify-mask。"""
    try:
        el = await page.query_selector(config.SEL["second_verify"])
        return bool(el and await el.is_visible())
    except Exception:
        return False


# ── 真人化点击 ───────────────────────────────────────────────────────────────

async def human_click(page, element, *, label: str = "element") -> None:
    """模拟真人点击：先 hover 停留一段随机时间，再点击。"""
    try:
        await element.hover()
    except Exception:
        pass
    import asyncio
    await asyncio.sleep(random.uniform(config.ANTI["hover_min"], config.ANTI["hover_max"]) / 1000)
    await element.click()
    print(f"[click] 已点击 {label}")


# ── 最近回复历史（去重参考）────────────────────────────────────────────────

def load_recent() -> dict[str, dict]:
    """加载已回复过的 cid 记录。返回 {cid: {"ts": float, "video_id": str, "text": str}}。

    可用作"30 分钟内同一 cid 不再回"的去重依据。
    """
    if not config.RECENT_FILE.exists():
        return {}
    try:
        return json.loads(config.RECENT_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_recent(data: dict[str, dict]) -> None:
    config.RECENT_FILE.parent.mkdir(parents=True, exist_ok=True)
    config.RECENT_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def record_reply(cid: str, video_id: str, text: str) -> None:
    """记录一次成功回复。"""
    import time
    data = load_recent()
    data[cid] = {"ts": time.time(), "video_id": video_id, "text": text}
    save_recent(data)


def recently_replied(cid: str, within_seconds: int = 1800) -> bool:
    """判断某 cid 是否在 within_seconds 内已被回复过（默认 30 分钟）。"""
    data = load_recent()
    import time
    rec = data.get(cid)
    if not rec:
        return False
    return (time.time() - rec.get("ts", 0)) < within_seconds
