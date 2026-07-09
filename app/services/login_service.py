"""登录相关服务。"""

import asyncio
import logging
import time
from datetime import datetime

from ..core import config
from ..core.browser import state
from .runtime import SESSION_COOKIES, login_state

log = logging.getLogger("douyin")


async def start_login(req) -> dict:
    if login_state["in_progress"]:
        return {
            "ok": False,
            "skipped": True,
            "msg": "已有登录会话进行中，请稍后查看 GET /login_status",
        }

    asyncio.create_task(
        run_login(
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


async def run_login(
    timeout_seconds: int,
    user_id: str = config.DEFAULT_USER_ID,
    force_new_account: bool = False,
) -> None:
    from playwright.async_api import async_playwright

    login_state.update({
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
        pw = await async_playwright().start()
        browser = None
        try:
            if force_new_account:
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
                if state.ctx is not None:
                    try:
                        await state.ctx.close()
                    except Exception:
                        pass
                    state.ctx = None
                    state.page = None
                    state.current_video = None
                login_state["message"] = (
                    f"已清空旧登录态 {msg_bak}。请在弹出窗口中显式退出旧账号后重新登录"
                )
                log.info(f"[login] {msg_bak}，启动空白窗口")

            browser = await pw.chromium.launch(headless=False, args=["--no-sandbox"])
            kw = {"viewport": {"width": 1440, "height": 900}}
            state_file = config.get_user_state_file(user_id)
            if not force_new_account and state_file.exists():
                kw["storage_state"] = str(state_file)
            ctx = await browser.new_context(**kw)
            page = await ctx.new_page()
            await page.goto("https://www.douyin.com", wait_until="domcontentloaded")
            login_state["message"] = (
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
                if force_new_account:
                    try:
                        await state.new_context()
                    except Exception as e:
                        log.warning(f"[login] 重建服务 context 失败（下次操作时会自动重建）: {e}")
                login_state.update({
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
                login_state.update({
                    "in_progress": False,
                    "finished_at": datetime.now().isoformat(),
                    "result": "timeout",
                    "message": f"等待 {timeout_seconds}s 未检测到登录，请重试 POST /login",
                })
                log.warning(f"[login] ⚠️ 登录超时（{timeout_seconds}s）")
        except Exception as e:
            login_state.update({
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


def cancel_login() -> dict:
    if not login_state["in_progress"]:
        return {"ok": False, "msg": "当前没有进行中的登录会话"}
    login_state.update({
        "in_progress": False,
        "finished_at": datetime.now().isoformat(),
        "result": "cancelled",
        "message": "用户手动取消",
    })
    log.info("[login] 用户手动取消")
    return {"ok": True, "msg": "已标记取消"}


async def login_mode(user_id: str = config.DEFAULT_USER_ID) -> None:
    from playwright.async_api import async_playwright

    state_file = config.get_user_state_file(user_id)
    state_file.parent.mkdir(parents=True, exist_ok=True)

    log.info("=== 登录模式 ===")
    log.info(f"Session 将保存到: {state_file}")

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

    await ctx.storage_state(path=str(state_file))
    log.info(f"Session 已保存到 {state_file}")
    await browser.close()
    await pw.stop()
    print("\n✅ 登录完成。现在可以: python -m app.server")
