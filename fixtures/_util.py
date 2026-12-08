#!/usr/bin/env python3
"""夹具公用：把 API 拉起来（TestClient，无需真实端口）+ 断言小工具。

各脚本都跑在临时目录里，互不污染；通过环境变量把队列档目录指到临时路径。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
BACKEND = REPO / "backend"
# 依赖可能装在别处（离线镜像 / 临时 target），允许调用方透传 PYTHONPATH。
sys.path.insert(0, str(BACKEND))


def _prepare_env() -> dict:
    tmp = Path(tempfile.mkdtemp(prefix="inkrun-fix-"))
    os.environ["INKRUN_DB"] = str(tmp / "inkrun.db")
    os.environ["INKRUN_ERASE_DROP"] = str(tmp / "queue_erase_drop")
    os.environ["INKRUN_ERASE_PARK"] = str(tmp / "queue_erase_park")
    return {"tmp": tmp, "drop": Path(os.environ["INKRUN_ERASE_DROP"]), "park": Path(os.environ["INKRUN_ERASE_PARK"])}


def client():
    """返回 (TestClient, env)；模块级 seed_if_empty 已由 app.main 调用。"""
    env = _prepare_env()
    from fastapi.testclient import TestClient  # noqa: E402

    from app.main import app  # noqa: E402  (导入即 seed + 回收)

    return TestClient(app), env


def ok(cond, label: str) -> bool:
    print(("PASS " if cond else "FAIL ") + label)
    return bool(cond)


def finish(results) -> int:
    good = all(results)
    print("\n" + ("ALL PASS" if good else "SOME FAILED"))
    return 0 if good else 1


def enqueue(c, title: str, head="head-a", pages=1) -> dict:
    r = c.post("/api/作业", json={"title": title, "head_id": head, "pages": pages})
    r.raise_for_status()
    return r.json()


def erase(c, job_id: int, mode: str) -> dict:
    r = c.post(f"/api/作业/{job_id}/剔除", json={"mode": mode})
    r.raise_for_status()
    return r.json()


def jobs(c) -> list:
    return c.get("/api/作业").json()


def stash(c) -> list:
    return c.get("/api/暂存").json()


def seam(c) -> dict:
    return c.get("/api/合缝").json()
