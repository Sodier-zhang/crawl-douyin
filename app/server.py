"""app.server — 抖音自动评论监听服务。

启动：
  python -m app.server                          # 0.0.0.0:8899
  python -m app.server --port 9000              # 自定义端口
  python -m app.server --headless               # 无头浏览器
  python -m app.server --login                  # 首次登录模式（生成 douyin_state.json）

触发示例：
  curl -X POST http://localhost:8899/reply \\
       -H "Content-Type: application/json" \\
       -d '{"video_id":"7656736892737703194","comment_id":"7656740497213997861"}'
"""

import argparse
import asyncio
import logging
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
import uvicorn

# Windows GBK 终端兼容
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from . import config
from .antirisk import (
    SecondVerifyError,
    detect_second_verify,
    record_reply,
    recently_replied,
)
from .browser import state
from .flow import (
    open_comment_section,
    reply_to_comment,
    scrape_visible_comment_ids,
    take_snapshot,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger("douyin")


# ── 会话级防风控 ─────────────────────────────────────────────────────────────
# 一旦检测到二次验证，进程级熔断，后续请求一律拒绝，提示重启。

SESSION_COOLDOWN_UNTIL: float = 0.0   # 冷却时间戳


def in_cooldown() -> bool:
    return time.time() < SESSION_COOLDOWN_UNTIL


def trigger_cooldown(duration_seconds: int = 6 * 3600) -> None:
    """触发熔断：6 小时内拒绝所有请求。"""
    global SESSION_COOLDOWN_UNTIL
    SESSION_COOLDOWN_UNTIL = time.time() + duration_seconds


# ── lifespan：启动浏览器 / 关闭浏览器 ────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    # 不再强制要求 douyin_state.json 存在 —— 允许首次启动后通过 HTTP /login 进行登录。
    # 这样可以在已运行的服务里触发登录，而不必重启。
    headless = getattr(app.state, "headless", False)
    user_id = getattr(app.state, "user_id", config.DEFAULT_USER_ID)
    state.user_id = user_id
    state_file = config.get_user_state_file(user_id)
    log.info(f"启动浏览器 headless={headless}, state_file={state_file}")
    await state.start(headless=headless)
    # 复用现有 storage_state（若有）
    await state.ensure_page()
    log.info("浏览器就绪，server 启动")
    yield
    log.info("关闭浏览器...")
    await state.stop()


app = FastAPI(
    title="Douyin Auto Reply Server",
    description="""
**抖音 Web 自动评论回复服务**，基于 Playwright + FastAPI。

## 主要能力
- **回复视频评论** (`POST /reply`)：针对 modal 形态视频页的指定评论
- **抓取评论列表** (`POST /scrape`)：获取当前视频页可见评论 ID
- **服务状态** (`GET /status`)：浏览器上下文、当前视频、本会话已回复数
- **最近回复历史** (`GET /recent`)
- **登录管理** (`POST /login` / `GET /login_status` / `POST /login/cancel`)

## 风控
内置会话级防风控：检测到 `#uc-second-verify` 立即熔断，进入冷却期。
单会话回复数受 `ANTI.session_max` 限制。

更多文档见 `AGENTS.md`。
""",
    version="1.0.0",
    openapi_tags=[
        {"name": "评论操作", "description": "针对视频评论的回复与抓取"},
        {"name": "状态与诊断", "description": "服务运行状态与历史记录"},
        {"name": "登录管理", "description": "触发、查询、取消手动登录/换号"},
    ],
    lifespan=lifespan,
)


# ── 请求模型 ─────────────────────────────────────────────────────────────────

class ReplyRequest(BaseModel):
    """回复评论请求。"""
    video_id: str = Field(..., description="抖音视频 ID（modal_id，对应 /user/self?modal_id=<id>）")
    comment_id: str = Field(..., description="评论 ID（对应 DOM 中 #tooltip_<comment_id>）")
    reply_text: str | None = Field(
        default=None,
        description="回复文案；留空时从 ANTI.reply_pool 随机抽取（防风控）",
    )
    warmup: bool | None = Field(
        default=None,
        description="单请求 warmup 开关：True=先看视频再回；False=跳过；None=跟随服务启动参数",
    )


class ScrapeRequest(BaseModel):
    """抓取评论 ID 请求。"""
    video_id: str = Field(..., description="抖音视频 ID")
    warmup: bool | None = Field(
        default=None,
        description="单请求 warmup 开关；None=跟随服务启动参数",
    )


# ── /reply：触发回复 ─────────────────────────────────────────────────────────

@app.post(
    "/reply",
    response_description="回复结果",
    summary="回复视频评论",
    description="针对 modal 视频页的指定评论发送回复。内置防重复、warmup、随机文案、风控熔断。",
    tags=["评论操作"],
)
async def reply_endpoint(req: ReplyRequest):
    if in_cooldown():
        remain_min = int((SESSION_COOLDOWN_UNTIL - time.time()) / 60)
        raise HTTPException(
            status_code=429,
            detail={
                "error": "当前处于风控冷却期",
                "cooldown_minutes_remaining": max(remain_min, 0),
                "msg": "已检测到二次验证，请等待几小时或换号后再试",
            },
        )

    # 防同一评论 30 分钟重复回复（避免被识别为刷量）
    if recently_replied(req.comment_id, within_seconds=1800):
        return {
            "ok": False,
            "skipped": True,
            "msg": f"评论 {req.comment_id} 在 30 分钟内已回复过，跳过避免重复",
        }

    # 防单会话回复条数超过上限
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

    # 序列化所有请求（用锁防止并发触发风控）
    async with state.lock:
        try:
            await state.ensure_page()
            # warmup 优先级：请求体 > 服务启动参数
            warmup = req.warmup if req.warmup is not None else getattr(app.state, "warmup", True)
            result = await reply_to_comment(
                req.video_id, req.comment_id, reply_text=req.reply_text, warmup=warmup
            )
            # 成功：累计 + 写历史
            state.session_replies += 1
            record_reply(req.comment_id, req.video_id, result.get("reply_text", ""))
            return result
        except SecondVerifyError as exc:
            # 触发熔断：未来 6 小时拒绝所有请求
            trigger_cooldown()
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


# ── /scrape：抓取评论 ID 列表 ────────────────────────────────────────────────

@app.post(
    "/scrape",
    response_description="评论 ID 列表",
    summary="抓取视频可见评论 ID",
    description="打开 modal 视频，滚动加载评论区，返回当前所有可见评论的 ID 列表。",
    tags=["评论操作"],
)
async def scrape_endpoint(req: ScrapeRequest):
    """切换到指定视频并返回可见评论 ID 列表（用于先看有什么可回复的）。"""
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


# ── /status：浏览器状态 ──────────────────────────────────────────────────────

@app.get(
    "/status",
    response_description="服务运行状态",
    summary="查询服务状态",
    description="返回浏览器上下文、当前视频、本会话已回复数、冷却状态。",
    tags=["状态与诊断"],
)
async def status():
    async with state.lock:
        await state.ensure_page()
        return {
            "ok": True,
            "current_video": state.current_video,
            "page_url": state.page.url if state.page else None,
            "session_replies": state.session_replies,
            "session_max": config.ANTI["session_max"],
            "in_cooldown": in_cooldown(),
            "cooldown_minutes_remaining": max(
                int((SESSION_COOLDOWN_UNTIL - time.time()) / 60), 0
            ) if in_cooldown() else 0,
        }


# ── /recent：最近回复历史 ────────────────────────────────────────────────────

@app.get(
    "/recent",
    response_description="最近回复历史",
    summary="查询最近回复历史",
    description="返回本会话内所有已成功回复的评论记录（comment_id + 时间 + 文案）。",
    tags=["状态与诊断"],
)
async def recent():
    from .antirisk import load_recent
    return {"ok": True, "recent": load_recent()}


# ── /login_status：登录态检查 ─────────────────────────────────────────────────

SESSION_COOKIES = {"sessionid", "sid_guard", "uid_tt"}

# 登录会话状态
_login_state = {
    "in_progress": False,           # 是否正在登录等待中
    "started_at": None,             # 开始时间戳
    "finished_at": None,            # 结束时间戳
    "result": None,                 # "success" / "timeout" / "error"
    "message": "",
}


@app.get(
    "/login_status",
    response_description="登录流程状态",
    summary="查询登录流程状态",
    description="返回当前是否有登录任务在跑、上次登录结果、、是否处于冷却。",
    tags=["登录管理"],
)
async def login_status_endpoint():
    """检查登录态是否还有效（cookie + DOM 双重判断）。

    返回：
      logged_in: bool
      reason: str | None   失败原因
      cookies: 各关键 cookie 的状态（掩码值/是否过期）
      login_panel_visible: 页面是否检测到登录弹窗
      login_in_progress: 是否正在等待手动登录（/login 未结束）
      login_message: 上次登录流程的提示信息
      page_url: 当前页面 URL
    """
    if state.ctx is None and state.browser is None:
        return {
            "logged_in": False,
            "reason": "浏览器未初始化",
            "login_in_progress": _login_state["in_progress"],
            "login_message": _login_state["message"],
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
            for c in all_cookies if c["name"] in SESSION_COOKIES
        }
        found = set(cookie_map.keys())
        expired = {k for k, v in cookie_map.items() if v["expired"]}
        valid = found - expired
        login_panel_visible = False
        if state.page:
            el = await state.page.query_selector(config.SEL["login_panel"])
            login_panel_visible = el is not None

        logged_in = (valid == SESSION_COOKIES) and not login_panel_visible
        reason = None
        missing = SESSION_COOKIES - found
        if missing:
            reason = f"缺少 cookie: {missing}"
        elif expired:
            reason = f"cookie 过期: {expired}"
        elif login_panel_visible:
            reason = "页面检测到登录弹窗"

        return {
            "logged_in":           logged_in,
            "reason":              reason,
            "cookies":             cookie_map,
            "missing_cookies":     list(missing),
            "expired_cookies":     list(expired),
            "login_panel_visible": login_panel_visible,
            "login_in_progress":   _login_state["in_progress"],
            "login_result":        _login_state["result"],
            "login_message":       _login_state["message"],
            "login_started_at":    _login_state["started_at"],
            "login_finished_at":   _login_state["finished_at"],
            "page_url":            state.page.url if state.page else None,
        }


# ── /login：触发登录 ─────────────────────────────────────────────────────────
# 在已运行的服务上发起一次手动登录：
#   · 后台轮询 cookie，检测到 sessionid/sid_guard/uid_tt 则自动保存 storage_state
#   · 超时不强闭窗口，也不碍事后续重试
# 查看进度用 GET /login_status（login_in_progress / login_result / login_message）


class LoginRequest(BaseModel):
    """登录请求。"""
    user_id: str = Field(
        default=config.DEFAULT_USER_ID,
        description="登录态保存使用的用户 ID；对应 app/user_state/<user_id>.json",
    )
    timeout_seconds: int = Field(
        default=300,
        ge=30,
        le=1800,
        description="等待登录的总超时（秒），范围 30~1800",
    )
    force_new_account: bool = Field(
        default=False,
        description=(
            "是否强制换号。True=忽略旧 state、备份 douyin_state.json、"
            "关闭服务当前上下文、启动空白浏览器走完整重新登录流程。"
            "False=复用已有登录态，浏览器一打开即已登录。"
        ),
    )


@app.post(
    "/login",
    response_description="登录任务启动结果",
    summary="触发手动登录",
    description=(
        "在已运行的服务上启动一次手动登录。会弹出一个非无头浏览器窗口。\n\n"
        "- 默认 (force_new_account=False)：复用已有 douyin_state.json，人在浏览器中仅需确认。\n"
        "- force_new_account=True：备份旧 state 为 douyin_state.bak.json，启动空白浏览器，"
        "需要用户在浏览器中先退出旧账号再重新扫码/选号。完成后服务上下文也会重建。"
    ),
    tags=["登录管理"],
)
async def login_endpoint(req: LoginRequest):
    """触发一次手动登录（会弹出非无头浏览器窗口）。返回后台登录会话状态。"""
    if _login_state["in_progress"]:
        return {
            "ok": False,
            "skipped": True,
            "msg": "已有登录会话进行中，请稍后查看 GET /login_status",
        }

    # 启动后台登录任务
    asyncio.create_task(
        _run_login(
            req.timeout_seconds,
            user_id=req.user_id,
            force_new_account=req.force_new_account,
        )
    )
    return {
        "ok": True,
        "msg": (
            "登录已启动（换号模式）。请在弹出的浏览器中显式退出旧账号后重新登录"
            if req.force_new_account else
            "登录已启动，请在弹出的浏览器窗口扫码/登录。进度可通过 GET /login_status 查看"
        ),
        "user_id": req.user_id,
        "force_new_account": req.force_new_account,
        "timeout_seconds": req.timeout_seconds,
    }


async def _run_login(
    timeout_seconds: int,
    user_id: str = config.DEFAULT_USER_ID,
    force_new_account: bool = False,
) -> None:
    """后台登录任务。不阻塞 server 主循环，但会占用 state.lock 防止与其他操作冲突。

    force_new_account=True 时：
      1. 删除旧的 douyin_state.json，并以明文提示需重新扫码
      2. 直接关闭服务当前的 browser context（它持的是旧登录态）
      3. 以“无 storage_state”的方式打开新窗口，好似第一次用本机
      4. 完成后服务随后续机会重建 context (复用 state.lock)
    """
    from playwright.async_api import async_playwright

    _login_state.update({
        "in_progress": True,
        "started_at": datetime.now().isoformat(),
        "finished_at": None,
        "result": None,
        "message": f"登录流程已启动，目标用户: {user_id}",
    })
    log.info(
        f"[login] HTTP /login 触发，启动登录流程，user_id={user_id}, "
        f"force_new_account={force_new_account}"
    )

    async with state.lock:
        state.user_id = user_id
        # 临时开一个非无头的独立浏览器（避免和 server 的 headless 上下文混淆）
        pw = await async_playwright().start()
        browser = None
        try:
            # ── 换号模式预处理 ────────────────────────────────────
            if force_new_account:
                # 1. 删旧 state.json
                state_file = config.get_user_state_file(user_id)
                if state_file.exists():
                    backup_path = state_file.with_suffix(".bak.json")
                    try:
                        state_file.rename(backup_path)
                        msg_bak = f"（原文件已备份为 {backup_path.name}）"
                    except Exception:
                        try:
                            state_file.unlink()
                        except Exception:
                            pass
                        msg_bak = "（原文件已删除）"
                else:
                    msg_bak = ""
                # 2. 闭当前正在用的 context，避免后续 /reply 仍走老账号
                if state.ctx is not None:
                    try:
                        await state.ctx.close()
                    except Exception:
                        pass
                    state.ctx = None
                    state.page = None
                    state.current_video = None
                _login_state["message"] = (
                    f"已清空旧登录态 {msg_bak}。请在弹出窗口中显式退出旧账号后重新登录"
                )
                log.info(f"[login] {msg_bak}，启动空白窗口")

            browser = await pw.chromium.launch(headless=False, args=["--no-sandbox"])
            # 默认复用现有 state.json（如果有），让人无须重新扫码；换号模式则不加 storage_state
            kw = {"viewport": {"width": 1440, "height": 900}}
            state_file = config.get_user_state_file(user_id)
            if not force_new_account and state_file.exists():
                kw["storage_state"] = str(state_file)
            ctx = await browser.new_context(**kw)
            page = await ctx.new_page()
            await page.goto("https://www.douyin.com", wait_until="domcontentloaded")
            _login_state["message"] = (
                "浏览器已打开 https://www.douyin.com，请在浏览器中完成登录"
                + ("（注意：此为换号窗口，请确认账号正确后再完成登录）" if force_new_account else "")
            )
            log.info("[login] 已打开 douyin 首页，等待登录 cookie...")

            deadline = time.time() + timeout_seconds
            logged = False
            while time.time() < deadline:
                cookies = await ctx.cookies("https://www.douyin.com")
                found = {c["name"] for c in cookies if c["name"] in SESSION_COOKIES}
                if SESSION_COOKIES.issubset(found):
                    logged = True
                    log.info(f"[login] 检测到登录 cookie: {found}")
                    break
                await asyncio.sleep(2)

            if logged:
                state_file = config.get_user_state_file(user_id)
                state_file.parent.mkdir(parents=True, exist_ok=True)
                await ctx.storage_state(path=str(state_file))
                # 换号模式：服务侧的 context 必须用新登录态重建，
                # 否则下一次 /reply 仍走已被关闭的旧 context（持有旧账号 cookie）
                if force_new_account:
                    try:
                        await state.new_context()
                    except Exception as e:
                        log.warning(f"[login] 重建服务 context 失败（下次操作时会自动重建）: {e}")
                _login_state.update({
                    "in_progress": False,
                    "finished_at": datetime.now().isoformat(),
                    "result": "success",
                    "message": (
                        f"登录成功(换号模式)，session 已保存到 {state_file}，"
                        f"服务上下文已重建"
                        if force_new_account else
                        f"登录成功，session 已保存到 {state_file}"
                    ),
                })
                log.info(f"[login] ✅ 登录成功，session 已保存到 {state_file}")
            else:
                _login_state.update({
                    "in_progress": False,
                    "finished_at": datetime.now().isoformat(),
                    "result": "timeout",
                    "message": f"等待 {timeout_seconds}s 未检测到登录，请重试 POST /login",
                })
                log.warning(f"[login] ⚠️ 登录超时（{timeout_seconds}s）")
        except Exception as e:
            _login_state.update({
                "in_progress": False,
                "finished_at": datetime.now().isoformat(),
                "result": "error",
                "message": f"登录异常: {type(e).__name__}: {e}",
            })
            log.exception("[login] 登录异常")
        finally:
            if browser:
                try:
                    await browser.close()
                except Exception:
                    pass
            await pw.stop()


@app.post(
    "/login/cancel",
    response_description="取消结果",
    summary="取消正在进行的登录任务",
    description="发送取消信号，后台任务在下一次轮询点会退出。不会强制关闭浏览器窗口。",
    tags=["登录管理"],
)
async def login_cancel_endpoint():
    """标记取消当前登录会话。"""
    if not _login_state["in_progress"]:
        return {"ok": False, "msg": "当前没有进行中的登录会话"}
    _login_state.update({
        "in_progress": False,
        "finished_at": datetime.now().isoformat(),
        "result": "cancelled",
        "message": "用户手动取消",
    })
    log.info("[login] 用户手动取消")
    return {"ok": True, "msg": "已标记取消"}


# ── 登录模式：手动扫码生成 douyin_state.json ─────────────────────────────────

async def login_mode(user_id: str = config.DEFAULT_USER_ID):
    from playwright.async_api import async_playwright

    log.info("=== 登录模式 ===")
    state_file = config.get_user_state_file(user_id)
    log.info(f"Session 将保存到: {state_file}")
    state_file.parent.mkdir(parents=True, exist_ok=True)

    pw = await async_playwright().start()
    browser = await pw.chromium.launch(headless=False, args=["--no-sandbox"])
    ctx = await browser.new_context(viewport={"width": 1440, "height": 900})
    page = await ctx.new_page()
    await page.goto("https://www.douyin.com", wait_until="domcontentloaded")

    print("\n[登录模式] 浏览器已打开 → 请完成抖音登录（扫码/账密）")
    print("检测到登录成功后将自动保存 session 并退出...\n")

    for i in range(300):
        try:
            cookies = await ctx.cookies("https://www.douyin.com")
            found = {c["name"] for c in cookies if c["name"] in SESSION_COOKIES}
            if SESSION_COOKIES.issubset(found):
                log.info(f"检测到登录 cookie: {found}")
                break
        except Exception:
            pass
        if i % 10 == 0:
            print(f"  等待登录... ({i}s)")
        await asyncio.sleep(1)
    else:
        print("超时未检测到登录，请重试")
        await browser.close()
        await pw.stop()
        return

    state_file.parent.mkdir(parents=True, exist_ok=True)
    await ctx.storage_state(path=str(state_file))
    log.info(f"Session 已保存到 {state_file}")
    await browser.close()
    await pw.stop()
    print(f"\n✅ 登录完成。现在可以: python -m app.server")


# ── 入口 ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="抖音自动评论监听服务")
    parser.add_argument("--login", action="store_true", help="首次登录模式（生成 douyin_state.json）")
    parser.add_argument(
        "--user-id",
        default=config.DEFAULT_USER_ID,
        help="登录态文件对应的用户 ID（保存为 app/user_state/<user_id>.json）",
    )
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8899)
    parser.add_argument("--headless", action="store_true", help="无头浏览器（不弹出窗口）")
    parser.add_argument(
        "--no-warmup", action="store_true",
        help="全局关闭 warmup（进入视频后不再随机挂机 8-20s）。调试或可信环境用。",
    )
    args = parser.parse_args()

    if args.login:
        asyncio.run(login_mode(args.user_id))
    else:
        # 把配置传给 lifespan
        app.state.user_id = args.user_id
        app.state.headless = args.headless
        app.state.warmup = not args.no_warmup
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
