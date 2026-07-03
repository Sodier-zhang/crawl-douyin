"""
探测 v2：进入 modal -> 截图 -> 找弹窗 -> 点评论按钮 -> 截图评论容器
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
        await asyncio.sleep(6)

        # 截图当前状态
        await p.screenshot(path=str(OUT / "20_entered.png"))
        (Path(OUT) / "20_entered.html").write_text(await p.content(), encoding="utf-8")
        print(f"[snap] 20_entered 已保存, url={p.url}")

        e2e = await p.evaluate("""() => {
            const s = new Set();
            document.querySelectorAll('[data-e2e]').forEach(el => s.add(el.getAttribute('data-e2e')));
            return [...s].sort();
        }""")
        print("[probe] 当前 data-e2e:", e2e)

        # 可见关闭类按钮
        btns = await p.evaluate("""() => {
            const out = [];
            const sel = 'button, [role="button"], [class*="close" i], [class*="cancel" i], '
                        + '[class*="confirm" i], [class*="guide" i], [class*="Notation" i], [aria-label*="关闭"]';
            document.querySelectorAll(sel).forEach(el => {
                const r = el.getBoundingClientRect();
                const st = window.getComputedStyle(el);
                if (st.display === 'none' || st.visibility === 'hidden' || r.width < 10 || r.height < 10) return;
                if (r.x < 0 || r.y < 0 || r.x > 1440 || r.y > 900) return;
                let txt = '';
                try { txt = (el.innerText || '').slice(0, 50); } catch(e) {}
                out.push({
                    tag: el.tagName,
                    cls: (el.getAttribute('class') || '').slice(0, 80),
                    aria: el.getAttribute('aria-label') || '',
                    text: txt,
                    x: Math.round(r.x), y: Math.round(r.y),
                    w: Math.round(r.width), h: Math.round(r.height),
                });
            });
            return out;
        }""")
        print(f"\n[probe] 可见按钮共 {len(btns)}：")
        for it in btns:
            if it['y'] > 850 and it['x'] < 1000:
                continue
            print(f"  <{it['tag']}> pos=({it['x']},{it['y']}) {it['w']}x{it['h']} "
                  f"cls={it['cls']!r} aria={it['aria']!r} text={it['text']!r}")

        # 评论按钮流程
        try:
            await p.wait_for_selector('[data-e2e="feed-active-video"]', timeout=20000)
            await p.click('[data-e2e="feed-comment-icon"]', timeout=10000)
            print("[click] 已点击 feed-comment-icon")
            await asyncio.sleep(3)
            await p.screenshot(path=str(OUT / "21_comment_opened.png"))
            (Path(OUT) / "21_comment_opened.html").write_text(await p.content(), encoding="utf-8")
            for sel in ['.comment-mainContent', '[data-e2e="comment-item"]']:
                n = await p.evaluate('() => document.querySelectorAll(`' + sel + '`).length')
                if n:
                    print(f"[probe] {sel}: {n}")
        except Exception as e:
            print(f"[err] 评论流程失败: {e}")
            await p.screenshot(path=str(OUT / "21_failed.png"))

        await b.close()


asyncio.run(main())
