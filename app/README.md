可复现部署说明
================

当前 `app/` 已整理为标准 FastAPI 架构，同时保留了旧入口兼容层。


目录结构
================

```text
app/
├── main.py                  # 标准 FastAPI 入口
├── server.py                # 兼容旧启动入口（仍可 python -m app.server）
├── api/
│   ├── router.py            # 总路由聚合
│   └── endpoints/
│       ├── reply.py         # /reply /scrape
│       ├── status.py        # /status /recent /login_status
│       └── login.py         # /login /login/cancel
├── schemas/
│   ├── reply.py             # ReplyRequest / ScrapeRequest
│   └── login.py             # LoginRequest
├── services/
│   ├── reply_service.py     # 评论回复/抓取业务
│   ├── status_service.py    # 状态查询业务
│   ├── login_service.py     # 登录业务
│   └── runtime.py           # 服务层共享运行时状态
├── core/
│   ├── config.py            # 配置与路径
│   ├── browser.py           # BrowserState
│   └── lifespan.py          # FastAPI 生命周期
├── flow.py                  # Playwright 页面自动化流程
├── antirisk.py              # 风控与去重辅助
└── user_state/              # 多用户登录态目录（<user_id>.json）
```


安装依赖
================

首次必做：

```bash
python -m pip install -r app/requirements.txt
python -m playwright install chromium
```

如果你使用虚拟环境，也可以这样：

```bash
./.venv/bin/python -m pip install -r app/requirements.txt
./.venv/bin/python -m playwright install chromium
```


多用户登录态
================

当前项目已支持按 `user_id` 分别保存登录态：

```text
app/user_state/1001.json
app/user_state/1002.json
```

也就是说，不同账号不会再共用一个 `douyin_state.json`。


首次登录
================

登录某个用户并保存登录态：

```bash
./.venv/bin/python -m app.server --login --user-id 1001
```

登录完成后会保存到：

```text
app/user_state/1001.json
```

如果要登录另一个用户：

```bash
./.venv/bin/python -m app.server --login --user-id 1002
```


启动服务
================

推荐仍使用兼容入口：

```bash
./.venv/bin/python -m app.server --user-id 1001
```

可选参数：

```bash
./.venv/bin/python -m app.server --user-id 1001 --port 9000
./.venv/bin/python -m app.server --user-id 1001 --headless
./.venv/bin/python -m app.server --user-id 1001 --no-warmup
```

如果你想用更标准的 FastAPI 启动方式，也可以直接跑：

```bash
./.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8899
```

注意：
如果直接用 `uvicorn app.main:app`，需要你自己在启动前想办法给 `app.state.user_id` 赋值。
所以当前更稳的方式仍然是：

```bash
python -m app.server --user-id 1001
```


Swagger 文档
================

服务启动后可直接打开：

```text
http://localhost:8899/docs
```

ReDoc：

```text
http://localhost:8899/redoc
```


接口说明
================

评论相关：

- `POST /reply` 回复指定评论
- `POST /scrape` 抓取当前视频可见评论 ID

状态相关：

- `GET /status` 当前浏览器/视频页状态
- `GET /recent` 最近回复历史
- `GET /login_status` 当前登录流程状态与登录态有效性

登录相关：

- `POST /login` 在已运行服务上触发一次手动登录
- `POST /login/cancel` 取消当前登录会话


回复示例
================

指定文案回复：

```bash
curl -X POST http://localhost:8899/reply \
     -H "Content-Type: application/json" \
     -d '{"video_id":"7656736892737703194","comment_id":"7656740497213997861","reply_text":"感谢评论"}'
```

省略 `reply_text`，自动从文案池随机抽取：

```bash
curl -X POST http://localhost:8899/reply \
     -H "Content-Type: application/json" \
     -d '{"video_id":"7656736892737703194","comment_id":"7656740497213997861"}'
```

单请求关闭 warmup：

```bash
curl -X POST http://localhost:8899/reply \
     -H "Content-Type: application/json" \
     -d '{"video_id":"7656736892737703194","comment_id":"7656740497213997861","warmup":false}'
```


抓取评论示例
================

```bash
curl -X POST http://localhost:8899/scrape \
     -H "Content-Type: application/json" \
     -d '{"video_id":"7656736892737703194"}'
```


登录接口示例
================

在已运行的服务上触发登录：

```bash
curl -X POST http://localhost:8899/login \
     -H "Content-Type: application/json" \
     -d '{"user_id":"1001"}'
```

换号模式：

```bash
curl -X POST http://localhost:8899/login \
     -H "Content-Type: application/json" \
     -d '{"user_id":"1002","force_new_account":true,"timeout_seconds":600}'
```

查询进度：

```bash
curl http://localhost:8899/login_status
```

取消登录：

```bash
curl -X POST http://localhost:8899/login/cancel
```


说明
================

- `app/server.py` 现在主要是兼容旧启动方式。
- `app/main.py` 才是标准 FastAPI app 入口。
- `app/config.py`、`app/browser.py`、`app/router.py`、`app/service.py` 目前是兼容层，真实实现已迁到 `core/`、`api/`、`services/`、`schemas/`。
- 当前已经支持“多用户分文件保存登录态”，但还没有完整的“多用户管理后台”。
