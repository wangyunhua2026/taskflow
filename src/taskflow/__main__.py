"""`python -m taskflow` 的入口，等价于 `taskflow` 控制台脚本。"""

from __future__ import annotations

import sys

from .cli.main import main

if __name__ == "__main__":
    sys.exit(main())
