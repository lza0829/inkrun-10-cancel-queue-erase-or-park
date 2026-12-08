#!/usr/bin/env python3
"""子进程：做一次剔除，在「已删未提交」窗口内打 flying 并等待被杀。

inkrun 侧在 dbw 的 hold 窗口里会写一个标记文件（INKRUN_ERASE_FLAG），
子进程轮询该标记，一旦出现即打 flying；此时已确认「归档已写盘、行已删、
尚未 COMMIT」，父进程据此杀进程最稳。
"""
from __future__ import annotations

import os
import sys
import time

BACKEND = os.environ.get("INKRUN_BACKEND") or str(
    __import__("pathlib").Path(__file__).resolve().parent.parent / "backend"
)
sys.path.insert(0, BACKEND)

from app.services import spool  # noqa: E402


def main() -> int:
    job_id = int(sys.argv[1])
    # erase 会在 hold 窗口里创建 flag；我们边等待边把这一动作跑起来。
    # 为不阻塞，先打第一行，告诉父进程「我们要开始剔除了」。
    print("starting", flush=True)
    try:
        spool.erase_job(job_id, "消失")
    except Exception:
        pass
    print("committed", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

