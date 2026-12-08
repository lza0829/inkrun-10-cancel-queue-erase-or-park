from __future__ import annotations

import os

from app import archive
from app.db import db, dbr, dbw, rows, one, log

ERASABLE_STATUS = "排队"

# 仅测试夹具用：在剔除提交前插入可被杀死的窗口（毫秒）。生产默认为 0。
_ERASE_HOLD_MS = float(os.environ.get("INKRUN_ERASE_HOLD_MS", "0") or 0)


# --------------------------------------------------------------------------- #
# 只读视图
# --------------------------------------------------------------------------- #
def list_heads():
    with db() as con:
        return rows(con, "SELECT * FROM heads ORDER BY id")


def list_jobs():
    with db() as con:
        return rows(con, "SELECT * FROM jobs ORDER BY queue_pos, id")


def list_stash():
    with db() as con:
        return rows(con, "SELECT * FROM stash ORDER BY erased_pos, job_id")


def list_locks():
    with db() as con:
        return rows(
            con,
            """SELECT l.head_id, l.job_id, l.held, l.since, h.name AS head_name, h.state AS head_state
               FROM locks l JOIN heads h ON h.id = l.head_id ORDER BY l.head_id""",
        )


def get_paper():
    with db() as con:
        return one(con, "SELECT * FROM paper_path WHERE id = 1")


def get_policy():
    with db() as con:
        return one(con, "SELECT * FROM policy WHERE id = 1")


def list_erase_ops():
    with db() as con:
        return rows(con, "SELECT * FROM erase_ops ORDER BY id")


# --------------------------------------------------------------------------- #
# 策略 / 入队
# --------------------------------------------------------------------------- #
def save_policy(body: dict):
    with dbw() as con:
        con.execute(
            """UPDATE policy SET exclusive_mode=?, jam_fate=?, cancel_releases=?, requeue_front=?
               WHERE id=1""",
            (
                body.get("exclusive_mode", "独占开打"),
                body.get("jam_fate", "卡纸挂起"),
                1 if body.get("cancel_releases", True) else 0,
                1 if body.get("requeue_front", False) else 0,
            ),
        )
        log(con, "策略", "假脱机策略已保存")
        return one(con, "SELECT * FROM policy WHERE id = 1")


def _next_pos(con, statuses=("排队",)):
    """队尾位次：在这些状态里取最大 queue_pos 再 +1。

    入队/召回把「挂起」一并计入，避免新号的位次与仍持位的挂起稿撞号。
    """
    ph = ",".join("?" for _ in statuses)
    mx = one(
        con,
        f"SELECT COALESCE(MAX(queue_pos),0) AS m FROM jobs WHERE status IN ({ph})",
        tuple(statuses),
    )
    return int(mx["m"]) + 1


def enqueue(title: str, head_id: str, pages: int):
    with dbw() as con:
        head = one(con, "SELECT * FROM heads WHERE id=?", (head_id,))
        if not head:
            raise ValueError("机头不存在")
        pos = _next_pos(con, ("排队", "挂起"))
        cur = con.execute(
            "INSERT INTO jobs(title, head_id, pages, status, queue_pos) VALUES (?,?,?,?,?)",
            (title, head_id, max(1, pages), "排队", pos),
        )
        jid = cur.lastrowid
        log(con, "入队", f"作业#{jid}《{title}》进假脱机，位次 {pos}")
        return one(con, "SELECT * FROM jobs WHERE id=?", (jid,))


# --------------------------------------------------------------------------- #
# 开打 / 收口
# --------------------------------------------------------------------------- #
def _start_in_txn(con, job: dict):
    """在已持有写锁的事务内开打一笔作业（调用者已重读该行为最新状态）。"""
    if job["status"] not in ("排队", "挂起"):
        raise ValueError(f"作业状态为{job['status']}，不能开打")
    paper = one(con, "SELECT * FROM paper_path WHERE id=1")
    if paper and paper["jammed"]:
        raise ValueError("纸道卡纸，禁止开打")
    lock = one(con, "SELECT * FROM locks WHERE head_id=?", (job["head_id"],))
    if lock and lock["held"] and lock["job_id"] not in (None, job["id"]):
        raise ValueError("机头已被其它作业独占")
    con.execute(
        "UPDATE locks SET job_id=?, held=1, since=datetime('now') WHERE head_id=?",
        (job["id"], job["head_id"]),
    )
    con.execute("UPDATE heads SET state=? WHERE id=?", ("开打中", job["head_id"]))
    con.execute(
        "UPDATE jobs SET status=?, queue_pos=0, note=? WHERE id=?",
        ("开打中", "机头独占已落闩", job["id"]),
    )
    con.execute(
        "UPDATE paper_path SET sheet_in_path=1, note=? WHERE id=1",
        ("纸道有张在途",),
    )
    log(con, "开打", f"作业#{job['id']} 独占机头 {job['head_id']}")
    return one(con, "SELECT * FROM jobs WHERE id=?", (job["id"],))


def start_print(job_id: int):
    with dbw() as con:
        # 拿到写锁之后再读：若该号正被剔除飞行中的事务先行提交，
        # 这里读到的已不是「排队」，从而不会取到应消失笔。
        job = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
        if not job:
            raise ValueError("作业不存在")
        return _start_in_txn(con, job)


def start_next(head_id: str | None = None):
    """开打手取下一笔：同一写锁下挑选并开打队首排队作业。

    与剔除串行化：剔除飞行中时本事务会等其提交，重读后取到的下一笔
    绝不可能是已被消失的号；被暂存的号已离开 jobs，也不会被选中。
    """
    with dbw() as con:
        if head_id:
            job = one(
                con,
                """SELECT * FROM jobs WHERE status='排队' AND head_id=?
                   ORDER BY queue_pos, id LIMIT 1""",
                (head_id,),
            )
        else:
            job = one(
                con,
                "SELECT * FROM jobs WHERE status='排队' ORDER BY queue_pos, id LIMIT 1",
            )
        if not job:
            raise ValueError("假脱机列无可开打排队作业")
        return _start_in_txn(con, job)


def finish_print(job_id: int):
    with dbw() as con:
        job = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
        if not job:
            raise ValueError("作业不存在")
        if job["status"] != "开打中":
            raise ValueError("仅开打中作业可收口")
        paper = one(con, "SELECT * FROM paper_path WHERE id=1")
        if paper and paper["jammed"]:
            raise ValueError("卡纸未清，不能收口成功")
        con.execute(
            "UPDATE jobs SET status=?, note=? WHERE id=?",
            ("已完成", "假脱机收口", job_id),
        )
        con.execute(
            "UPDATE heads SET state=?, pages_done=pages_done+? WHERE id=?",
            ("空闲", job["pages"], job["head_id"]),
        )
        con.execute(
            "UPDATE locks SET job_id=NULL, held=0, since=NULL WHERE head_id=?",
            (job["head_id"],),
        )
        con.execute(
            "UPDATE paper_path SET sheet_in_path=0, note=? WHERE id=1",
            ("纸道清空",),
        )
        log(con, "收口", f"作业#{job_id} 完成，释放独占")
        return one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))


def set_jam(jammed: bool, note: str = ""):
    with dbw() as con:
        policy = one(con, "SELECT * FROM policy WHERE id=1")
        con.execute(
            "UPDATE paper_path SET jammed=?, note=? WHERE id=1",
            (1 if jammed else 0, note or ("卡纸检出" if jammed else "卡纸已清")),
        )
        if jammed:
            active = rows(con, "SELECT * FROM jobs WHERE status='开打中'")
            fate = (policy or {}).get("jam_fate") or "卡纸挂起"
            for j in active:
                if fate == "卡纸作废":
                    con.execute(
                        "UPDATE jobs SET status=?, note=? WHERE id=?",
                        ("已作废", "卡纸作废", j["id"]),
                    )
                    con.execute(
                        "UPDATE locks SET job_id=NULL, held=0, since=NULL WHERE head_id=?",
                        (j["head_id"],),
                    )
                    con.execute("UPDATE heads SET state=? WHERE id=?", ("空闲", j["head_id"]))
                else:
                    con.execute(
                        "UPDATE jobs SET status=?, note=? WHERE id=?",
                        ("挂起", "卡纸挂起待清", j["id"]),
                    )
                    con.execute("UPDATE heads SET state=? WHERE id=?", ("卡纸", j["head_id"]))
            log(con, "卡纸", f"纸道卡纸 · 命运={fate}")
        else:
            for h in rows(con, "SELECT * FROM heads WHERE state='卡纸'"):
                lock = one(con, "SELECT * FROM locks WHERE head_id=?", (h["id"],))
                if lock and lock["held"]:
                    con.execute("UPDATE heads SET state=? WHERE id=?", ("开打中", h["id"]))
                else:
                    con.execute("UPDATE heads SET state=? WHERE id=?", ("空闲", h["id"]))
            log(con, "清卡", "纸道卡纸已清除")
        return one(con, "SELECT * FROM paper_path WHERE id=1")


def cancel_job(job_id: int):
    with dbw() as con:
        job = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
        if not job:
            raise ValueError("作业不存在")
        if job["status"] in ("已完成", "已取消", "已作废"):
            raise ValueError("终态作业不能取消")
        policy = one(con, "SELECT * FROM policy WHERE id=1")
        release = bool((policy or {}).get("cancel_releases", 1))
        con.execute(
            "UPDATE jobs SET status=?, note=? WHERE id=?",
            ("已取消", "操作员取消", job_id),
        )
        if release or job["status"] == "开打中":
            con.execute(
                "UPDATE locks SET job_id=NULL, held=0, since=NULL WHERE head_id=? AND (job_id=? OR held=1)",
                (job["head_id"], job_id),
            )
            con.execute("UPDATE heads SET state=? WHERE id=?", ("空闲", job["head_id"]))
            con.execute(
                "UPDATE paper_path SET sheet_in_path=0, note=? WHERE id=1",
                ("取消后纸道清空",),
            )
        log(con, "取消", f"作业#{job_id} 已取消 · 释放独占={1 if release else 0}")
        return one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))


def requeue_job(job_id: int):
    with dbw() as con:
        job = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
        if not job:
            raise ValueError("作业不存在")
        if job["status"] not in ("挂起", "已取消", "已作废"):
            raise ValueError("仅挂起/取消/作废可重排队")
        policy = one(con, "SELECT * FROM policy WHERE id=1")
        front = bool((policy or {}).get("requeue_front", 0))
        if front:
            con.execute("UPDATE jobs SET queue_pos = queue_pos + 1 WHERE status='排队'")
            pos = 1
        else:
            mx = one(con, "SELECT COALESCE(MAX(queue_pos),0) AS m FROM jobs WHERE status='排队'")
            pos = int(mx["m"]) + 1
        con.execute(
            "UPDATE jobs SET status=?, queue_pos=?, note=? WHERE id=?",
            ("排队", pos, "重排队入列", job_id),
        )
        lock = one(con, "SELECT * FROM locks WHERE head_id=? AND job_id=?", (job["head_id"], job_id))
        if lock and lock["held"]:
            con.execute(
                "UPDATE locks SET job_id=NULL, held=0, since=NULL WHERE head_id=?",
                (job["head_id"],),
            )
            con.execute("UPDATE heads SET state=? WHERE id=?", ("空闲", job["head_id"]))
        log(con, "重排", f"作业#{job_id} 重回假脱机 · 位次={pos} · 插队={1 if front else 0}")
        return one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))


# --------------------------------------------------------------------------- #
# 剔除收口：过两档，必落一个档，两档不可同时当真，不可串档
# --------------------------------------------------------------------------- #
def _snapshot(job: dict) -> dict:
    return {
        "id": job["id"],
        "title": job["title"],
        "head_id": job["head_id"],
        "pages": job["pages"],
        "status": job["status"],
        "queue_pos": job["queue_pos"],
        "note": job["note"],
    }


def _park_to_stash(con, job: dict, pos: int) -> None:
    con.execute(
        """INSERT INTO stash(job_id, title, head_id, pages, erased_pos, note)
           VALUES (?,?,?,?,?,?)""",
        (job["id"], job["title"], job["head_id"], job["pages"], pos, "暂存待召"),
    )
    con.execute("DELETE FROM jobs WHERE id=?", (job["id"],))


def erase_job(job_id: int, mode: str):
    """把一笔排队作业按 mode 剔除。

    mode='消失'：作业行整行删除，只留遗骸档（开打手取不到、暂存匣无该号）。
    mode='暂存'：作业行搬进暂存匣，留去向档（可召回，召回后仍是同一号）。
    仅排队作业可剔除：排队从不占机头，故剔除/暂存/召回都不会偷占机头。
    未确认 = 事务未提交：进程被杀则 DB 回滚到剔除前，游离档由启动回收；
    本进程内异常失败则当场撤掉归档，保证目录立刻干净。
    旧档的删除只在本事务**提交之后**才做：提交失败则旧档仍在，DB 指针不悬空。
    """
    if mode not in (archive.MODE_DROP, archive.MODE_PARK):
        raise ValueError(f"未知剔除档：{mode}")
    written: list[str] = []
    to_remove: list[str] = []
    try:
        with dbw(_ERASE_HOLD_MS) as con:
            job = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
            if job is not None:
                # 首次剔除：必须是排队笔。
                if job["status"] != ERASABLE_STATUS:
                    raise ValueError(f"作业#{job_id} 状态为{job['status']}，仅排队作业可剔除")
                snapshot = _snapshot(job)
                pos = int(job["queue_pos"])
                # 先把剔除档写盘（提交前），再动 DB。若此间被杀，档成游离档，
                # DB 未提交仍显示原排队笔 —— 列上退回剔除前。
                path = archive.write_archive(mode, job_id, snapshot)
                written.append(str(path))
                if mode == archive.MODE_DROP:
                    con.execute("DELETE FROM jobs WHERE id=?", (job_id,))
                else:
                    _park_to_stash(con, job, pos)
                con.execute(
                    """INSERT INTO erase_ops(job_id, mode, dir, file, snapshot, recalled)
                       VALUES (?,?,?,?,?,0)""",
                    (job_id, mode, str(path.parent), path.name, _json(snapshot)),
                )
                log(con, "剔除", f"作业#{job_id} 以「{mode}」档剔除")
                result = _erase_result(con, job_id)
            else:
                # 已剔除过：允许「改口」对调，但同一号不能同时在两档为真。
                op = one(
                    con,
                    "SELECT * FROM erase_ops WHERE job_id=? ORDER BY id DESC LIMIT 1",
                    (job_id,),
                )
                if op is None:
                    raise ValueError("作业不存在")
                if op["recalled"]:
                    raise ValueError("该作业已召回，不能再次剔除")
                if op["mode"] == mode:
                    # 同档重提：幂等，不算新增。
                    result = _erase_result(con, job_id)
                else:
                    result = _flip_mode(con, job_id, op, mode, written, to_remove)
    except Exception:
        # 事务已回滚：撤掉本次写出的新归档，旧档未删，目录保持提交前模样。
        for p in written:
            archive.remove_archive(p)
        raise
    # 提交成功后，才真正删除被对调/替换掉的旧档。
    for p in to_remove:
        archive.remove_archive(p)
    return result


def _flip_mode(con, job_id: int, op: dict, mode: str, written: list[str], to_remove: list[str]):
    """改口后必须对调：drop <-> park 互换，档与集合同步换边。"""
    snapshot = _json_load(op["snapshot"])
    if mode == archive.MODE_DROP:
        # park -> drop：从暂存匣撤下，改留遗骸档。
        con.execute("DELETE FROM stash WHERE job_id=?", (job_id,))
    else:
        # drop -> park：按快照重建暂存匣行。
        con.execute(
            """INSERT OR REPLACE INTO stash(job_id, title, head_id, pages, erased_pos, note)
               VALUES (?,?,?,?,?,?)""",
            (
                job_id,
                snapshot["title"],
                snapshot["head_id"],
                snapshot["pages"],
                int(snapshot.get("queue_pos") or 0),
                "暂存待召",
            ),
        )
    path = archive.write_archive(mode, job_id, snapshot)
    written.append(str(path))
    con.execute(
        "UPDATE erase_ops SET mode=?, dir=?, file=? WHERE id=?",
        (mode, str(path.parent), path.name, op["id"]),
    )
    # 旧档等到提交后再删。
    to_remove.append(str(archive.op_path(op)))
    log(con, "改口", f"作业#{job_id} 剔除档对调为「{mode}」")
    return _erase_result(con, job_id)


def recall_job(job_id: int):
    """从暂存匣召回同一号，回可开打集合（排队），且召回前绝不占机头。"""
    to_remove: list[str] = []
    with dbw() as con:
        item = one(con, "SELECT * FROM stash WHERE job_id=?", (job_id,))
        if item is None:
            raise ValueError("暂存匣无此号，召回无从谈起")
        op = one(
            con,
            "SELECT * FROM erase_ops WHERE job_id=? AND mode=? AND recalled=0 ORDER BY id DESC LIMIT 1",
            (job_id, archive.MODE_PARK),
        )
        if op is None:
            raise ValueError("无暂存档可召回")
        # 同号回列：仍用原 job_id，位次落到队尾（挂起稿一并计入防撞号）。
        pos = _next_pos(con, ("排队", "挂起"))
        con.execute(
            """INSERT INTO jobs(id, title, head_id, pages, status, queue_pos, note)
               VALUES (?,?,?,?,?,?,?)""",
            (job_id, item["title"], item["head_id"], item["pages"], "排队", pos, "暂存召回"),
        )
        con.execute("DELETE FROM stash WHERE job_id=?", (job_id,))
        con.execute("UPDATE erase_ops SET recalled=1 WHERE id=?", (op["id"],))
        # 去向档等到提交后再删（提交失败则档仍在，与回滚后的暂存匣一致）。
        to_remove.append(str(archive.op_path(op)))
        log(con, "召回", f"作业#{job_id} 自暂存匣召回，回排队 · 位次={pos}")
        result = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
    for p in to_remove:
        archive.remove_archive(p)
    return result


def _erase_result(con, job_id: int) -> dict:
    op = one(
        con,
        "SELECT * FROM erase_ops WHERE job_id=? ORDER BY id DESC LIMIT 1",
        (job_id,),
    )
    in_jobs = one(con, "SELECT * FROM jobs WHERE id=?", (job_id,))
    in_stash = one(con, "SELECT * FROM stash WHERE job_id=?", (job_id,))
    return {
        "job_id": job_id,
        "mode": op["mode"] if op else None,
        "失于可开打集合": in_jobs is None,
        "在暂存匣": in_stash is not None,
        "档": op["file"] if op else None,
    }


def _json(d: dict) -> str:
    import json

    return json.dumps(d, ensure_ascii=False)


def _json_load(s: str) -> dict:
    import json

    return json.loads(s)


# --------------------------------------------------------------------------- #
# 合缝：列、暂存匣、开打手、事记一次对完
# --------------------------------------------------------------------------- #
def verify_seam():
    with dbr() as con:
        jobs = rows(con, "SELECT * FROM jobs ORDER BY id")
        stash = rows(con, "SELECT * FROM stash ORDER BY job_id")
        ops = rows(con, "SELECT * FROM erase_ops ORDER BY id")
        locks = rows(
            con,
            """SELECT l.head_id, l.job_id, l.held, h.state AS head_state
               FROM locks l JOIN heads h ON h.id = l.head_id""",
        )
        paper = one(con, "SELECT * FROM paper_path WHERE id=1")
        issues: list[str] = []

        job_ids = {j["id"] for j in jobs}
        stash_ids = {s["job_id"] for s in stash}
        # 消失与暂存不串档：同一号不能既在列又不在列地自相矛盾。
        if job_ids & stash_ids:
            issues.append(
                "同一号同时出现在假脱机列与暂存匣：" + ",".join(map(str, sorted(job_ids & stash_ids)))
            )

        for lk in locks:
            if lk["held"] and lk["job_id"]:
                j = one(con, "SELECT * FROM jobs WHERE id=?", (lk["job_id"],))
                if not j:
                    issues.append(f"独占闩挂着不存在的作业#{lk['job_id']}")
                elif j["status"] not in ("开打中", "挂起"):
                    issues.append(f"机头 {lk['head_id']} 仍占作业#{lk['job_id']}，但作业已是{j['status']}")
                if lk["head_state"] == "空闲":
                    issues.append(f"机头 {lk['head_id']} 闩仍占，态却是空闲")
            if not lk["held"] and lk["head_state"] == "开打中":
                issues.append(f"机头 {lk['head_id']} 无闩却显示开打中")

        printing = [j for j in jobs if j["status"] == "开打中"]
        if printing and paper and not paper["sheet_in_path"] and not paper["jammed"]:
            issues.append("有开打中作业，纸道却无在途张")

        # 剔除档与集合对读：每笔未召回剔除都在对应档有档，且落点唯一。
        live_ops = [op for op in ops if not op["recalled"]]
        for op in live_ops:
            if not archive.read_archive(archive.op_path(op)):
                issues.append(f"作业#{op['job_id']} 的剔除档缺失：{op['file']}")
            if op["mode"] == archive.MODE_DROP:
                if op["job_id"] in job_ids or op["job_id"] in stash_ids:
                    issues.append(f"作业#{op['job_id']} 记作消失，却仍可被取到")
            elif op["mode"] == archive.MODE_PARK:
                if op["job_id"] in job_ids:
                    issues.append(f"作业#{op['job_id']} 记作暂存，却仍在可开打集合")
                elif op["job_id"] not in stash_ids:
                    issues.append(f"作业#{op['job_id']} 记作暂存，暂存匣却无此号")
        # 两档同时当真 / 串档：一个号不能有多笔未召回且模式不同的记档。
        seen: dict[int, str] = {}
        for op in live_ops:
            if op["job_id"] in seen and seen[op["job_id"]] != op["mode"]:
                issues.append(f"作业#{op['job_id']} 同时挂在两档：{seen[op['job_id']]} / {op['mode']}")
            seen[op["job_id"]] = op["mode"]

        return {
            "一致": len(issues) == 0,
            "问题": issues,
            "作业数": len(jobs),
            "开打中": len(printing),
            "暂存数": len(stash),
            "剔除档数": len(live_ops),
            "纸道卡纸": bool(paper and paper["jammed"]),
        }


def list_events(limit: int = 80):
    with db() as con:
        return rows(con, "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))
