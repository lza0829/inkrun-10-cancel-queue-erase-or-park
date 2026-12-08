#!/usr/bin/env python3
"""子进程：要么做一次剔除（消失/暂存），要么做一次开打手取下一笔。

由 dequeue_while_erase.py / kill_web_mid_erase.py 拉起，共享同一临时库与档目录。
判定以 stdout 打出 picked#<id> / erase#<id> 供父进程核对。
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
    mode = sys.argv[1]
    delay = float(sys.argv[2]) if len(sys.argv) > 2 else 0.0
    if delay > 0:
        time.sleep(delay)
    # 队列中第一笔排队号是本次场景刚入列的号：用最小 id 的排队笔作为“应剔”号。
    jobs = spool.list_jobs()
    queued = [j for j in jobs if j["status"] == "排队"]
    if not queued:
        print("nopick#none")
        return 0
    target = queued[0]
    if mode in ("消失", "暂存"):
        spool.erase_job(target["id"], mode)
        print(f"erase#{target['id']} mode={mode}")
    elif mode == "dequeue":
        try:
            got = spool.start_next("head-a")
            print(f"picked#{got['id']}")
        except ValueError as e:
            print(f"picked#none err={e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
