"""剔除收口（erase close-out）的落盘与回收。

两档各写一个目录：
  queue_erase_drop/  —— 消失档：作业行从假脱机列整行删除，档即其遗骸。
  queue_erase_park/  —— 暂存档：作业行从假脱机列搬进暂存匣，档即其去向。

写入顺序（关键）：
  1. 先在内存里算好快照与目标文件名；
  2. 把剔除档**写盘并 fsync**（原子落盘）；
  3. 再在 DB 事务里改 jobs/暂存匣并登记 erase_ops；
  4. 提交。
真正的「确认」以提交为准：提交前进程被杀，DB 回滚到剔除前，而磁盘上
可能还留着第 2 步的游离档 —— 启动时由 recover_orphans() 依据 erase_ops
是否有对应已提交记录来清掉游离档，保证列上退回剔除前、目录与集合一致。
"""
from __future__ import annotations
import json
import os
import tempfile
from pathlib import Path

from app.config import ERASE_DROP_DIR, ERASE_PARK_DIR

MODE_DROP = "消失"
MODE_PARK = "暂存"

DIR_FOR_MODE = {
    MODE_DROP: ERASE_DROP_DIR,
    MODE_PARK: ERASE_PARK_DIR,
}


def _dir_for(mode: str) -> Path:
    try:
        return DIR_FOR_MODE[mode]
    except KeyError as e:  # pragma: no cover - guarded by callers
        raise ValueError(f"未知剔除档：{mode}") from e


def _file_name(job_id: int) -> str:
    return f"job-{job_id}.json"


def write_archive(mode: str, job_id: int, snapshot: dict) -> Path:
    """在提交前把剔除档原子写盘。返回最终路径。"""
    d = _dir_for(mode)
    d.mkdir(parents=True, exist_ok=True)
    final = d / _file_name(job_id)
    payload = {
        "mode": mode,
        "job_id": job_id,
        "snapshot": snapshot,
    }
    # 先写临时文件再 os.replace，fsync 目录项，保证半写档不冒充完整档。
    fd, tmp = tempfile.mkstemp(dir=str(d), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, final)
        _fsync_dir(d)
    except Exception:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    return final


def _fsync_dir(d: Path) -> None:
    try:
        dfd = os.open(str(d), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def remove_archive(path: str | os.PathLike) -> None:
    try:
        Path(path).unlink()
    except FileNotFoundError:
        pass


def read_archive(path: str | os.PathLike) -> dict | None:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def op_path(op: dict) -> Path:
    """erase_ops 行 -> 剔除档全路径（dir 与 file 分列存储）。"""
    return Path(op["dir"]) / op["file"]


def scan_dir(mode: str) -> list[str]:
    d = _dir_for(mode)
    if not d.exists():
        return []
    return sorted(p.name for p in d.iterdir() if p.suffix == ".json" and p.name.startswith("job-"))


def recover_orphans(con) -> int:
    """清理「提交前被杀」留下的游离剔除档。

    合法剔除档一定能在 erase_ops 找到对应 (dir,file) 记录；找不到的即为
    游离档（对应 DB 已被回滚），删除它，让目录与集合对得上。
    """
    known = {
        (r["dir"], r["file"])
        for r in con.execute("SELECT dir, file FROM erase_ops").fetchall()
    }
    removed = 0
    for mode in (MODE_DROP, MODE_PARK):
        d = _dir_for(mode)
        if not d.exists():
            continue
        for p in d.iterdir():
            if not (p.is_file() and p.suffix == ".json" and p.name.startswith("job-")):
                continue
            if (str(d), p.name) not in known:
                try:
                    p.unlink()
                    removed += 1
                except FileNotFoundError:
                    pass
    return removed
