"""
在抖音 Modal 页面对评论进行回复（批量）

用法：
  python reply_modal.py [--text "回复内容"] [--limit N]

- 从 test_results.json 加载评论 ID 列表
- 打开 https://www.douyin.com/user/self?...&modal_id=<VIDEO_ID>
- 依次查找每条评论并回复
- 复用 douyin_state.json 登录态
"""

import argparse
import asyncio
import json
import random
import sys
import time
from pathlib import Path

from playwright.async_api import async_playwright, TimeoutError as PWTimeout

# Windows GBK 终端兼容
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# ── 配置 ────────────────────────────────────────────────────────────────────

STATE_FILE   = Path(__file__).parent / "douyin_state.json"
TEST_FILE    = Path(__file__).parent / "test_results.json"
RESULTS_FILE = Path(__file__).parent / "reply_modal_results.json"
SNAPSHOT_DIR = Path(__file__).parent / "snapshots"   # DOM/截图快照目录

VIDEO_ID = "7656736892737703194"
MODAL_URL = (
    f"https://www.douyin.com/user/self?from_tab_name=main&modal_id={VIDEO_ID}"
)

OP_TIMEOUT   = 15_000   # 单步操作超时 ms
NAV_TIMEOUT  = 30_000   # 导航超时 ms
MAX_SCROLLS  = 12       # 找评论最大滚动次数

# ── 防风控参数 ────────────────────────────────────
# 抖音对高频/重复操作的自动评论拦截很敏感。以下参数用于模拟真人节奏。
# 当发送后出现 #uc-second-verify （滑块/短信验证）即被视为'已被风控'，会立即中止会话。
ANTI = {
    # 单会话上限：超过则不推荐继续，避免账号被进一步限制
    "session_max":      5,
    # 每条回复之间的随机间隔（秒）
    "interval_min":     30,
    "interval_max":     90,
    # 进入页面/打开评论区后的'挂机'时间（秒）—— 模拟先看看视频再评论
    "warmup_min":       8,
    "warmup_max":       20,
    # keyboard.type 的抖动范围（ms/字符）
    "type_delay_min":   60,
    "type_delay_max":   160,
    # 点击前 hover 的随机时长（ms）
    "hover_min":        300,
    "hover_max":        1200,
    # 文案候选池（随机选一个，避免全部相同）
    "reply_pool": [
        "已收到，感谢评论！",
        "感谢评论，已记录您的反馈～",
        "谢谢留言，后续会参考您的建议",
        "很不错的视角，感谢分享",
        "感谢支持，会持续优化",
        "收到，谢谢您的反馈",
    ],
}

# 选择器（与 server.py 保持一致 + modal 专用补充）
SEL = {
    "comment_main": ".comment-mainContent",
    "comment_item": '[data-e2e="comment-item"]',
    # modal 视频右侧评论入口（侧边栏图标按钮）
    "feed_comment_icon": '[data-e2e="feed-comment-icon"]',
    "feed_active_video": '[data-e2e="feed-active-video"]',
    "reply_btn":    ".LpRGQ4Gi",
    "editor":       ".public-DraftEditor-content",
    "placeholder":  '[id^="placeholder-"]',
    "send_btn":     ".f5hSYimo.siaMKBB_",
    "login_panel":  '[id^="login-full-panel"]',
    # 进入视频后的弹窗/遮罩
    "login_dialog_confirm": ".trust-login-dialog-button-confirm",
    "login_dialog_cancel":  ".trust-login-dialog-button-cancel",
    "guide_mask":            '#douyin-web-recommend-guide-mask, [data-e2e="recommend-guide-mask"]',
    # modal 模式：点击 reply 后，顶部提示 “回复@xxx: ...” 的容器（独立页不存在）
    "modal_reply_target":    '.comment-input-container .PPsJmqBy',
    # 风控二次验证弹窗（滑块/短信验证）—— 出现即立即中止
    "second_verify":         '#uc-second-verify, .second-verify-mask',
}


# ── 工具：DOM/截图快照 ──────────────────────────────────────────────────────

async def take_snapshot(page, name: str, *, html: bool = True, screenshot: bool = True) -> dict:
    """保存网页 DOM 快照 + 截图到 snapshots/ 目录，供事后分析报错。

    返回 {"screenshot": path|None, "html": path|None}
    """
    SNAPSHOT_DIR.mkdir(exist_ok=True)
    result = {"screenshot": None, "html": None}
    try:
        if screenshot:
            p = SNAPSHOT_DIR / f"{name}.png"
            await page.screenshot(path=str(p), full_page=False)
            result["screenshot"] = str(p)
        if html:
            p = SNAPSHOT_DIR / f"{name}.html"
            p.write_text(await page.content(), encoding="utf-8")
            result["html"] = str(p)
        print(f"[snap] 已保存快照 {name}")
    except Exception as e:
        print(f"[snap][warn] 保存快照失败 {name}: {e}")
    return result


# ── 防风控辅助 ────────────────────────────────────────────────────────────────

class SecondVerifyError(RuntimeError):
    """检测到二次验证（滑块/短信）—— 已被风控，必须中止。"""


async def detect_second_verify(page) -> bool:
    """检查页面是否出现 #uc-second-verify / second-verify-mask。"""
    try:
        el = await page.query_selector(SEL["second_verify"])
        return bool(el and await el.is_visible())
    except Exception:
        return False


async def human_click(page, element, *, label: str = "element") -> None:
    """模拟真人点击：先 hover 停 0.3–1.2s，再点击。"""
    try:
        await element.hover()
    except Exception:
        pass
    await asyncio.sleep(random.uniform(ANTI["hover_min"], ANTI["hover_max"]) / 1000)
    await element.click()
    print(f"[click] 已点击 {label}")


def pick_reply_text(explicit: str | None) -> str:
    """返回回复文案：优先使用外部指定，否则从候选池随机抽取。"""
    if explicit:
        return explicit
    return random.choice(ANTI["reply_pool"])


# ── modal 弹窗处理 ────────────────────────────────────────────────────────────

async def dismiss_login_dialog(page) -> bool:
    """关闭'是否保存登录信息？'弹窗（trust-login-dialog）。"""
    # 优先点击'保存'
    for sel in (SEL["login_dialog_confirm"], SEL["login_dialog_cancel"]):
        try:
            btn = await page.query_selector(sel)
            if btn and await btn.is_visible():
                await btn.click()
                print(f"[popup] 已关闭 trust-login-dialog: {sel}")
                await asyncio.sleep(0.8)
                return True
        except Exception:
            pass
    return False


async def dismiss_guide_mask(page) -> bool:
    """关闭'新手引导遮罩'（recommend-guide-mask）。

    mask 出现时会拦截评论图标的点击事件。查找其内部的按钮（通常'我知道了'）并点击。
    兜底：JS 强制隐藏 mask（避免点不掉时无法继续）。
    """
    mask_sel = SEL["guide_mask"]
    mask = await page.query_selector(mask_sel)
    if not mask:
        return False

    try:
        visible = await mask.is_visible()
    except Exception:
        visible = True
    if not visible:
        return False

    print("[mask] 检测到 recommend-guide-mask，尝试关闭...")
    # 选 mask 内的按钮 / 关闭元素
    for sel in (
        '#douyin-web-recommend-guide-mask button',
        '[data-e2e="recommend-guide-mask"] button',
        '#douyin-web-recommend-guide-mask [class*="close" i]',
        '#douyin-web-recommend-guide-mask [role="button"]',
    ):
        els = await page.query_selector_all(sel)
        for el in els:
            if not await el.is_visible():
                continue
            try:
                await el.click(timeout=3000)
                await asyncio.sleep(0.8)
                still = await page.query_selector(mask_sel)
                if not still or not await still.is_visible():
                    print(f"[mask] ✅ 已通过 {sel} 关闭")
                    return True
            except Exception:
                pass

    # 兜底：JS 隐藏
    await page.evaluate(
        """() => {
            document.querySelectorAll('#douyin-web-recommend-guide-mask, [data-e2e="recommend-guide-mask"]')
                .forEach(m => m.style.display = 'none');
        }"""
    )
    print("[mask] ⚠️ 通过 JS 强制隐藏 mask")
    return True


# ── 工具：加载测试用例 ────────────────────────────────────────────────────────────

def load_comment_ids(limit: int | None = None) -> list[dict]:
    """从 test_results.json 读取测试用例，返回 [{'cid': ..., 'text':...}, ...]"""
    if not TEST_FILE.exists():
        raise FileNotFoundError(f"测试用例文件不存在: {TEST_FILE}")

    data = json.loads(TEST_FILE.read_text(encoding="utf-8"))
    cases = []
    for item in data:
        cid = str(item.get("cid") or item.get("comment_id") or "").strip()
        if cid:
            cases.append({"cid": cid})
    if limit:
        cases = cases[:limit]
    print(f"[load] 从 {TEST_FILE.name} 加载了 {len(cases)} 条测试用例")
    return cases


async def scrape_visible_comment_ids(page, limit: int | None = None) -> list[str]:
    """抓取当前视频已加载的所有评论 ID（自动滚动加载更多，上限 MAX_SCROLLS 次）。

    用于 `--auto` 模式：不依赖 test_results.json，直接对当前视频可见评论进行回复。
    """
    print("[scrape] 开始抓取当前视频的评论 ID...")
    seen: list[str] = []
    seen_set: set[str] = set()
    for i in range(MAX_SCROLLS):
        cur_ids = await page.evaluate("""() => {
            const ids = [];
            document.querySelectorAll('[id^="tooltip_"]').forEach(el => {
                const id = (el.id || '').replace('tooltip_', '').trim();
                if (id) ids.push(id);
            });
            return ids;
        }""")
        new_count = 0
        for cid in cur_ids:
            if cid not in seen_set:
                seen_set.add(cid)
                seen.append(cid)
                new_count += 1
        print(f"[scrape] 第 {i+1} 轮：新增 {new_count}，累计 {len(seen)} 条")
        if limit and len(seen) >= limit:
            break
        if new_count == 0 and i > 0:
            print("[scrape] 无新增评论，停止滚动")
            break
        await page.evaluate("""() => {
            const c = document.querySelector('.comment-mainContent');
            if (c) c.scrollTop += 900;
            else window.scrollBy(0, 900);
        }""")
        await asyncio.sleep(1.2)

    result = seen[:limit] if limit else seen
    print(f"[scrape] ✅ 共抓到 {len(result)} 条评论 ID")
    return result


# ── 核心浏览器逻辑 ──────────────────────────────────────────────────────────

async def wait_comment_section(page):
    """Modal 完整流程：
      1. 等待视频 feed 加载
      2. 关闭'是否保存登录信息'弹窗
      3. 关闭'新手引导遮罩'（会拦截点击）
      4. 点击视频右侧'评论'图标按钮展开评论区
      5. 等待 .comment-mainContent / [data-e2e='comment-item'] 出现
    """
    print("[page] 等待视频 feed 加载...")
    # 登录弹窗可能会随页面出现，最多退避等待 10s
    for _ in range(10):
        if await page.query_selector(SEL["login_panel"]):
            raise RuntimeError("检测到登录弹窗 — 请重新登录：python server.py --login")
        if await page.query_selector(SEL["feed_active_video"]):
            break
        await asyncio.sleep(1)

    await page.wait_for_selector(SEL["feed_active_video"], timeout=NAV_TIMEOUT)
    print("[page] feed-active-video 已出现")

    # 1. 处理首次进入的弹窗
    await dismiss_login_dialog(page)
    await dismiss_guide_mask(page)

    # 2. 点击评论图标按钮展开评论区
    try:
        await page.click(SEL["feed_comment_icon"], timeout=OP_TIMEOUT)
        print("[click] 已点击 feed-comment-icon")
    except Exception as e:
        # 可能是 mask 拦截，再试一次
        print(f"[warn] 点击评论图标失败，重试一次: {e}")
        await dismiss_guide_mask(page)
        await page.click(SEL["feed_comment_icon"], timeout=OP_TIMEOUT)

    # 3. 等待评论容器与评论项出现
    try:
        await page.wait_for_selector(SEL["comment_main"], timeout=NAV_TIMEOUT, state="attached")
    except PWTimeout:
        print("[page] .comment-mainContent 未出现，直接等待评论项...")
    await page.wait_for_selector(SEL["comment_item"], timeout=NAV_TIMEOUT)
    print("[page] ✅ 评论区已加载")


async def find_comment(page, comment_id: str):
    """在评论列表中定位指定 ID 的评论，找不到则滚动加载。"""
    anchor_sel = f"#tooltip_{comment_id}"
    seen_ids: set[str] = set()
    for i in range(MAX_SCROLLS):
        anchor = await page.query_selector(anchor_sel)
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
                print(f"[find] 找到评论 {comment_id}（滚动 {i} 次）")
                return el

        # 收集当前页面上出现的评论 ID，便于诊断
        cur_ids = await page.evaluate("""() => {
            const ids = [];
            document.querySelectorAll('[id^="tooltip_"]').forEach(el => {
                const id = (el.id || '').replace('tooltip_', '').trim();
                if (id) ids.push(id);
            });
            return ids;
        }""")
        for cid in cur_ids:
            seen_ids.add(cid)

        print(f"[find] 第 {i+1} 次滚动加载评论... (已见 {len(seen_ids)} 条)") 
        await page.evaluate("""() => {
            const c = document.querySelector('.comment-mainContent');
            if (c) c.scrollTop += 900;
            else window.scrollBy(0, 900);
        }""")
        await asyncio.sleep(1.2)

    raise RuntimeError(
        f"找不到评论 {comment_id}（已滚动 {MAX_SCROLLS} 次，页面共见过 {len(seen_ids)} 条评论）"
    )


async def do_reply(page, comment_item, reply_text: str) -> None:
    """对指定评论元素执行回复（包含防风控节奏：hover + 随机打字抖动）。"""
    await comment_item.scroll_into_view_if_needed()
    await asyncio.sleep(random.uniform(0.5, 1.5))

    reply_btn = await comment_item.query_selector(SEL["reply_btn"])
    if not reply_btn:
        raise RuntimeError('未找到"回复"按钮（选择器可能已变更）')
    await human_click(page, reply_btn, label="回复按钮")

    # 验证回复目标已建立（同时兼容独立页和 modal）
    #   · 独立页：[id^="placeholder-"] 的文本会包含 '回复@'
    #   · modal : 顶部提示容器 .comment-input-container .PPsJmqBy 的文本为 '回复@xxx: ...'
    await page.wait_for_function(
        """() => {
            const ph = document.querySelector('[id^="placeholder-"]');
            if (ph && ph.textContent && ph.textContent.includes('回复@')) return true;
            const tgt = document.querySelector('.comment-input-container .PPsJmqBy');
            return !!(tgt && tgt.textContent && tgt.textContent.includes('回复@'));
        }""",
        timeout=OP_TIMEOUT,
    )
    target_text = ""
    try:
        target_text = await page.eval_on_selector(
            SEL["modal_reply_target"], "el => el.textContent.trim()"
        )
    except Exception:
        try:
            target_text = await page.eval_on_selector(
                SEL["placeholder"], "el => el.textContent.trim()"
            )
        except Exception:
            pass
    print(f"[reply] 回复目标: {target_text}")

    editor = await page.query_selector(SEL["editor"])
    if not editor:
        raise RuntimeError("未找到 Draft.js 编辑器")
    await editor.click()
    # 随机打字延迟，模拟人类节奏
    type_delay = random.randint(ANTI["type_delay_min"], ANTI["type_delay_max"])
    await page.keyboard.type(reply_text, delay=type_delay)
    print(f"[reply] 已输入: {reply_text!r} (delay={type_delay}ms)")

    send_btn = await page.wait_for_selector(SEL["send_btn"], state="visible", timeout=OP_TIMEOUT)
    await asyncio.sleep(random.uniform(0.4, 1.2))
    await send_btn.click()
    print("[reply] 已点击发送按钮")

    # 发送后立即检查风控：出现二次验证即中止
    await asyncio.sleep(0.8)
    if await detect_second_verify(page):
        await take_snapshot(page, f"blocked_second_verify_{int(time.time())}")
        raise SecondVerifyError(
            "检测到二次验证弹窗 (#uc-second-verify) — 账号已被风控，主动中止会话。"
            "建议：暂停几小时/重启网络后再试，并降低发送频率。"
        )

    # 等待编辑器清空（表示发送成功）
    try:
        await page.wait_for_function(
            """() => {
                const ed = document.querySelector('.public-DraftEditor-content');
                return !ed || ed.textContent.trim() === '';
            }""",
            timeout=OP_TIMEOUT,
        )
    except PWTimeout:
        # modal 下偶发不清空，但没出现验证即认为成功
        if not await detect_second_verify(page):
            print("[reply] ⚠️编辑器未清空但未出现验证，按成功处理")
        else:
            raise SecondVerifyError("发送后出现二次验证，已中止")
    print("[reply] ✅ 回复发送成功")


# ── 主流程 ──────────────────────────────────────────────────────────────────

async def main():
    parser = argparse.ArgumentParser(description="抖音 Modal 评论回复工具")
    parser.add_argument(
        "--text",  default=None,
        help="回复内容（留空则从随机文案池抽取，可降低风控概率）",
    )
    parser.add_argument("--limit", type=int, default=None,      help="限制处理条数")
    parser.add_argument("--headless", action="store_true",      help="无头模式")
    parser.add_argument(
        "--auto", action="store_true",
        help="自动模式：抓取当前视频可见评论后回复（不依赖 test_results.json）",
    )
    args = parser.parse_args()

    if not STATE_FILE.exists():
        raise SystemExit(f"未找到登录态文件 {STATE_FILE}，请先: python server.py --login")

    if args.auto:
        # 自动模式：稍后在浏览器内调用 scrape_visible_comment_ids
        cases: list[dict] = []
        print("[main] 自动模式：将在打开页面后抓取评论 ID")
    else:
        cases = load_comment_ids(args.limit)
        if not cases:
            raise SystemExit("没有测试用例可执行（可用 --auto 自动抓取）")

    print(f"[main] 目标 URL: {MODAL_URL}")
    print(f"[main] 回复内容: {args.text}")
    print(f"[main] 待处理数量: {len(cases)}\n")

    results = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=args.headless, args=["--no-sandbox"])
        ctx = await browser.new_context(
            storage_state=str(STATE_FILE),
            viewport={"width": 1440, "height": 900},
        )
        page = await ctx.new_page()

        # 打开 modal 页
        print(f"[nav] 打开 {MODAL_URL}")
        await page.goto(MODAL_URL, wait_until="domcontentloaded", timeout=NAV_TIMEOUT)
        await asyncio.sleep(2)  # 让 modal 充分渲染
        try:
            await wait_comment_section(page)
        except Exception as e:
            await take_snapshot(page, "entry_comments_failed")
            raise

        # 防风控 warmup：模拟先看一会儿视频再评论
        warmup = random.uniform(ANTI["warmup_min"], ANTI["warmup_max"])
        print(f"[anti] warmup {warmup:.1f}s （模拟观看...）")
        await asyncio.sleep(warmup)
        await take_snapshot(page, "entry_comments_ready")

        # 自动模式：等到评论区打开后再抓 ID
        if args.auto:
            ids = await scrape_visible_comment_ids(page, args.limit)
            cases = [{"cid": cid} for cid in ids]
            if not cases:
                print("[main] 当前视频无可见评论，退出")
                await browser.close()
                return

        print(f"[main] 目标 URL: {MODAL_URL}")
        print(f"[main] 文案模式: {'固定' if args.text else '随机'}->{args.text or '<<<随机池>>>'}")
        print(f"[main] 待处理数量: {len(cases)}  (会话上限 {ANTI['session_max']})\n")

        # 防风控：单会话上限，防止进一步触发风控
        effective_max = min(len(cases), ANTI["session_max"])
        if effective_max < len(cases):
            print(f"[anti] 实际处理 {effective_max} 条（达到 session_max={ANTI['session_max']}）")

        for i, case in enumerate(cases[:effective_max], 1):
            cid = case["cid"]
            # 每次操作前：清掉弹窗/遮罩，检查风控
            await dismiss_login_dialog(page)
            await dismiss_guide_mask(page)
            if await detect_second_verify(page):
                print("[anti] ⚠️检测到二次验证弹窗，提前中止本会话")
                await take_snapshot(page, f"blocked_{int(time.time())}")
                break
            print(f"\n===== [{i}/{effective_max}] 评论 {cid} =====")
            # 文案（未指定则随机）
            this_text = pick_reply_text(args.text)
            t0 = time.time()
            try:
                comment_item = await find_comment(page, cid)
                await do_reply(page, comment_item, this_text)
                results.append({
                    "cid": cid, "ok": True, "elapsed": round(time.time() - t0, 2),
                    "message": "回复成功", "reply_text": this_text,
                })
            except SecondVerifyError as e:
                # 风控中止：保存快照，立即退出（不继续下一条）
                snap = await take_snapshot(page, f"blocked_{cid}_{int(time.time())}")
                print(f"[blocked] ⛔ {e}")
                results.append({
                    "cid": cid, "ok": False, "elapsed": round(time.time() - t0, 2),
                    "error": str(e), "type": "SecondVerifyError",
                    "screenshot": snap.get("screenshot"),
                    "html_snapshot": snap.get("html"),
                    "page_url": page.url,
                })
                break
            except Exception as e:
                snap = await take_snapshot(page, f"error_modal_{cid}_{int(time.time())}")
                print(f"[error] ❌ {type(e).__name__}: {e}")
                results.append({
                    "cid": cid, "ok": False, "elapsed": round(time.time() - t0, 2),
                    "error": str(e), "type": type(e).__name__,
                    "screenshot": snap.get("screenshot"),
                    "html_snapshot": snap.get("html"),
                    "page_url": page.url,
                })

            # 防风控：随机间隔 30–90s
            if i < effective_max:
                gap = random.uniform(ANTI["interval_min"], ANTI["interval_max"])
                print(f"[anti] 等待 {gap:.1f}s 后处理下一条...")
                await asyncio.sleep(gap)

        # 保存 session（刷新 cookie）
        try:
            await ctx.storage_state(path=str(STATE_FILE))
        except Exception as e:
            print(f"[warn] 保存 session 失败: {e}")

        await browser.close()

    # 写结果
    RESULTS_FILE.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    # 汇总
    ok   = [r for r in results if r["ok"]]
    fail = [r for r in results if not r["ok"]]
    total = len(results)
    print("\n" + "=" * 50)
    print(f"总计: {total}   ✅ 成功: {len(ok)}   ❌ 失败: {len(fail)}")
    if total:
        print(f"成功率: {len(ok)/total*100:.0f}%")
    print(f"结果文件: {RESULTS_FILE}")


if __name__ == "__main__":
    asyncio.run(main())
