# Windows EXE 打包说明

这个项目建议在 Windows 环境本机打包，产物才会是可直接运行的 `.exe`。

## 为什么不能直接在当前环境产出 Windows exe

当前工作环境是 macOS，`PyInstaller` 不能跨平台把 macOS Python 程序直接编译成 Windows `.exe`。  
所以这里已经把打包所需文件准备好了，你只需要在 Windows 上执行一次脚本即可。

## 已准备好的文件

- `launcher.py`
- `douyin_server.spec`
- `build_exe.bat`
- `requirements-build.txt`

## Windows 打包步骤

1. 安装 Python 3.13（或与你项目依赖兼容的版本）
2. 在项目根目录创建虚拟环境：

```bat
py -3.13 -m venv .venv
```

3. 安装打包依赖（也可跳过，`build_exe.bat` 会自动安装）：

```bat
.venv\Scripts\python.exe -m pip install -r requirements-build.txt
```

4. 直接运行：

```bat
build_exe.bat
```

成功后产物在：

```text
dist\DouyinAutoReplyServer.exe
```

## 首次运行

先登录：

```bat
dist\DouyinAutoReplyServer.exe --login --user-id 1001
```

再启动服务：

```bat
dist\DouyinAutoReplyServer.exe --user-id 1001 --port 8899
```

## 打包后的数据目录

为了避免 `--onefile` 模式把登录态写进临时目录，程序在打包运行后会把运行数据写到：

- `exe` 同级目录下的 `app_data\user_state`
- `exe` 同级目录下的 `snapshots`
- `exe` 同级目录下的 `errors`
- `exe` 同级目录下的 `recent_replies.json`

如果你想自定义登录态目录，可以设置环境变量：

```bat
set DOUYIN_USER_STATE_DIR=D:\douyin-users
```

## 注意

- `playwright install chromium` 已包含在 `build_exe.bat` 里
- 抖音登录态仍需首次人工登录
- 建议不要把 exe 放到 `Program Files` 这类受限目录运行
- 运行时会自动创建 `app_data`、`snapshots`、`errors` 等目录，不依赖当前命令行所在目录
