"""
交互式探测：进入 modal 后，列出视频播放器区域的可点击按钮（特别是评论入口）
并尝试关闭可能的弹窗
"""
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright

URL = "https://www.douyin.com/user/self?from_tab_name=main&modal_id=7656736892737703194"
OUT = Path("snapshots")
OUT.mkdir(exist_ok=True)


async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=False, args=["--no-sandbox"])
        c = await b.new_context(storage_state="douyin_state.json", viewport={"width": 1440, "height": 900})
        p = await c.new_page()
        await p.goto(URL, wait_until="domcontentloaded", timeout=30000)

        # 等待视频 feed 加载
        await p.wait_for_selector('[data-e2e="feed-active-video"]', timeout=20000)
        print("[ok] feed-active-video 出现")
        await asyncio.sleep(3)

        # 步骤 1：查找并关闭"潜在弹窗"
        # 抖音 modal 进入后常见的弹窗：登录引导、青少年模式、活动弹窗
        popup_candidates = [
            '[class*="modal"] [class*="close"]',
            '[class*="dialog"] [class*="close"]',
            '[class*="Cancel"]',
            '[class*="confirm"]',
            'button:has-text("不感兴趣")',
            'button:has-text("关闭")',
            'button:has-text("取消")',
            '[aria-label*="关闭"]',
            '.dy-account-close',
        ]
        for sel in popup_candidates:
            els = await p.query_selector_all(sel)
            for el in els:
                if await el.is_visible():
                    box = await el.bounding_box()
                    txt = (await el.inner_text())[:40] if False else ""
                    try:
                        txt = (await el.inner_text())[:40]
                    except Exception:
                        txt = "<no-text>"
                    print(f"[popup] 命中 {sel} visible box={box} text={txt!r}")
                    # 不自动点，先观察
                    await p.screenshot(path=str(OUT / "10_popup_candidate.png"))

        # 截图当前状态
        await p.screenshot(path=str(OUT / "10_feed_loaded.png"), full_page=False)
        html = await p.content()
        (OUT / "10_feed_loaded.html").write_text(html, encoding="utf-8")

        # 列出 feed-active-video 内所有可点击元素 / button / svg
        info = await p.evaluate("""() => {
            const root = document.querySelector('[data-e2e="feed-active-video"]') || document.body;
            const out = [];
            const seen = new Set();
            root.querySelectorAll('*').forEach(el => {
                const isClickable = el.tagName === 'BUTTON' || el.tagName === 'A' ||
                    el.getAttribute('role') === 'button' || el.tagName === 'svg' ||
                    el.getAttribute('data-e2e');
                if (!isClickable) return;
                const r = el.getBoundingClientRect();
                if (r.width < 5 || r.height < 5) return;
                const key = `${el.tagName}|${el.getAttribute('data-e2e')||''}|${el.getAttribute('class')||''}|${Math.round(r.x)},${Math.round(r.y)}`;
                if (seen.has(key)) return;
                seen.add(key);
                out.push({
                    tag: el.tagName,
                    e2e: el.getAttribute('data-e2e') || '',
                    cls: (el.getAttribute('class') || '').slice(0, 60),
                    aria: el.getAttribute('aria-label') || '',
                    text: (el.innerText || '').slice(0, 40),
                    x: Math.round(r.x), y: Math.round(r.y),
                    w: Math.round(r.width), h: Math.round(r.height),
                });
            });
            return out;
        }""")
        print(f"\n[probe] feed-active-video 内可点击元素 {len(info)} 个：")
        for it in info:
            print(f"  <{it['tag']}> e2e={it['e2e']!r} aria={it['aria']!r} text={it['text']!r} "
                  f"pos=({it['x']},{it['y']}) size={it['w']}x{it['h']} cls={it['cls']}")

        # 单独找评论区按钮（通常带 comment 图标，位于视频右下）
        comment_btns = await p.evaluate("""() => {
            const out = [];
            document.querySelectorAll('[data-e2e="feed-active-video"] *').forEach(el => {
                const txt = (el.getAttribute('data-e2e') || '') + ' ' + (el.getAttribute('class') || '') + ' ' + (el.getAttribute('aria-label') || '');
                if (/comment|评论/.test(txt)) {
                    const r = el.getBoundingClientRect();
                    if (r.width > 5) {
                        out.push({
                            tag: el.tagName,
                            e2e: el.getAttribute('data-e2e') || '',
                            cls: (el.getAttribute('class') || '').slice(0, 80),
                            aria: el.getAttribute('aria-label') || '',
                            x: Math.round(r.x), y: Math.round(r.y),
                            w: Math.round(r.width), h: Math.round(r.height),
                        });
                    }
                }
            });
            return out;
        }""")
        print(f"\n[probe] comment 相关元素：")
        for it in comment_btns:
            print(f"  <{it['tag']}> e2e={it['e2e']!r} aria={it['aria']!r} pos=({it['x']},{it['y']}) size={it['w']}x{it['h']} cls={it['cls']}")

        await b.close()


asyncio.run(main())
