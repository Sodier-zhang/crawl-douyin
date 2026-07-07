"""
探测 v3：完整流程演示
1. 进入 modal 视频
2. 关闭"是否保存登录信息"弹窗（trust-login-dialog-button-confirm）
3. 关闭推荐引导遮罩 recommend-guide-mask（ 若存在，点击其上的"我知道了"或遮罩本身）
4. 点击 feed-comment-icon 打开评论区
5. 探测评论容器
"""
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright

URL = "https://www.douyin.com/user/self?from_tab_name=main&modal_id=7656736892737703194"
OUT = Path("snapshots")
OUT.mkdir(exist_ok=True)


async def dismiss_login_dialog(page):
    """关闭 trust-login-dialog（是否保存登录信息？）"""
    try:
        btn = await page.wait_for_selector(".trust-login-dialog-button-confirm", timeout=4000)
        if btn and await btn.is_visible():
            await btn.click()
            print('[popup] 已关闭 trust-login-dialog（点击 保存）')
            await asyncio.sleep(1)
            return True
    except Exception:
        pass
    # 备用：点取消
    try:
        btn = await page.query_selector(".trust-login-dialog-button-cancel")
        if btn and await btn.is_visible():
            await btn.click()
            print('[popup] 已关闭 trust-login-dialog（点击 取消）')
            await asyncio.sleep(1)
            return True
    except Exception:
        pass
    print("[popup] 无 trust-login-dialog")
    return False


async def dismiss_guide_mask(page):
    """关闭 recommend-guide-mask（新手引导遮罩）"""
    mask = await page.query_selector('#douyin-web-recommend-guide-mask, [data-e2e="recommend-guide-mask"]')
    if not mask:
        print("[mask] 无 recommend-guide-mask")
        return False

    print("[mask] 检测到 recommend-guide-mask，尝试关闭...")
    await page.screenshot(path=str(OUT / "30_guide_mask.png"))
    (Path(OUT) / "30_guide_mask.html").write_text(await page.content(), encoding="utf-8")

    # 引导遮罩通常带"我知道了"/"下一步"/"完成"按钮；或遮罩本身可点击关闭
    candidates = [
        '#douyin-web-recommend-guide-mask button',
        '[data-e2e="recommend-guide-mask"] button',
        '#douyin-web-recommend-guide-mask [class*="close" i]',
        '#douyin-web-recommend-guide-mask [class*="confirm" i]',
        '#douyin-web-recommend-guide-mask [class*="know" i]',
        '#douyin-web-recommend-guide-mask [role="button"]',
        '#douyin-web-recommend-guide-mask',
    ]
    for sel in candidates:
        els = await page.query_selector_all(sel)
        for el in els:
            if await el.is_visible():
                try:
                    txt = (await el.inner_text())[:40]
                except Exception:
                    txt = ""
                print(f"  尝试点击 {sel} text={txt!r}")
                try:
                    await el.click(timeout=3000)
                    await asyncio.sleep(1)
                    # 检查是否还在
                    still = await page.query_selector('#douyin-web-recommend-guide-mask')
                    if still and await still.is_visible():
                        print(f"  仍然存在，继续尝试...")
                        continue
                    print(f"  ✅ mask 已通过 {sel} 关闭")
                    return True
                except Exception as e:
                    print(f"  点击失败: {e}")

    # 兜底：用 JS 隐藏
    await page.evaluate("""() => {
        const m = document.querySelector('#douyin-web-recommend-guide-mask, [data-e2e="recommend-guide-mask"]');
        if (m) m.style.display = 'none';
    }""")
    print("  ⚠️ 通过 JS 强制隐藏 mask")
    return True


async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=False, args=["--no-sandbox"])
        c = await b.new_context(storage_state="douyin_state.json", viewport={"width": 1440, "height": 900})
        p = await c.new_page()
        await p.goto(URL, wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(4)

        await dismiss_login_dialog(p)
        await dismiss_guide_mask(p)

        # 等待视频 feed
        await p.wait_for_selector('[data-e2e="feed-active-video"]', timeout=20000)
        print("[ok] feed-active-video 出现")

        await p.screenshot(path=str(OUT / "32_ready.png"))

        # 再次清理可能的弹窗/遮罩
        await dismiss_login_dialog(p)
        await dismiss_guide_mask(p)

        # 点击评论按钮
        await p.click('[data-e2e="feed-comment-icon"]', timeout=10000)
        print("[click] 已点击 feed-comment-icon")
        await asyncio.sleep(3)

        await p.screenshot(path=str(OUT / "33_comment_opened.png"))
        (Path(OUT) / "33_comment_opened.html").write_text(await p.content(), encoding="utf-8")

        # 探测评论容器
        e2e = await p.evaluate("""() => {
            const s = new Set();
            document.querySelectorAll('[data-e2e]').forEach(el => s.add(el.getAttribute('data-e2e')));
            return [...s].sort();
        }""")
        print("[probe] 打开评论后 data-e2e:", e2e)

        for sel in ['.comment-mainContent', '[data-e2e="comment-item"]']:
            n = await p.evaluate('() => document.querySelectorAll(`' + sel + '`).length')
            if n:
                print(f"[probe] {sel}: {n} 个")

        await b.close()


asyncio.run(main())
