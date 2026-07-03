"""
探测 v4：点击 feed-comment-icon 后，分析 comment-item 内的可点击元素（特别是 reply 按钮）
"""
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright

URL = "https://www.douyin.com/user/self?from_tab_name=main&modal_id=7656736892737703194"
OUT = Path("snapshots")


async def main():
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=False, args=["--no-sandbox"])
        c = await b.new_context(storage_state="douyin_state.json", viewport={"width": 1440, "height": 900})
        p = await c.new_page()
        await p.goto(URL, wait_until="domcontentloaded", timeout=30000)
        await p.wait_for_selector('[data-e2e="feed-active-video"]', timeout=20000)

        # 清理 mask
        mask = await p.query_selector('#douyin-web-recommend-guide-mask')
        if mask and await mask.is_visible():
            btn = await p.query_selector('#douyin-web-recommend-guide-mask button')
            if btn:
                await btn.click()
                await asyncio.sleep(1)

        # 点开评论
        await p.click('[data-e2e="feed-comment-icon"]')
        await asyncio.sleep(3)

        # 找第一个 comment-item
        items = await p.query_selector_all('[data-e2e="comment-item"]')
        print(f"[probe] 找到 {len(items)} 条评论")
        if not items:
            await b.close()
            return
        item = items[0]

        # 列出该条评论内的可点击元素
        info = await item.evaluate("""el => {
            const out = [];
            el.querySelectorAll('*').forEach(child => {
                const r = child.getBoundingClientRect();
                if (r.width < 5 || r.height < 5) return;
                const tag = child.tagName;
                const isClickable = tag === 'BUTTON' || tag === 'A' ||
                    child.getAttribute('role') === 'button' ||
                    child.className && /reply|btn|Btn|click|action/i.test(child.className);
                if (!isClickable) return;
                let txt = '';
                try { txt = (child.innerText || '').slice(0, 40); } catch(e) {}
                out.push({
                    tag,
                    cls: (child.getAttribute('class') || '').slice(0, 80),
                    e2e: child.getAttribute('data-e2e') || '',
                    aria: child.getAttribute('aria-label') || '',
                    text: txt,
                    x: Math.round(r.x), y: Math.round(r.y),
                    w: Math.round(r.width), h: Math.round(r.height),
                });
            });
            return out;
        }""")
        print(f"\n[probe] 第一条评论内的可点击元素：")
        for it in info:
            print(f"  <{it['tag']}> e2e={it['e2e']!r} aria={it['aria']!r} text={it['text']!r} "
                  f"pos=({it['x']},{it['y']}) size={it['w']}x{it['h']} cls={it['cls']}")

        # 特别找含"回复"文字的元素
        print("\n[probe] 找'回复'文字所在元素：")
        reply_els = await p.evaluate("""() => {
            const items = document.querySelectorAll('[data-e2e="comment-item"]');
            const out = [];
            items.forEach((item, idx) => {
                item.querySelectorAll('*').forEach(el => {
                    let txt = '';
                    try { txt = (el.innerText || '').trim(); } catch(e) {}
                    if (txt === '回复') {
                        const r = el.getBoundingClientRect();
                        out.push({
                            comment_idx: idx,
                            tag: el.tagName,
                            cls: (el.getAttribute('class') || '').slice(0, 100),
                            parentCls: (el.parentElement?.getAttribute('class') || '').slice(0, 100),
                            x: Math.round(r.x), y: Math.round(r.y),
                        });
                    }
                });
            });
            return out;
        }""")
        for it in reply_els:
            print(f"  评论{it['comment_idx']} <{it['tag']}> pos=({it['x']},{it['y']}) "
                  f"cls={it['cls']!r} parentCls={it['parentCls']!r}")

        await p.screenshot(path=str(OUT / "50_comment_items.png"))
        await b.close()


asyncio.run(main())
