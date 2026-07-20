"""PyInstaller 入口，避免直接以脚本方式运行包内相对导入。"""

import os

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "0")

from app.core.config import ensure_runtime_dirs
from app.server import main


if __name__ == "__main__":
    ensure_runtime_dirs()
    main()
