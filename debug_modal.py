"""
调试脚本：打开 modal 页面，截图 + 导出完整 DOM 快照（HTML）供分析
- 处理可能的弹窗
- 探测评论按钮/评论容器
"""
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright

URL = "https://www.douyin.com/user/self?from_tab_name=main&modal_id=7656736892737703194"
OUT_DIR = Path("snapshots")
OUT_DIR.mkdir(exist_ok=True)


async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=False, args=["--no-sandbox"])
        c = await b.new_context(storage_state="douyin_state.json", viewport={"width": 1440, "height": 900})
        p = await c.new_page()

        print(f"[nav] {URL}")
        await p.goto(URL, wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(4)

        # 探测弹窗 / 登录面板
        login = await p.query_selector('[id^="login-full-panel"]')
        print(f"[probe] login_panel={bool(login)}")

        # 截图初始状态
        await p.screenshot(path=str(OUT_DIR / "01_initial.png"), full_page=False)
        html = await p.content()
        (OUT_DIR / "01_initial.html").write_text(html, encoding="utf-8")
        print(f"[snap] 01_initial 已保存 (html {len(html)} bytes)")

        # 尝试查找可能的关闭按钮 / 弹窗关闭
        candidates = [
            '.dy-account-close',
            '[aria-label*="关闭"]',
            '[aria-label*="Close"]',
            '.xgplayer-notation-close',
            'button:has-text("关闭")',
            '[class*="close"]',
        ]
        for sel in candidates:
            els = await p.query_selector_all(sel)
            if els:
                print(f"[probe] 候选关闭按钮 {sel}: 命中 {len(els)} 个")
                for i, el in enumerate(els[:3]):
                    box = await el.bounding_box()
                    vis = await el.is_visible()
                    text = (await el.inner_text())[:30] if vis else ""
                    print(f"   [{i}] visible={vis} box={box} text={text!r}")

        # 再等一会儿，看 modal 视频是否加载
        await asyncio.sleep(5)
        await p.screenshot(path=str(OUT_DIR / "02_after_wait.png"), full_page=False)
        html2 = await p.content()
        (OUT_DIR / "02_after_wait.html").write_text(html2, encoding="utf-8")

        # 探测评论区相关元素
        probes = [
            '.comment-mainContent',
            '[data-e2e="comment-item"]',
            '[data-e2e="feed-active-comment"]',
            '[data-e2e="video-comment-list"]',
            '[class*="comment"]',
            '[class*="Comment"]',
            'svg[class*="comment"]',
            '[data-e2e="video-sideBar"]',
            '[data-e2e="video-comment"]',
        ]
        for sel in probes:
            els = await p.query_selector_all(sel)
            if els:
                print(f"[probe] {sel}: {len(els)} 个")

        # 列出所有 [data-e2e] 属性
        e2e_attrs = await p.evaluate("""() => {
            const s = new Set();
            document.querySelectorAll('[data-e2e]').forEach(el => s.add(el.getAttribute('data-e2e')));
            return [...s].sort();
        }""")
        print(f"[probe] 所有 data-e2e 值：")
        for a in e2e_attrs:
            print(f"   - {a}")

        (OUT_DIR / "02_e2e_attrs.txt").write_text("\n".join(e2e_attrs), encoding="utf-8")

        await b.close()
        print("\n[done] 快照保存在 snapshots/ 目录")


asyncio.run(main())
