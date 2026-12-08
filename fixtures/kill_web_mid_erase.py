#!/usr/bin/env python3
"""kill_web_mid_erase：剔除未确认时杀会话。

进程 W 进入一次剔除，在**提交前**被 SIGKILL。因为未确认=未提交，DB 回滚，
列上必须退回剔除前（#1 仍是排队）。子进程留下的游离剔除档由下次启动
（app.main 导入时的 recover_erases）回收，目录与集合重新对得上。
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import _util as U

WORKER = Path(__file__).resolve().parent / "_kill_worker.py"


def main() -> int:
    c, env = U.client()
    a = U.enqueue(c, "待剔-杀会话")
    b = U.enqueue(c, "邻笔-不该多剔")

    e = dict(os.environ)
    e["INKRUN_DB"] = os.environ["INKRUN_DB"]
    e["INKRUN_ERASE_DROP"] = os.environ["INKRUN_ERASE_DROP"]
    e["INKRUN_ERASE_PARK"] = os.environ["INKRUN_ERASE_PARK"]
    e["INKRUN_ERASE_HOLD_MS"] = "1200"
    e["PYTHONPATH"] = os.environ.get("PYTHONPATH", str(U.BACKEND))

    proc = subprocess.Popen(
        [sys.executable, str(WORKER), str(a["id"])],
        env=e,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    # W 先打 starting，随后进入 erase；等 dbw 的飞行标记文件出现即确认
    # 「归档已写盘、行已删、尚未 COMMIT」，此刻 SIGKILL 最稳。
    assert "starting" in proc.stdout.readline()
    flag = Path(os.environ["INKRUN_DB"]).parent / "inkrun-erase.flying"
    deadline = time.time() + 10
    while not flag.exists():
        if time.time() > deadline:
            proc.kill()
            raise SystemExit("FAIL worker 未进入飞行窗口")
        time.sleep(0.02)
    # 归档已写盘、DB 已 DELETE 但未 COMMIT —— 杀。
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait(timeout=10)

    results = []
    # 被杀后立刻看：列上必须退回剔除前（进程是新连接，能读到回滚后的真值）。
    cur = U.jobs(c)
    results.append(U.ok(a["id"] in [x["id"] for x in cur], "杀会话后：被剔号仍在列（退回剔除前）"))
    results.append(U.ok(b["id"] in [x["id"] for x in cur], "杀会话后：邻笔不受影响"))
    # 子进程已写出的游离档此刻还在磁盘上。
    orphan = env["drop"] / f"job-{a['id']}.json"
    results.append(U.ok(orphan.exists(), "杀会话后：游离剔除档尚在磁盘（未确认）"))

    # 模拟下次启动：重建进程内 app（触发 recover_erases）。
    for mod in list(sys.modules):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]
    import importlib  # noqa: E402

    app_main = importlib.import_module("app.main")  # noqa: F401
    from fastapi.testclient import TestClient

    c2 = TestClient(app_main.app)
    results.append(U.ok(not orphan.exists(), "重启回收：游离剔除档已清"))
    cur2 = c2.get("/api/作业").json()
    results.append(U.ok(a["id"] in [x["id"] for x in cur2], "重启回收后：列仍退回剔除前"))
    results.append(U.ok(c2.get("/api/合缝").json()["一致"], "重启回收后：合缝一致"))
    return U.finish(results)


if __name__ == "__main__":
    raise SystemExit(main())
