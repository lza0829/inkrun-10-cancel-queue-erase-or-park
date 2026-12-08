#!/usr/bin/env python3
"""dequeue_while_erase：剔除飞行中，开打手取下一笔。

不得取到应消失笔，也不得和暂存选择对打。本夹具用**两个真实进程** +
SQLite 写锁（BEGIN IMMEDIATE）+ 提交前窗口来真正并发：

  进程 E：拿写锁、删 #1（消失档归档已写盘）、在提交前停 INKRUN_ERASE_HOLD_MS。
  进程 D：稍后调 start_next；它必须阻塞在写锁上，待 E 提交后**重读**再挑，
          只会挑到 #2，绝不可能挑到 #1。

同时再跑一遍暂存选择：E2 暂存 #1 时，D2 的 start_next 也必须只取 #2。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import _util as U

WORKER = Path(__file__).resolve().parent / "_dequeue_worker.py"


def _spawn(env, mode: str, start_delay: float) -> subprocess.Popen:
    e = dict(os.environ)
    e["INKRUN_DB"] = os.environ["INKRUN_DB"]
    e["INKRUN_ERASE_DROP"] = os.environ["INKRUN_ERASE_DROP"]
    e["INKRUN_ERASE_PARK"] = os.environ["INKRUN_ERASE_PARK"]
    e["INKRUN_ERASE_HOLD_MS"] = "600"
    # 让两个进程都复用当前解释器与依赖路径。
    e["PYTHONPATH"] = os.environ.get("PYTHONPATH", str(U.BACKEND))
    return subprocess.Popen(
        [sys.executable, str(WORKER), mode, str(start_delay)],
        env=e,
        stdout=subprocess.PIPE,
        text=True,
    )


def _reset_state(c) -> None:
    """场景之间把库恢复到干净态（清作业、放闩、机头空闲、纸道清空）。"""
    from app.db import dbw

    with dbw() as con:
        con.execute("DELETE FROM jobs")
        con.execute("DELETE FROM stash")
        con.execute("DELETE FROM erase_ops")
        con.execute("UPDATE locks SET job_id=NULL, held=0, since=NULL")
        con.execute("UPDATE heads SET state='空闲'")
        con.execute("UPDATE paper_path SET jammed=0, sheet_in_path=0, note='纸道清空' WHERE id=1")


def main() -> int:
    c, env = U.client()
    # 两个独立子场景，各自清库重来。
    results = []

    for erase_mode in ("消失", "暂存"):
        _reset_state(c)
        # 重置作业：直接经 API 建 #1/#2（id 递增由 sqlite AUTOINCREMENT 管；
        # 每次新进程连的是同一临时库，用唯一标题区分即可）。
        a = U.enqueue(c, f"待剔-{erase_mode}")
        b = U.enqueue(c, f"应取-{erase_mode}")

        # 同步起点：先让 E 抢到锁并进入飞行窗口，D 再启动。
        e_proc = _spawn(env, erase_mode, -0.15)  # E 立即开始（负延迟表示不等）
        d_proc = _spawn(env, "dequeue", 0.15)    # D 迟 150ms，落在 E 的 hold 窗口内

        e_out = e_proc.communicate(timeout=30)[0].strip()
        d_out = d_proc.communicate(timeout=30)[0].strip()

        results.append(U.ok(f"erase#{a['id']}" in e_out, f"[{erase_mode}] E 剔除了 #{a['id']}"))
        results.append(U.ok(f"picked#{b['id']}" in d_out, f"[{erase_mode}] 开打手取到下一笔 #{b['id']}（非应消失笔）"))
        results.append(U.ok(f"picked#{a['id']}" not in d_out, f"[{erase_mode}] 开打手没取到应消失笔 #{a['id']}"))

        # 列里只剩 #2 且为开打中；被剔的 #1 不在列。
        cur = U.jobs(c)
        results.append(U.ok([x["id"] for x in cur if x["status"] == "开打中"] == [b["id"]], f"[{erase_mode}] #{b['id']} 开打中，列上无 #{a['id']}"))
        results.append(U.ok(a["id"] not in [x["id"] for x in cur], f"[{erase_mode}] 列上无被剔号 #{a['id']}"))
        results.append(U.ok(U.seam(c)["一致"], f"[{erase_mode}] 合缝一致"))

    return U.finish(results)


if __name__ == "__main__":
    raise SystemExit(main())
