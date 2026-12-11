Python 3.12.13 标准库 sqlite3 的最小回退副本（Windows x64）
============================================================

用途
----
部分旧版主程序（例如 2.0.1.0 正式版）的 PyInstaller 包漏打了 sqlite3，
而本插件的笔迹持久化需要它。插件 `main.py` 会先 `import sqlite3`，
仅当运行时没有 sqlite3 时才把本目录加入 `sys.path` 作为回退。

内容
----
- `sqlite3/`：CPython 3.12.13 的 `sqlite3` 包（`__init__.py`、`dbapi2.py`）
- `_sqlite3.pyd.bin`：CPython 3.12 Windows x64 扩展模块（`cw-plugin-pack` 会忽略 `*.pyd`，
  因此改名 `.pyd.bin`，由插件 `main.py` 在回退时用 `ExtensionFileLoader` 手动加载）
- `sqlite3.dll`：SQLite 3.53.1（公共领域）
- `PYTHON_LICENSE.txt`：CPython 许可证（PSF-2.0）

说明
----
- 只供 Python 3.12 / 64 位 Windows 的旧主程序使用；新版主程序自带 sqlite3 时不会加载本目录。
- 升级插件所支持的 Python 版本时，需要同步替换这里的 pyd/dll 与纯 Python 包。
