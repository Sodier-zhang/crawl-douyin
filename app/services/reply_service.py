"""评论相关服务。"""

import logging
import time

from fastapi import FastAPI, HTTPException

from ..core import config
from ..core.browser import state
from ..antirisk import SecondVerifyError, record_reply, recently_replied
from ..flow import open_comment_section, reply_to_comment, scrape_visible_comment_ids, take_snapshot
from . import runtime

log = logging.getLogger("douyin")


async def handle_reply(app: FastAPI, req) -> dict:
    if runtime.in_cooldown():
        remain_min = int((runtime.SESSION_COOLDOWN_UNTIL - time.time()) / 60)
        raise HTTPException(
            status_code=429,
            detail={
                "error": "当前处于风控冷却期",
                "cooldown_minutes_remaining": max(remain_min, 0),
                "msg": "已检测到二次验证，请等待几小时或换号后再试",
            },
        )

    if recently_replied(req.comment_id, within_seconds=1800):
        return {
            "ok": False,
            "skipped": True,
            "msg": f"评论 {req.comment_id} 在 30 分钟内已回复过，跳过避免重复",
        }

    if state.session_replies >= config.ANTI["session_max"]:
        raise HTTPException(
            status_code=429,
            detail={
                "error": "会话回复数已达上限",
                "session_max": config.ANTI["session_max"],
                "msg": "请重启服务或换号再试",
            },
        )

    text_repr = req.reply_text if req.reply_text else "(随机)"
    op_log: list[str] = [
        f"收到请求 video={req.video_id} comment={req.comment_id} text={text_repr}"
    ]
    log.info(op_log[0])

    async with state.lock:
        try:
            await state.ensure_page()
            warmup = req.warmup if req.warmup is not None else getattr(app.state, "warmup", True)
            result = await reply_to_comment(
                req.video_id, req.comment_id, reply_text=req.reply_text, warmup=warmup
            )
            state.session_replies += 1
            record_reply(req.comment_id, req.video_id, result.get("reply_text", ""))
            return result
        except SecondVerifyError as exc:
            runtime.trigger_cooldown()
            await take_snapshot(state.page, f"blocked_{req.comment_id}_{int(time.time())}")
            log.error(f"[BLOCKED] 二次验证触发，进入 6h 冷却: {exc}")
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "检测到二次验证（#uc-second-verify）",
                    "msg": str(exc),
                    "cooldown_hours": 6,
                    "comment_id": req.comment_id,
                },
            )
        except Exception as exc:
            await take_snapshot(state.page, f"error_{req.comment_id}_{int(time.time())}")
            log.exception("回复失败")
            raise HTTPException(
                status_code=400,
                detail={
                    "error": type(exc).__name__ + ": " + str(exc),
                    "op_log": op_log,
                },
            )


async def handle_scrape(app: FastAPI, req) -> dict:
    async with state.lock:
        try:
            await state.ensure_page()
            if state.current_video != req.video_id:
                warmup = req.warmup if req.warmup is not None else getattr(app.state, "warmup", True)
                await open_comment_section(state.page, video_id=req.video_id, warmup=warmup)
                state.current_video = req.video_id
            ids = await scrape_visible_comment_ids(state.page)
            return {"ok": True, "video_id": req.video_id, "comment_ids": ids}
        except Exception as exc:
            log.exception("scrape 失败")
            raise HTTPException(status_code=400, detail={"error": str(exc)})
