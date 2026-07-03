"""
批量回复测试 — 统计成功率

1. 先通过 /scrape_comments 让 server 返回当前页面的评论 ID 列表
2. 依次对每条评论发 POST /reply，记录耗时和成功/失败
3. 打印汇总

用法：
  python test_success_rate.py [--count 5] [--text "wow"]
"""

import argparse
import asyncio
import json
import sys
import time
import httpx
from playwright.async_api import async_playwright

# Windows GBK 终端兼容
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

VIDEO_ID = "7653705106181466614"
SERVER   = "http://localhost:8899"

# ── 第一步：抓评论 ID ──────────────────────────────────────────────────────────

async def scrape_comment_ids(n: int) -> list[str]:
    """用独立 Playwright 实例（无 login 态也能看到评论 ID）从页面抓 tooltip_xxx。
    实际上复用 server 的 /scrape 端点更干净，但 server 没有，所以直接读 DOM。
    """
    print(f"[scrape] 从视频 {VIDEO_ID} 抓取评论 ID...")
    ids: list[str] = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        ctx = await browser.new_context(
            storage_state="douyin_state.json",
            viewport={"width": 1440, "height": 900},
        )
        page = await ctx.new_page()
        await page.goto(f"https://www.douyin.com/video/{VIDEO_ID}", wait_until="domcontentloaded", timeout=30_000)

        # 等评论区出现
        try:
            await page.wait_for_selector(".comment-mainContent", timeout=20_000)
            await page.wait_for_selector('[data-e2e="comment-item"]', timeout=20_000)
        except Exception as e:
            print(f"[scrape] 评论区未出现: {e}")
            await browser.close()
            return []

        # 滚动几次加载更多
        for _ in range(4):
            await page.evaluate("""() => {
                const c = document.querySelector('.comment-mainContent');
                if (c) c.scrollTop += 900;
            }""")
            await asyncio.sleep(1.5)
            # 收集已出现的 ID
            handles = await page.query_selector_all('[id^="tooltip_"]')
            for h in handles:
                cid = (await h.get_attribute("id") or "").replace("tooltip_", "").strip()
                if cid and cid not in ids:
                    ids.append(cid)
            if len(ids) >= n:
                break

        await browser.close()

    print(f"[scrape] 共抓到 {len(ids)} 个评论 ID")
    return ids[:n]


# ── 第二步：逐条回复 + 统计 ───────────────────────────────────────────────────

async def run_tests(comment_ids: list[str], reply_text: str):
    results = []
    async with httpx.AsyncClient(timeout=60) as client:
        for i, cid in enumerate(comment_ids, 1):
            payload = {
                "video_id":   VIDEO_ID,
                "comment_id": cid,
                "reply_text": reply_text,
            }
            print(f"\n[{i}/{len(comment_ids)}] 回复评论 {cid} ...")
            t0 = time.time()
            try:
                resp = await client.post(f"{SERVER}/reply", json=payload)
                elapsed = time.time() - t0
                if resp.status_code == 200:
                    print(f"  ✅ 成功  ({elapsed:.1f}s)")
                    results.append({"cid": cid, "ok": True,  "elapsed": elapsed, "detail": resp.json()})
                else:
                    detail = resp.json().get("detail", resp.text)
                    print(f"  ❌ HTTP {resp.status_code}: {detail}  ({elapsed:.1f}s)")
                    results.append({"cid": cid, "ok": False, "elapsed": elapsed, "detail": detail})
            except Exception as e:
                elapsed = time.time() - t0
                print(f"  ❌ 异常: {e}  ({elapsed:.1f}s)")
                results.append({"cid": cid, "ok": False, "elapsed": elapsed, "detail": str(e)})

            # 每条之间留 2s，避免抖音频率限制
            if i < len(comment_ids):
                await asyncio.sleep(2)

    # ── 汇总 ──
    ok    = [r for r in results if r["ok"]]
    fail  = [r for r in results if not r["ok"]]
    total = len(results)
    print("\n" + "="*50)
    print(f"  总计: {total}  ✅ 成功: {len(ok)}  ❌ 失败: {len(fail)}")
    print(f"  成功率: {len(ok)/total*100:.0f}%")
    if ok:
        avg = sum(r["elapsed"] for r in ok) / len(ok)
        print(f"  平均耗时（成功）: {avg:.1f}s")
    if fail:
        print("\n  失败详情:")
        for r in fail:
            print(f"    评论 {r['cid']}: {r['detail']}")
    print("="*50)

    # 保存结果
    with open("test_results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print("  结果已保存到 test_results.json")


# ── 入口 ─────────────────────────────────────────────────────────────────────

async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=5,   help="测试评论数量")
    parser.add_argument("--text",  default="wow",         help="回复内容")
    args = parser.parse_args()

    # 检查 server 在线
    try:
        r = httpx.get(f"{SERVER}/status", timeout=5)
        print(f"[status] server OK: {r.json()}")
    except Exception as e:
        print(f"❌ server 未启动: {e}")
        return

    comment_ids = await scrape_comment_ids(args.count)
    if not comment_ids:
        print("❌ 未抓到评论 ID，退出")
        return

    print(f"\n将测试 {len(comment_ids)} 条评论，回复内容: {args.text!r}")
    await run_tests(comment_ids, args.text)


if __name__ == "__main__":
    asyncio.run(main())
