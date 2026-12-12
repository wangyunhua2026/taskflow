"""PyInstaller 打包入口：把桌面启动器冻结为单文件 exe。

仅用于 ``build-exe.ps1``；运行源码时不需要这个文件。
"""

import sys

from taskflow.desktop import main

if __name__ == "__main__":
    sys.exit(main())
