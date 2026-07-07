# app 技术总结

`app/` 是当前主要维护版本：FastAPI 提供 HTTP 接口，Playwright 负责操作抖音 Web modal 视频页，实现评论抓取和评论回复。

## 1. 模块职责

| 文件 | 作用 |
| --- | --- |
| `app/server.py` | HTTP 服务入口，定义接口、登录流程、冷却熔断、请求串行化 |
| `app/browser.py` | 管理 Playwright / Browser / Context / Page 单例 |
| `app/flow.py` | 页面自动化主流程：打开评论区、抓评论、定位评论、发送回复 |
| `app/antirisk.py` | 防风控辅助：随机文案、二次验证检测、真人化点击、回复去重 |
| `app/config.py` | 路径、URL、超时、DOM 选择器、防风控参数 |

## 2. 运行入口

首次登录：

```bash
python -m app.server --login
```

启动服务：

```bash
python -m app.server
```

调试时可关闭 warmup：

```bash
python -m app.server --no-warmup
```

默认监听：

```text
0.0.0.0:8899
```

## 3. 核心调用链

### 回复评论

```text
POST /reply
  -> app.server.reply_endpoint()
  -> app.flow.reply_to_comment()
  -> app.flow.open_comment_section()
  -> app.flow.find_comment()
  -> app.flow.do_reply()
  -> app.antirisk.record_reply()
```

### 抓取评论 ID

```text
POST /scrape
  -> app.server.scrape_endpoint()
  -> app.flow.open_comment_section()
  -> app.flow.scrape_visible_comment_ids()
```

### 登录状态

```text
GET /login_status
  -> 检查 sessionid / sid_guard / uid_tt
  -> 检查页面是否出现登录弹窗
```

## 4. 浏览器状态

`app/browser.py` 中的 `state` 是全局浏览器状态。

核心字段：

| 字段 | 说明 |
| --- | --- |
| `pw` | Playwright 实例 |
| `browser` | Chromium 浏览器 |
| `ctx` | BrowserContext，承载登录态 |
| `page` | 当前操作页面 |
| `lock` | 异步锁，保证同一时间只有一个请求操作页面 |
| `current_video` | 当前打开的视频 ID |
| `session_replies` | 当前服务进程已回复数量 |

`new_context()` 会读取项目根目录的 `douyin_state.json`。  
`stop()` 会把当前登录态保存回 `douyin_state.json`。

## 5. 关键路径和文件

定义位置：`app/config.py`

| 路径 | 用途 |
| --- | --- |
| `douyin_state.json` | Playwright 登录态，敏感文件 |
| `snapshots/` | 页面截图和 HTML 快照 |
| `errors/` | 错误报告目录 |
| `recent_replies.json` | 已回复评论记录，用于去重 |

## 6. 页面流程

目标页面是 modal 视频页：

```text
https://www.douyin.com/user/self?from_tab_name=main&modal_id=<video_id>
```

`open_comment_section()` 流程：

```text
page.goto(modal_url)
  -> 等待 [data-e2e="feed-active-video"]
  -> 关闭 trust-login-dialog
  -> 关闭 recommend-guide-mask
  -> 点击 [data-e2e="feed-comment-icon"]
  -> 等待 .comment-mainContent
  -> 等待 [data-e2e="comment-item"]
  -> warmup
  -> 保存 entry_ready 快照
```

注意：modal 页评论区不会自动出现，必须点击右侧评论按钮。

## 7. 评论 ID 规则

评论 ID 来自 DOM：

```text
#tooltip_<comment_id>
```

抓取评论 ID：

```text
document.querySelectorAll('[id^="tooltip_"]')
```

定位评论：

```text
#tooltip_<comment_id>
  -> 向上找 [data-e2e="comment-item"]
```

滚动容器：

```text
.comment-mainContent
```

## 8. 回复流程

`do_reply()` 主要步骤：

```text
comment_item.scroll_into_view_if_needed()
  -> 在当前 comment_item 内找回复按钮
  -> human_click(reply_btn)
  -> 等待“回复@...”目标建立
  -> 点击 Draft.js editor
  -> keyboard.type(reply_text)
  -> 等待 send_btn
  -> 点击发送
  -> 检查二次验证
  -> 等待 editor 清空
```

重要点：

- Draft.js 输入框不能用 `fill()`，要用 `keyboard.type()`
- 回复按钮要从当前 `comment_item` 内找，避免点错评论
- modal 页的回复目标优先读 `.comment-input-container .PPsJmqBy`

## 9. 关键选择器

定义位置：`app/config.py` 的 `SEL`

| key | selector | 用途 |
| --- | --- | --- |
| `feed_active_video` | `[data-e2e="feed-active-video"]` | modal 当前视频 |
| `feed_comment_icon` | `[data-e2e="feed-comment-icon"]` | 评论入口 |
| `comment_main` | `.comment-mainContent` | 评论滚动容器 |
| `comment_item` | `[data-e2e="comment-item"]` | 单条评论 |
| `reply_btn` | `.LpRGQ4Gi` | 回复按钮 |
| `editor` | `.public-DraftEditor-content` | Draft.js 输入框 |
| `send_btn` | `.f5hSYimo.siaMKBB_` | 发送按钮 |
| `modal_reply_target` | `.comment-input-container .PPsJmqBy` | modal 回复目标提示 |
| `login_panel` | `[id^="login-full-panel"]` | 登录弹窗 |
| `guide_mask` | `#douyin-web-recommend-guide-mask, [data-e2e="recommend-guide-mask"]` | 新手引导遮罩 |
| `second_verify` | `#uc-second-verify, .second-verify-mask` | 二次验证 |

## 10. 防风控逻辑

### 随机化

配置位置：`config.ANTI`

| 配置 | 说明 |
| --- | --- |
| `session_max = 5` | 单服务进程最多回复 5 条 |
| `warmup_min/max = 8/20` | 打开评论区后等待 |
| `type_delay_min/max = 60/160` | 打字延迟 |
| `hover_min/max = 300/1200` | 点击前 hover 延迟 |
| `reply_pool` | 随机回复文案池 |

### 去重

`recently_replied(comment_id, 1800)`：

- 30 分钟内同一评论不重复回复
- 成功回复后写入 `recent_replies.json`

### 二次验证

检测选择器：

```text
#uc-second-verify
.second-verify-mask
```

触发后：

```text
SecondVerifyError
  -> 保存 blocked 快照
  -> /reply 返回 403
  -> 进入 6 小时冷却
  -> 冷却期内 /reply 返回 429
```

## 11. HTTP 接口

| 接口 | 方法 | 说明 |
| --- | --- | --- |
| `/reply` | POST | 回复指定评论 |
| `/scrape` | POST | 抓取当前视频可见评论 ID |
| `/status` | GET | 当前视频、页面 URL、回复数、冷却状态 |
| `/recent` | GET | 最近回复记录 |
| `/login_status` | GET | 登录态和登录流程状态 |
| `/login` | POST | 服务运行中触发登录 |
| `/login/cancel` | POST | 标记取消登录 |

回复示例：

```bash
curl -X POST http://localhost:8899/reply \
  -H "Content-Type: application/json" \
  -d '{
    "video_id": "7656736892737703194",
    "comment_id": "7656740497213997861",
    "reply_text": "感谢评论"
  }'
```

抓评论示例：

```bash
curl -X POST http://localhost:8899/scrape \
  -H "Content-Type: application/json" \
  -d '{"video_id":"7656736892737703194"}'
```

## 12. 快照调试

函数：`app.flow.take_snapshot()`

保存内容：

```text
snapshots/<name>.png
snapshots/<name>.html
```

用途：

- PNG 看页面状态
- HTML 查 DOM 状态
- 失败时优先搜索：`comment`、`verify`、`login`、`modal`

常见快照名：

| 名称 | 场景 |
| --- | --- |
| `entry_ready_<video_id>` | 评论区已打开 |
| `error_<comment_id>_<timestamp>` | 普通失败 |
| `blocked_<comment_id>_<timestamp>` | 触发风控 |
| `blocked_second_verify_<timestamp>` | 发送后出现二次验证 |

## 13. 维护重点

1. `app/` 是主线，根目录 `server.py`、`reply_modal.py` 更偏历史版本。
2. modal 页和独立视频页 DOM 不同，当前主流程只针对 modal 页。
3. 抖音 class 选择器不稳定，选择器失效时优先写 probe 脚本用 `page.evaluate()` 探测。
4. `douyin_state.json` 是登录态，不要提交。
5. 触发二次验证后不要继续自动操作，应等待冷却或重新登录。
6. `/login/cancel` 当前主要是状态标记，后台登录任务是否真正停止需要实际验证。
7. 普通 `/login` 成功后服务 context 是否刷新，也需要结合运行结果确认。
