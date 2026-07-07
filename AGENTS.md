# AGENTS.md — 抖音自动评论项目

> 本文件记录该项目的工作流、踩坑经验和开发约定。后续 AI Agent 接手时**务必先读**。

## 项目概览

用 Playwright 自动化抖音 Web（`www.douyin.com`） commentaires 的回复工具，包含两种模式：

- `server.py` — FastAPI 常驻服务，对**独立视频页**（`/video/<id>`）做评论回复
- `reply_modal.py` — 一次性脚本，对 **modal 视频页**（`/user/self?modal_id=<id>`）做评论回复（支持 `--auto` 自动抓取当前视频评论）

文件结构：
```
douyin_state.json      # 浏览器登录态（storage_state），核心机密，勿提交
reply_modal.py         # 主脚本：modal 评论回复（含防风控）
reply_comment.js       # 早期 Node 版本（已废弃，参考用）
server.py              # 独立视频页评论服务（API: /reply /status /login_status /errors）
test_results.json      # 测试用例：[{cid, ...}]
test_success_rate.py   # 批量测试成功率脚本
errors/                # server 错误报告（截图 + report.json）
snapshots/             # reply_modal 快照（截图 + HTML），供事后分析
requirements.txt       # playwright / fastapi / uvicorn / pydantic
```

## 工作流约定

### 启动条件
- 必须先 `python server.py --login` 完成抖音登录、保存 `douyin_state.json`。
- `douyin_state.json` 失效的特征：`server.py` 的 `/login_status` 返回 `missing_cookies`，或 modal 进入后评论区不加载。
- 重新登录后再跑脚本。

### 运行
```bash
# Modal 模式（推荐，针对当前视频的实际评论）
python reply_modal.py --auto --limit 3            # 用随机文案池
python reply_modal.py --auto --text "明确文案"    # 指定固定文案
python reply_modal.py --limit 5                   # 从 test_results.json 加载 cid

# 服务模式（独立视频页）
python server.py             # 监听 :8899
curl -X POST localhost:8899/reply -d '{"comment_id":"...","reply_text":"..."}'
```

---

## Playwright 开发注意事项（踩过的坑）

### 1. Modal 页 ≠ 独立视频页，DOM 结构完全不同

抖音 `/user/self?modal_id=<id>`（弹层视频）和 `/video/<id>`（独立页）是**两套完全不同的 UI**：

| 元素 | 独立页 | Modal 页 |
|---|---|---|
| 视频容器 | 自动加载 | `[data-e2e="feed-active-video"]` |
| 评论区加载 | 自动加载 `.comment-mainContent` | **必须手动点击** `[data-e2e="feed-comment-icon"]`（右侧垂直 icon 栏）才展开 |
| 回复目标提示 | 在 `[id^="placeholder-"]` 文本里 | 在 `.comment-input-container .PPsJmqBy` 顶部小条 |
| 视频导航 | 单页 | slide-list 切换需要用 `video-switch-next-arrow` |

**教训**：跑通独立页的选择器 **绝不等于** 跑通 modal。每改一种入口形态，都要重新探测 DOM。不要假设选择器跨页面通用。

### 2. 进入 Modal 必须先处理两个干扰弹窗

进入 modal 视频后通常会出现以下两者之一或全部，**不点掉会拦截后续所有 click 事件**：

- **recommend-guide-mask**（新手引导遮罩）
  - 选择器：`#douyin-web-recommend-guide-mask`
  - 内部有 `button`，文字通常是"我知道了"
  - 现象：`click()` 报 `subtree intercepts pointer events`
  - 处理：点击其内部 `button`；兜底用 `el.style.display='none'` JS 强制隐藏

- **trust-login-dialog**（"是否保存登录信息？"）
  - 选择器：`.trust-login-dialog-button-confirm`（保存）或 `.trust-login-dialog-button-cancel`（取消）
  - 不点掉也会挡到底层交互

**`reply_modal.py` 已封装** `dismiss_guide_mask()` 和 `dismiss_login_dialog()`，每次操作前都调用一遍。

### 3. 找评论要滚动加载 + 退避识别

抖音评论区是**懒加载**：
- 评论 ID 锚点：`#tooltip_<comment_id>`（每个评论项的 `<span>` 上）
- 评论项容器：向上遍历找 `[data-e2e="comment-item"]`
- 滚动容器：`.comment-mainContent`（不是 `window`）

**坑**：测试数据（`test_results.json`）的 cid 来自视频 A，跑去视频 B 评论时**永远找不到**。
- 改进：日志里**实时统计当前页面见过多少条评论**，从 0/2/N 一眼能看出是数据问题还是选择器问题。
- 加 `--auto` 模式：直接抓当前视频的 cid 列表，不依赖外部数据。

### 4. Draft.js 编辑器不能用 `fill()`，必须 `keyboard.type()`

抖音评论输入框是 Draft.js（基于 React 受控），**不响应** `element.fill("xxx")`。必须：
```python
await editor.click()
await page.keyboard.type(reply_text, delay=40)  # delay 必须有，触发 onChange
```
`delay` 越随机越像真人（防风控）。

### 5. Modal 的"回复目标"检查要去掉对特定 placeholder 的依赖

旧代码：
```python
await page.wait_for_function("""() => {
    const p = document.querySelector('[id^="placeholder-"]');
    return p && p.textContent.includes('回复@');
}""")
```
**只在独立页成立**。Modal 里 placeholder 仍是"留下你的精彩评论吧"，回复目标被搬到顶部 `.PPsJmqBy` 容器里。

**双模式兼容**：检查时同时支持两种容器：
```python
() => {
    const ph = document.querySelector('[id^="placeholder-"]');
    if (ph?.textContent?.includes('回复@')) return true;
    const tgt = document.querySelector('.comment-input-container .PPsJmqBy');
    return !!(tgt?.textContent?.includes('回复@'));
}
```

### 6. 三重引号字符串里别用 `}?""",`，注意闭合数量

Python 多行 `"""..."""` + JS 模板，容易漏一个引号：
```python
# ❌ 错的（少一个引号，把后续代码全吞进字符串）
return ids;
}"")            # ← 只有两个 "

# ✅ 对的
return ids;
}""")           # 三个 "
```
调试时一行命令能立刻定位：
```bash
python -c "import ast; ast.parse(open('file.py').read())"
```
报 `EOF in multi-line string` 时**找最近的三引号**排查，而不是真的 EOF 行。

### 7. VSCode 浏览器工具 ≠ Playwright，必须分开

`open_browser_page` 等 VSCode 自带工具启动的是**独立浏览器**，没有项目的 `storage_state`，进抖音会显示"未登录"，且不会复用 Playwright 的 profile。

**调试抖音流程必须用 Playwright 自己的脚本**（`debug_modal.py` / `probe_v3.py` 这种），通过 `new_context(storage_state="douyin_state.json")` 注入登录态。

### 8. 截图 + 保存 HTML 是必备调试手段

抖音页面是动态挂载 + 风控弹窗一闪即逝，**事后看不出来问题**。约定：

```python
async def take_snapshot(page, name):
    page.screenshot(path=f"snapshots/{name}.png")
    Path(f"snapshots/{name}.html").write_text(await page.content())
```

- 在**关键节点**都存：进入页面、点击评论按钮后、回复成功后、失败时
- 错误时文件名带 `cid + timestamp`，按时间排序易找
- HTML 体积大（~1MB），用 grep 找关键词比逐行读快

### 9. 探测未知 DOM 用页面内 evaluate，不要靠 DOM 树爬虫

想知道页面有哪些可点击元素时，**直接在浏览器里跑 JS** 比 `query_selector_all` + 后处理快得多：

```python
info = await page.evaluate("""() => {
    const out = [];
    document.querySelectorAll('[data-e2e="feed-active-video"] *').forEach(el => {
        const r = el.getBoundingClientRect();
        if (r.width < 5) return;
        const isClickable = el.tagName === 'BUTTON' || el.getAttribute('data-e2e');
        if (!isClickable) return;
        out.push({
            tag: el.tagName,
            e2e: el.getAttribute('data-e2e') || '',
            text: (el.innerText || '').slice(0, 40),
            x: Math.round(r.x), y: Math.round(r.y),
            w: Math.round(r.width), h: Math.round(r.height),
        });
    });
    return out;
}""")
```
返回的可点击元素清单 + 坐标位置，**一眼定位**评论按钮 / reply 按钮 / 关闭按钮。

### 10. PowerShell 多行 `-c` 命令的反引号续行坑

Windows PowerShell 跑 Python 一行命令时：

```powershell
# ❌ 容易出问题（反引号后会吞字符、转义不一致）
python -c "import re; h=open('x.html',encoding='utf-8').read(); `
import sys; ..."

# ✅ 改用临时 .py 文件
echo '...script...' > tmp.py
python tmp.py
```
分析快照 HTML 时**优先写临时脚本文件**，别用 `-c`。

### 11. Windows 终端编码处理

PowerShell 默认 GBK，Python `print` 中文会乱码。每个脚本顶部都加：
```python
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
```

---

## 抖音风控（uc-second-verify）预防

抖音对自动评论的风控**很强**，触发后会出现 `#uc-second-verify`（滑块/短信验证），硬闯会被封号。已在 `reply_modal.py` 的 `ANTI` 常量里落地以下策略：

| 措施 | 配置项 | 作用 |
|---|---|---|
| 检测到风控立即中止 | `SecondVerifyError` + `detect_second_verify` | 不硬刚，避免账号被进一步限制 |
| warmup 挂机 | `warmup_min/max`（8–20s） | 模拟"先看视频再评论"的行为画像 |
| 回复间隔随机化 | `interval_min/max`（30–90s） | 打破机器人节奏 |
| 文案随机化 | `reply_pool`（6 条候选） | 避免文本聚类被识别 |
| 打字延迟抖动 | `type_delay_min/max`（60–160ms） | 按键事件流接近真人 |
| 点击前 hover | `human_click()` | 触发 mousemove/mouseenter 真实指针事件 |
| 单会话上限 | `session_max=5` | 限制风险敞口 |

**账号长期养护建议**：
1. 单账号 1 小时内**总回复数**（含人工）不超过 10 条
2. 偶尔用真人手写评论穿插，避免聚类成纯批量
3. 同设备 + 同 UA + 同网络，避免重置指纹
4. 触发验证后**立即停 6–24 小时**，期间用账号正常浏览、点赞，让风控分衰减

---

## 调试 SOP（出问题时按此顺序排查）

1. **跑 `server.py` 后 `curl localhost:8899/login_status`**
   缺 cookie → 重新 `python server.py --login`
2. **改了选择器后必须验证 modal 和独立页都跑通**
   两套 DOM 完全不同，别假设通用
3. **失败时先看 `snapshots/error_*.png` 和 `error_*.html`**
   - HTML 用 `grep -i "comment|verify|modal"` 找关键词
   - 截图看评论区是否加载、是否有风控弹窗
4. **找新选择器**：写一个 probe 脚本，用 `page.evaluate` 列出 data-e2e 和坐标
5. **改完代码先 `python -c "import ast; ast.parse(open('file').read())"`** 验证语法（多引号字符串容易出错）
6. **多行 `-c` 在 PowerShell 不可靠**：改用临时 `.py` 文件
7. **后台命令不响应时**：可能卡在 `wait_for_selector` 超时，看终端 ID 用 `get_terminal_output` 拉

---

## 已废弃 / 临时文件清单（清理用）

- `reply_comment.js` — 早期 Node 版本，已被 `server.py` 替代
- `debug_modal.py` / `probe_modal.py` / `probe_v2.py` / `probe_v3.py` / `probe_v4.py` — 调试用，可保留作为探测模板，也可删除
- `analyze_reply.py` / `analyze_reply2.py` / `analyze_snapshot.py` / `check_quotes.py` — 一次性分析脚本
- `error-screenshot.png` — `reply_comment.js` 旧产物

`reply_modal.py` 是当前**主推**实现，新功能应优先加到这里。
