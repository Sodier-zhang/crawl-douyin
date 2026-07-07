"""可复现部署说明。

复现步骤（首次必做）：
================================

1. 安装依赖：
   python -m pip install -r requirements.txt
   python -m playwright install chromium

2. 首次登录抖音，生成 douyin_state.json：
   python -m app.server --login
   # 浏览器会弹出，手动扫码/账密登录后自动退出，登录态保存为 douyin_state.json

3. 启动监听服务：
   python -m app.server
   # 默认监听 0.0.0.0:8899
   # 可指定端口：python -m app.server --port 9000
   # 关闭 warmup（进入视频后不再随机挂机 8-20s，调试时用）：
   python -m app.server --no-warmup

4. 打开 Swagger UI 进行交互式调用：
   浏览器访问 http://localhost:8899/docs
   # FastAPI 自动生成的交互式 API 文档，支持在线调试所有端点
   # ReDoc 风格文档：http://localhost:8899/redoc


触发回复（POST）
================================

curl -X POST http://localhost:8899/reply \
     -H "Content-Type: application/json" \
     -d '{"video_id":"7656736892737703194","comment_id":"7656740497213997861","reply_text":"感谢评论"}'

# reply_text 可省略：默认从随机文案池抽取（防风控）
curl -X POST http://localhost:8899/reply \
     -H "Content-Type: application/json" \
     -d '{"video_id":"7656736892737703194","comment_id":"7656740497213997861"}'

# 单请求关闭 warmup（临时调试用）
curl -X POST http://localhost:8899/reply \
     -H "Content-Type: application/json" \
     -d '{"video_id":"...","comment_id":"...","warmup":false}'


其他端点
================================

GET  /status         当前浏览器/视频页状态
GET  /login_status   检查登录态是否还有效（含登录会话进度）
POST /login          在已运行的服务上触发一次手动登录（弹浏览器，等待扫码）
POST /login/cancel   手动取消当前登录会话
GET  /errors         最近错误报告列表
GET  /recent         最近回复历史（去重参考）
POST /scrape         抓取当前视频可见的评论 ID（用于先看有什么可回复的）

# 在已运行的服务上触发登录（服务无需 --login 重启）
curl -X POST http://localhost:8899/login -H "Content-Type: application/json" -d '{}'
# 进度查询
curl http://localhost:8899/login_status

# 换号登录（强制忽略旧登录态、备份为 douyin_state.bak.json、走完整重新登录流程）
# 换号后服务占用的浏览器上下文会自动重建为最新账号
curl -X POST http://localhost:8899/login -H "Content-Type: application/json" \
     -d '{"force_new_account": true, "timeout_seconds": 600}'
# 取消
curl -X POST http://localhost:8899/login/cancel
"""
