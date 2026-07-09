"""兼容旧启动入口：实际 FastAPI app 已迁到 app.main。"""

import argparse
import asyncio
import sys

import uvicorn

if sys.platform == "win32":
    import io

    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from .core import config
from .main import app
from .services.login_service import login_mode


def main():
    parser = argparse.ArgumentParser(description="抖音自动评论监听服务")
    parser.add_argument("--login", action="store_true", help="首次登录模式（生成用户登录态文件）")
    parser.add_argument(
        "--user-id",
        default=config.DEFAULT_USER_ID,
        help="登录态文件对应的用户 ID（保存为 app/user_state/<user_id>.json）",
    )
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8899)
    parser.add_argument("--headless", action="store_true", help="无头浏览器（不弹出窗口）")
    parser.add_argument(
        "--no-warmup",
        action="store_true",
        help="全局关闭 warmup（进入视频后不再随机挂机 8-20s）。调试或可信环境用。",
    )
    args = parser.parse_args()

    if args.login:
        asyncio.run(login_mode(args.user_id))
    else:
        app.state.user_id = args.user_id
        app.state.headless = args.headless
        app.state.warmup = not args.no_warmup
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
