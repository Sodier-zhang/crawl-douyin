"""app.flow — Modal 视频回复流程：弹窗清理、打开评论区、定位评论、发送回复。

整合了所有踩过的坑（modal ≠ 独立页、trust-login-dialog、recommend-guide-mask、
modal 模式的回复目标识别位置不同、二次验证中止等）。
"""

import asyncio
import time
from pathlib import Path

from .core import config
from .antirisk import (
    SecondVerifyError,
    detect_second_verify,
    human_click,
)
from .core.browser import state


# ── 快照工具 ─────────────────────────────────────────────────────────────────

async def take_snapshot(page, name: str, *, html: bool = True, screenshot: bool = True) -> dict:
    """保存截图 + DOM 快照到 snapshots/ 目录，供事后分析。

    HTML 体积大但很关键：抖音的风控弹窗一闪即逝，事后回看截图往往看不出来，
    必须靠 HTML 才能确定当时 DOM 状态。
    """
    config.SNAPSHOT_DIR.mkdir(exist_ok=True)
    result = {"screenshot": None, "html": None}
    try:
        if screenshot:
            p = config.SNAPSHOT_DIR / f"{name}.png"
            await page.screenshot(path=str(p), full_page=False, timeout=60_000)
            result["screenshot"] = str(p)
        if html:
            p = config.SNAPSHOT_DIR / f"{name}.html"
            p.write_text(await page.content(), encoding="utf-8")
            result["html"] = str(p)
        print(f"[snap] 已保存 {name}")
    except Exception as e:
        print(f"[snap][warn] 保存快照失败 {name}: {e}")
    return result


# ── 弹窗清理 ─────────────────────────────────────────────────────────────────

async def dismiss_login_dialog(page) -> bool:
    """关闭"是否保存登录信息？"弹窗（trust-login-dialog）。"""
    for sel in (config.SEL["login_dialog_confirm"], config.SEL["login_dialog_cancel"]):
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
    """关闭新手引导遮罩 recommend-guide-mask。

    该遮罩出现时会拦截评论图标的点击事件（即使图标可见也不可点），
    所以每次操作前都必须清掉。
    """
    mask_sel = config.SEL["guide_mask"]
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
    # 优先点 mask 内部按钮（通常文字"我知道了"）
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
                await el.click(timeout=2000)
                await asyncio.sleep(0.8)
                still = await page.query_selector(mask_sel)
                if not still or not await still.is_visible():
                    print(f"[mask] ✅ 已通过 {sel} 关闭")
                    return True
            except Exception:
                pass
    # 兜底：JS 强制隐藏（避免点不掉时卡住后续流程）
    await page.evaluate(
        """() => {
            document.querySelectorAll('#douyin-web-recommend-guide-mask, [data-e2e="recommend-guide-mask"]')
                .forEach(m => m.style.display = 'none');
        }"""
    )
    print("[mask] ⚠️ 通过 JS 强制隐藏 mask")
    return True

# ---视频播放结束前2-5秒暂停视频-------------------------------------------
async def pause_video_near_end(page, min_left: float = 2.0, max_left: float = 5.0, poll_ms: int = 300):
    """在视频剩余 2~5 秒时自动暂停。"""
    while True:
        info = await page.evaluate(
            """() => {
                const v = document.querySelector('video');
                if (!v) return null;
                return {
                    duration: Number(v.duration || 0),
                    currentTime: Number(v.currentTime || 0),
                    paused: !!v.paused,
                    ended: !!v.ended,
                };
            }"""
        )
        if not info:
            return False

        duration = info["duration"]
        current = info["currentTime"]
        paused = info["paused"]
        ended = info["ended"]

        if paused or ended or duration <= 0:
            return False

        remain = duration - current
        if min_left <= remain <= max_left:
            await page.evaluate(
                """() => {
                    const v = document.querySelector('video');
                    if (v) v.pause();
                }"""
            )
            print(f"[video] 已在剩余 {remain:.2f}s 时暂停")
            return True

        if remain < min_left:
            return False

        await asyncio.sleep(poll_ms / 1000)





# ── 打开评论容器 ─────────────────────────────────────────────────────────────

async def open_comment_section(page, *, video_id: str, warmup: bool = True) -> None:
    """导航到 modal 视频页，清理弹窗，点击评论图标展开评论区。

    防风控：进入后随机挂机 warmup_min~warmup_max 秒，模拟"先看视频再评论"。
    warmup=False 可跳过该挂机（例：调试、已知安全的环境）。
    """
    import random
    url = config.DOUYIN_MODAL_BASE + video_id
    print(f"[nav] 打开 {url}")
    await page.goto(url, wait_until="domcontentloaded", timeout=config.NAV_TIMEOUT)

    # 退避等待 feed 视频出现（最多 10s）
    for _ in range(10):
        if await page.query_selector(config.SEL["login_panel"]):
            raise RuntimeError("检测到登录弹窗 — 请重新登录：python -m app.server --login")
        if await page.query_selector(config.SEL["feed_active_video"]):
            break
        await asyncio.sleep(1)

    await page.wait_for_selector(config.SEL["feed_active_video"], timeout=config.NAV_TIMEOUT)
    print("[page] feed-active-video 已出现")

    # 清理遮罩、登录弹窗
    await dismiss_login_dialog(page)
    await dismiss_guide_mask(page)

    # 点击评论图标展开评论区
    try:
        await page.click(config.SEL["feed_comment_icon"], timeout=config.OP_TIMEOUT)
        print("[click] 已点击 feed-comment-icon")
    except Exception as e:
        print(f"[warn] 点击评论图标失败，重试一次: {e}")
        await dismiss_guide_mask(page)
        await page.click(config.SEL["feed_comment_icon"], timeout=config.OP_TIMEOUT)

    # 等待评论区真正展开。
    # 不能只盯着 comment-item：
    #   1. 某些视频可能暂无评论
    #   2. 抖音有时先渲染输入框，再异步挂评论列表
    # 所以把“评论面板 / 输入框 / 评论项 / tooltip 锚点”都作为成功信号。
    try:
        await page.wait_for_function(
            """() => {
                const hasMain = !!document.querySelector('.comment-mainContent');
                const hasItems = document.querySelectorAll('[data-e2e="comment-item"]').length > 0;
                const hasTooltip = document.querySelectorAll('[id^="tooltip_"]').length > 0;
                const hasInput = !!document.querySelector('.comment-input-container');
                const hasEditor = !!document.querySelector('.public-DraftEditor-content');
                return hasMain || hasItems || hasTooltip || hasInput || hasEditor;
            }""",
            timeout=config.NAV_TIMEOUT,
        )
    except Exception:
        await take_snapshot(page, f"open_comment_timeout_{video_id}")
        raise

    counts = await page.evaluate(
        """() => ({
            commentMain: document.querySelectorAll('.comment-mainContent').length,
            commentItems: document.querySelectorAll('[data-e2e="comment-item"]').length,
            tooltipItems: document.querySelectorAll('[id^="tooltip_"]').length,
            inputBox: document.querySelectorAll('.comment-input-container').length,
            editor: document.querySelectorAll('.public-DraftEditor-content').length,
        })"""
    )
    print(f"[page] ✅ 评论区已加载 {counts}")

    # warmup：进入后挂机一段随机时间，模拟"先看视频再评论"（可用参数关闭）
    if warmup:
        warmup_sec = random.uniform(config.ANTI["warmup_min"], config.ANTI["warmup_max"])
        print(f"[anti] warmup {warmup_sec:.1f}s（模拟观看...）")
        await asyncio.sleep(warmup_sec)
    else:
        print("[anti] warmup 已关闭 (--no-warmup)")
    await take_snapshot(page, f"entry_ready_{video_id}")


# ── 抓取可见评论 ─────────────────────────────────────────────────────────────

async def scrape_visible_comment_ids(page, limit: int | None = None) -> list[str]:
    """抓取当前视频已加载的所有评论 ID（自动滚动加载更多）。"""
    import random
    seen: list[str] = []
    seen_set: set[str] = set()
    for i in range(config.MAX_SCROLLS):
        cur_ids = await page.evaluate(
            """() => {
                const ids = [];
                document.querySelectorAll('[id^="tooltip_"]').forEach(el => {
                    const id = (el.id || '').replace('tooltip_', '').trim();
                    if (id) ids.push(id);
                });
                return ids;
            }"""
        )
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
        await page.evaluate(
            """() => {
                const c = document.querySelector('.comment-mainContent');
                if (c) c.scrollTop += 900;
                else window.scrollBy(0, 900);
            }"""
        )
        await asyncio.sleep(1.2)

    result = seen[:limit] if limit else seen
    print(f"[scrape] ✅ 共抓到 {len(result)} 条评论 ID")
    return result


# ── 定位评论 ─────────────────────────────────────────────────────────────────

async def find_comment(page, comment_id: str):
    """在评论列表中定位指定 ID 的评论，找不到则滚动加载。"""
    anchor_sel = f"#tooltip_{comment_id}"
    seen_count = 0

    # /scrape 或上一次回复可能已经把评论列表滚到了中下部。
    # 若目标评论本来就在前几条，此时只继续向下滚会永远错过它。
    # 所以每次精确找评论前，先回到评论区顶部。
    await page.evaluate(
        """() => {
            const c = document.querySelector('.comment-mainContent');
            if (c) c.scrollTop = 0;
            else window.scrollTo(0, 0);
        }"""
    )
    await asyncio.sleep(1.0)

    for i in range(config.MAX_SCROLLS):
        item = await page.evaluate_handle(
            """(commentId) => {
                const anchor = document.getElementById(`tooltip_${commentId}`);
                if (!anchor) return null;

                const hasReplyControl = (root) => {
                    if (!root) return false;
                    if (root.querySelector('.LpRGQ4Gi')) return true;
                    const exactReply = Array.from(root.querySelectorAll('span, div')).find((el) => {
                        const txt = (el.textContent || '').trim();
                        return txt === '回复';
                    });
                    if (!exactReply) return false;
                    return !!exactReply.closest('[tabindex], button, [role="button"]');
                };

                const candidates = [
                    anchor.closest('[data-e2e="comment-item"]'),
                    anchor.closest('.Eh0a5CD4'),
                    anchor.parentElement,
                    anchor.parentElement?.parentElement,
                    anchor.parentElement?.parentElement?.parentElement,
                    anchor.parentElement?.parentElement?.parentElement?.parentElement,
                ].filter(Boolean);

                for (const el of candidates) {
                    if (hasReplyControl(el)) return el;
                }

                return anchor.closest('[data-e2e="comment-item"]') || anchor.closest('.Eh0a5CD4') || null;
            }""",
            comment_id,
        )
        el = item.as_element()
        if el:
            print(f"[find] 找到评论 {comment_id}（滚动 {i} 次）")
            return el

        # 实时统计当前页面见过多少条评论（用于诊断是数据问题还是选择器问题）
        seen_info = await page.evaluate(
            """(commentId) => {
                const ids = Array.from(document.querySelectorAll('[id^="tooltip_"]'))
                    .map((el) => (el.id || '').replace('tooltip_', '').trim())
                    .filter(Boolean);
                return {
                    count: ids.length,
                    hasTarget: ids.includes(commentId),
                };
            }""",
            comment_id,
        )
        seen_count = seen_info["count"]
        marker = "，已看到目标ID但未定位到容器" if seen_info["hasTarget"] else ""
        print(f"[find] 第 {i+1} 次滚动（页面当前 {seen_count} 条{marker}）...")
        await page.evaluate(
            """() => {
                const c = document.querySelector('.comment-mainContent');
                if (c) c.scrollTop += 900;
                else window.scrollBy(0, 900);
            }"""
        )
        await asyncio.sleep(1.2)

    raise RuntimeError(
        f"找不到评论 {comment_id}（已滚动 {config.MAX_SCROLLS} 次，"
        f"页面累计 {seen_count} 条）"
    )


# ── 发送回复 ─────────────────────────────────────────────────────────────────

async def do_reply(page, comment_item, reply_text: str) -> None:
    """对指定评论元素执行回复（含防风控节奏：hover + 随机打字抖动 + 二次验证检测）。"""
    import random
    await comment_item.scroll_into_view_if_needed()
    await asyncio.sleep(random.uniform(0.5, 1.5))

    reply_btn = await comment_item.query_selector(config.SEL["reply_btn"])
    if not reply_btn:
        reply_btn = await comment_item.evaluate_handle(
            """(root) => {
                const nodes = Array.from(root.querySelectorAll('span, div'));
                for (const node of nodes) {
                    const txt = (node.textContent || '').trim();
                    if (txt !== '回复') continue;
                    const clickable = node.closest('[tabindex], button, [role="button"]');
                    if (clickable) return clickable;
                }
                return null;
            }"""
        )
        reply_btn = reply_btn.as_element()
    if not reply_btn:
        raise RuntimeError('未找到"回复"按钮（选择器可能已变更）')
    await human_click(page, reply_btn, label="回复按钮")


# 验证回复目标已建立（同时兼容独立页和 modal）：
#   · 独立页：placeholder 文本包含 "回复@"
#   · modal：.comment-input-container 区域内出现 "回复@"
    await page.wait_for_function(
        r"""() => {
    const ph = document.querySelector('[id^="placeholder-"]');
    if (ph?.textContent?.includes('回复@')) return true;

    const container = document.querySelector('.comment-input-container');
    if (!container) return false;

    const text = (container.textContent || '').replace(/\s+/g, ' ').trim();
    return text.includes('回复@');
    }""",
        timeout=config.OP_TIMEOUT,
    )
    # 优先读 modal 顶部提示；其次读 placeholder
    target_text = ""
    try:
        target_text = await page.evaluate(
            r"""() => {
                const container = document.querySelector('.comment-input-container');
                if (!container) return '';
                const text = (container.textContent || '').replace(/\s+/g, ' ').trim();
                const idx = text.indexOf('回复@');
                return idx >= 0 ? text.slice(idx) : '';
            }"""
        )
    except Exception:
        try:
            target_text = await page.eval_on_selector(
                config.SEL["placeholder"], "el => el.textContent.trim()"
            )
        except Exception:
            pass
    print(f"[reply] 回复目标: {target_text}")

    editor = await page.query_selector(config.SEL["editor"])
    if not editor:
        raise RuntimeError("未找到 Draft.js 编辑器")
    print("回复评论编辑器已经找到")
    await editor.click()
    # 随机打字延迟，模拟真人节奏
    type_delay = random.randint(config.ANTI["type_delay_min"], config.ANTI["type_delay_max"])
    await page.keyboard.type(reply_text, delay=type_delay)
    print("回复评论已经输入到编辑框中")
    print(f"[reply] 已输入: {reply_text!r} (delay={type_delay}ms)")

    # send_btn = await page.wait_for_selector(
    #     config.SEL["send_btn"], state="visible", timeout=config.OP_TIMEOUT
    # )
    # await asyncio.sleep(random.uniform(0.4, 1.2))
    # await send_btn.click()
    # print("[reply] 已点击发送按钮）

    send_root = await page.wait_for_selector(
        config.SEL["send_btn"], state="visible", timeout=config.OP_TIMEOUT
    )

    send_btn_handle = await send_root.evaluate_handle(
        """(root) => {
            const spans = Array.from(root.querySelectorAll('span')).filter((el) => {
                const rect = el.getBoundingClientRect();
                const style = window.getComputedStyle(el);
                return rect.width > 0 &&
                    rect.height > 0 &&
                    style.display !== 'none' &&
                    style.visibility !== 'hidden';
            });
            return spans.length ? spans[spans.length - 1] : null;
        }"""
    )
    send_btn = send_btn_handle.as_element()
    if not send_btn:
        raise RuntimeError("未找到发送按钮（右侧按钮区内没有可点击的最后一个 span）")

    await asyncio.sleep(random.uniform(0.4, 1.2))
    await send_btn.click()
    print("[reply] 已点击发送按钮")

    # 发送后立即检查风控：出现二次验证立即中止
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
            timeout=config.OP_TIMEOUT,
        )
    except Exception:
        # modal 下偶发不清空，但只要没出现验证算成功
        if not await detect_second_verify(page):
            print("[reply] ⚠️编辑器未清空但未出现验证，按成功处理")
        else:
            raise SecondVerifyError("发送后出现二次验证，已中止")
    print("[reply] ✅ 回复发送成功")


# ── 顶层 API：一条龙回复 ─────────────────────────────────────────────────────

async def reply_to_comment(
    video_id: str,
    comment_id: str,
    reply_text: str | None = None,
    *,
    warmup: bool = True,
) -> dict:
    """端到端回复一条评论。

    warmup=False 可跳过进入视频后的随机挂机（默认开启建议保留）。

    Returns: {"ok": bool, "video_id": ..., "comment_id": ..., "reply_text": ..., "msg": ...}
    Raises: SecondVerifyError / RuntimeError
    """
    from .antirisk import pick_reply_text
    t0 = time.time()
    text = pick_reply_text(reply_text)

    # 每次操作前先清理可能残留的遮罩
    await dismiss_login_dialog(state.page)
    await dismiss_guide_mask(state.page)
    if await detect_second_verify(state.page):
        raise SecondVerifyError("操作前页面已存在二次验证")

    # 切视频（若 video_id 改变则重新打开评论区）
    if state.current_video != video_id:
        await open_comment_section(state.page, video_id=video_id, warmup=warmup)
        state.current_video = video_id

    await pause_video_near_end(state.page)  # 等待视频结束

    comment_item = await find_comment(state.page, comment_id)
    await do_reply(state.page, comment_item, text)
    elapsed = round(time.time() - t0, 2)
    return {
        "ok": True, "video_id": video_id, "comment_id": comment_id,
        "reply_text": text, "elapsed": elapsed,
        "msg": f"已回复评论 {comment_id}",
    }
