"""
抖音评论回复 Fast Server (Python + Playwright)

架构：
  - 进程启动时 launch 一次浏览器（复用已有 profile / 登录态）
  - 后续所有回复请求共用同一个 browser context + page，零启动开销
  - asyncio.Lock 保证串行操作页面，避免并发冲突
  - 出错时自动截图 + 保存操作记录到 errors/ 目录

用法：
  python server.py                   # 启动服务（默认 0.0.0.0:8899）
  python server.py --login           # 首次使用：headful 模式，手动扫码登录后 Ctrl+C

调用：
  curl -X POST "http://localhost:8899/reply" \
       -H "Content-Type: application/json" \
       -d '{"video_id":"7653705106181466614","comment_id":"7654019578859127590","reply_text":"哇"}'
"""

import asyncio
import argparse
import json
import logging
import traceback
from datetime import datetime
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from playwright.async_api import async_playwright, BrowserContext, Page, TimeoutError as PWTimeout
import uvicorn

# ── 配置 ────────────────────────────────────────────────────────────────────

STATE_FILE        = str(Path(__file__).parent / "douyin_state.json")
ERROR_DIR         = Path(__file__).parent / "errors"
DOUYIN_VIDEO_BASE = "https://www.douyin.com/video/"
OP_TIMEOUT        = 15_000   # 单步操作超时 ms
NAV_TIMEOUT       = 30_000   # 导航超时 ms

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger("douyin-server")

# ── 选择器 ────────────────────────────────────────────────────────────────────

SEL = {
    "comment_main": ".comment-mainContent",
    "comment_item": '[data-e2e="comment-item"]',
    "reply_btn":    ".LpRGQ4Gi",
    "editor":       ".public-DraftEditor-content",
    "placeholder":  '[id^="placeholder-"]',
    "send_btn":     ".f5hSYimo.siaMKBB_",
    "login_panel":  '[id^="login-full-panel"]',
}

# ── 全局浏览器状态 ────────────────────────────────────────────────────────────

class BrowserState:
    ctx: BrowserContext | None = None
    page: Page | None = None
    lock: asyncio.Lock = asyncio.Lock()
    current_video: str | None = None

state = BrowserState()

# ── 登录状态检查 ──────────────────────────────────────────────────────────────

SESSION_COOKIES = {"sessionid", "sid_guard", "uid_tt"}

async def check_login_status() -> dict:
    """
    检查当前浏览器 context 的登录状态。
    同时从两个维度判断：
      1. cookies — sessionid / sid_guard / uid_tt 是否存在且未过期
      2. DOM     — 当前页面是否出现登录弹窗
    """
    if state.ctx is None:
        return {"logged_in": False, "reason": "浏览器未初始化", "cookies": {}}

    # 1. 检查 cookies
    try:
        all_cookies = await state.ctx.cookies("https://www.douyin.com")
    except Exception as e:
        return {"logged_in": False, "reason": f"获取 cookies 失败: {e}", "cookies": {}}

    now = datetime.now().timestamp()
    cookie_map = {
        c["name"]: {
            "value":   c["value"][:12] + "…" if len(c.get("value", "")) > 12 else c.get("value", ""),
            "expires": c.get("expires", -1),
            "expired": c.get("expires", -1) not in (-1, 0) and c["expires"] < now,
        }
        for c in all_cookies
        if c["name"] in SESSION_COOKIES
    }

    found     = set(cookie_map.keys())
    missing   = SESSION_COOKIES - found
    expired   = {k for k, v in cookie_map.items() if v["expired"]}
    valid     = found - expired

    # 2. DOM 检查（只在已有页面时做）
    login_panel_visible = False
    if state.page:
        try:
            el = await state.page.query_selector(SEL["login_panel"])
            login_panel_visible = el is not None
        except Exception:
            pass

    logged_in = (valid == SESSION_COOKIES) and not login_panel_visible

    reason = None
    if missing:
        reason = f"缺少 cookie: {missing}"
    elif expired:
        reason = f"cookie 已过期: {expired}"
    elif login_panel_visible:
        reason = "页面检测到登录弹窗"

    return {
        "logged_in":          logged_in,
        "reason":             reason,
        "cookies":            cookie_map,
        "missing_cookies":    list(missing),
        "expired_cookies":    list(expired),
        "login_panel_visible": login_panel_visible,
        "page_url":           state.page.url if state.page else None,
    }

# ── 错误记录 ──────────────────────────────────────────────────────────────────

async def save_error_report(req_info: dict, op_log: list[str], exc: Exception) -> str:
    """出错时截图 + 保存操作记录，返回报告目录路径。"""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    comment_id = req_info.get("comment_id", "unknown")
    report_dir = ERROR_DIR / f"{ts}_{comment_id}"
    report_dir.mkdir(parents=True, exist_ok=True)

    # 1. 截图
    screenshot_path = report_dir / "screenshot.png"
    try:
        if state.page:
            await state.page.screenshot(path=str(screenshot_path), full_page=False)
            log.info(f"截图已保存: {screenshot_path}")
    except Exception as e:
        log.warning(f"截图失败: {e}")
        screenshot_path = None

    # 2. 保存 JSON 报告
    report = {
        "timestamp":  datetime.now().isoformat(),
        "request":    req_info,
        "page_url":   state.page.url if state.page else None,
        "op_log":     op_log,
        "error_type": type(exc).__name__,
        "error_msg":  str(exc),
        "traceback":  traceback.format_exc(),
        "screenshot": str(screenshot_path) if screenshot_path else None,
    }
    report_path = report_dir / "report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log.error(f"错误报告已保存: {report_dir}")
    return str(report_dir)

# ── 浏览器操作 ────────────────────────────────────────────────────────────────

async def ensure_video_page(video_id: str, op_log: list[str]) -> None:
    if state.current_video == video_id:
        op_log.append(f"复用已打开的视频页 {video_id}")
        log.info(op_log[-1])
        return

    url = DOUYIN_VIDEO_BASE + video_id
    op_log.append(f"导航到 {url}")
    log.info(op_log[-1])
    await state.page.goto(url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT)

    op_log.append("等待评论区加载")
    await state.page.wait_for_selector(SEL["comment_main"], timeout=NAV_TIMEOUT)
    await state.page.wait_for_selector(SEL["comment_item"], timeout=NAV_TIMEOUT)

    login = await state.page.query_selector(SEL["login_panel"])
    if login:
        raise RuntimeError("未登录：检测到登录弹窗，请先运行 `python server.py --login` 完成登录")

    state.current_video = video_id
    op_log.append("评论区已加载")
    log.info(op_log[-1])


async def scroll_to_comment(comment_id: str, op_log: list[str], max_scrolls: int = 12):
    anchor_sel = f"#tooltip_{comment_id}"
    op_log.append(f"开始定位评论 {comment_id}")

    for i in range(max_scrolls):
        anchor = await state.page.query_selector(anchor_sel)
        if anchor:
            item = await anchor.evaluate_handle("""el => {
                let cur = el;
                while (cur && cur !== document.body) {
                    if (cur.getAttribute('data-e2e') === 'comment-item') return cur;
                    cur = cur.parentElement;
                }
                return null;
            }""")
            el = item.as_element()
            if el:
                op_log.append(f"找到评论 {comment_id}（滚动 {i} 次后）")
                log.info(op_log[-1])
                return el

        msg = f"第 {i+1} 次滚动加载评论"
        op_log.append(msg)
        log.info(msg)
        await state.page.evaluate("""() => {
            const c = document.querySelector('.comment-mainContent');
            if (c) c.scrollTop += 900;
            else window.scrollBy(0, 900);
        }""")
        await asyncio.sleep(1.2)

    raise RuntimeError(f"找不到评论 {comment_id}（已滚动 {max_scrolls} 次）")


async def do_reply(comment_item, reply_text: str, op_log: list[str]) -> None:
    op_log.append("滚动评论到可视区域")
    await comment_item.scroll_into_view_if_needed()
    await asyncio.sleep(0.3)

    reply_btn = await comment_item.query_selector(SEL["reply_btn"])
    if not reply_btn:
        raise RuntimeError('未找到"回复"按钮（选择器可能已变更）')
    await reply_btn.click()
    op_log.append("点击回复按钮")
    log.info(op_log[-1])

    await state.page.wait_for_function(
        """() => {
            const p = document.querySelector('[id^="placeholder-"]');
            return p && p.textContent.includes('回复@');
        }""",
        timeout=OP_TIMEOUT,
    )
    ph = await state.page.eval_on_selector(SEL["placeholder"], "el => el.textContent.trim()")
    op_log.append(f"回复目标确认: {ph}")
    log.info(op_log[-1])

    editor = await state.page.query_selector(SEL["editor"])
    if not editor:
        raise RuntimeError("未找到 Draft.js 编辑器")
    await editor.click()
    await state.page.keyboard.type(reply_text, delay=40)
    op_log.append(f"已输入内容: {reply_text!r}")
    log.info(op_log[-1])

    await state.page.wait_for_selector(SEL["send_btn"], state="visible", timeout=OP_TIMEOUT)
    op_log.append("发送按钮已变为可见")

    await state.page.click(SEL["send_btn"])
    op_log.append("点击发送按钮")
    log.info(op_log[-1])

    await state.page.wait_for_function(
        """() => {
            const ed = document.querySelector('.public-DraftEditor-content');
            return !ed || ed.textContent.trim() === '';
        }""",
        timeout=OP_TIMEOUT,
    )
    op_log.append("编辑器已清空，回复发送成功")
    log.info(op_log[-1])


# ── FastAPI 应用 ──────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    if not Path(STATE_FILE).exists():
        raise RuntimeError(f"未找到登录状态文件 {STATE_FILE}，请先运行: python server.py --login")

    log.info(f"启动浏览器，复用 session: {STATE_FILE}")
    pw = await async_playwright().start()
    browser = await pw.chromium.launch(headless=False, args=["--no-sandbox"])
    state.ctx = await browser.new_context(
        storage_state=STATE_FILE,
        viewport={"width": 1440, "height": 900},
    )
    state.page = await state.ctx.new_page()
    log.info("浏览器就绪，server 启动")
    yield
    log.info("关闭浏览器...")
    await state.ctx.storage_state(path=STATE_FILE)
    await state.ctx.close()
    await browser.close()
    await pw.stop()


app = FastAPI(title="Douyin Reply Server", lifespan=lifespan)


class ReplyRequest(BaseModel):
    video_id: str = "7653705106181466614"
    comment_id: str
    reply_text: str


@app.post("/reply")
async def reply_endpoint(req: ReplyRequest):
    async with state.lock:
        op_log: list[str] = [f"收到请求 video={req.video_id} comment={req.comment_id} text={req.reply_text!r}"]
        log.info(op_log[0])
        req_info = req.model_dump()
        try:
            await ensure_video_page(req.video_id, op_log)
            comment_item = await scroll_to_comment(req.comment_id, op_log)
            await do_reply(comment_item, req.reply_text, op_log)
            return {"ok": True, "message": f"已回复评论 {req.comment_id}"}
        except Exception as exc:
            report_dir = await save_error_report(req_info, op_log, exc)
            if isinstance(exc, PWTimeout):
                raise HTTPException(status_code=504, detail={
                    "error": f"操作超时: {exc}",
                    "report": report_dir,
                })
            elif isinstance(exc, RuntimeError):
                raise HTTPException(status_code=400, detail={
                    "error": str(exc),
                    "report": report_dir,
                })
            else:
                log.exception("未预期错误")
                raise HTTPException(status_code=500, detail={
                    "error": str(exc),
                    "report": report_dir,
                })


@app.get("/status")
async def status():
    return {
        "ok": True,
        "current_video": state.current_video,
        "page_url": state.page.url if state.page else None,
    }


@app.get("/login_status")
async def login_status_endpoint():
    """检查当前浏览器 session 的登录状态。"""
    return await check_login_status()


@app.get("/errors")
async def list_errors():
    """列出所有错误报告目录。"""
    if not ERROR_DIR.exists():
        return {"errors": []}
    reports = []
    for p in sorted(ERROR_DIR.iterdir(), reverse=True):
        if p.is_dir():
            report_file = p / "report.json"
            if report_file.exists():
                try:
                    data = json.loads(report_file.read_text(encoding="utf-8"))
                    reports.append({
                        "dir":        p.name,
                        "timestamp":  data.get("timestamp"),
                        "comment_id": data.get("request", {}).get("comment_id"),
                        "error_type": data.get("error_type"),
                        "error_msg":  data.get("error_msg"),
                        "screenshot": data.get("screenshot"),
                    })
                except Exception:
                    reports.append({"dir": p.name, "error": "report.json 解析失败"})
    return {"count": len(reports), "errors": reports}


# ── 登录辅助 ─────────────────────────────────────────────────────────────────

async def login_mode():
    log.info("=== 登录模式（storage_state 方案）===")
    log.info(f"Session 将保存到: {STATE_FILE}")

    pw = await async_playwright().start()
    browser = await pw.chromium.launch(headless=False, args=["--no-sandbox"])
    ctx = await browser.new_context(viewport={"width": 1440, "height": 900})
    page = await ctx.new_page()
    await page.goto("https://www.douyin.com", wait_until="domcontentloaded")

    print("\n[登录模式] 浏览器已打开 -> 请完成抖音登录（扫码/账密）")
    print("检测到登录成功后将自动保存 session 并退出...\n")

    for i in range(180):
        try:
            cookies = await ctx.cookies("https://www.douyin.com")
            found = {c["name"] for c in cookies if c["name"] in {"sessionid", "sid_guard", "uid_tt"}}
            if found:
                log.info(f"检测到登录 cookie: {found}")
                break
        except Exception:
            pass
        if i % 10 == 0:
            print(f"  等待登录... ({i}s)")
        await asyncio.sleep(1)
    else:
        print("超时未检测到登录，请重试")
        await ctx.close()
        await browser.close()
        await pw.stop()
        return

    await ctx.storage_state(path=STATE_FILE)
    log.info(f"Session 已保存到 {STATE_FILE}")
    await ctx.close()
    await browser.close()
    await pw.stop()
    print(f"\n登录完成！现在可以运行: python server.py")


# ── 入口 ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--login", action="store_true", help="首次登录模式")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8899)
    args = parser.parse_args()

    if args.login:
        asyncio.run(login_mode())
    else:
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
