#!/usr/bin/env python3
"""stash_recall_same_id：暂存召回同号，且「改口后必须对调」。

四段：
  1) 暂存 -> 召回，同号回列。
  2) 改口 drop->park、再 park->drop，两档对调，档与集合同步换边。
  3) 永远只消失则不算交付：消失档不可召回（召回应被拒）。
  4) 两档同时当真必须被合缝揪出（构造串档后合缝应报问题）。
"""
import _util as U


def main() -> int:
    c, env = U.client()
    res = []

    # 1) 暂存 -> 召回同号
    a = U.enqueue(c, "A")
    U.erase(c, a["id"], "暂存")
    rec = c.post(f"/api/暂存/{a['id']}/召回").json()
    res.append(U.ok(rec["id"] == a["id"] and rec["status"] == "排队", "召回：同号回可开打集合"))

    # 2) 改口对调
    b = U.enqueue(c, "B")
    r1 = U.erase(c, b["id"], "消失")
    r2 = U.erase(c, b["id"], "暂存")  # 改口 drop->park
    res.append(U.ok(r2["mode"] == "暂存" and r2["在暂存匣"], "改口 drop->park：进暂存匣"))
    r3 = U.erase(c, b["id"], "消失")  # 改口 park->drop
    res.append(U.ok(r3["mode"] == "消失" and not r3["在暂存匣"], "改口 park->drop：出暂存匣"))
    res.append(U.ok([x["id"] for x in U.jobs(c) if x["id"] == b["id"]] == [], "改口后：列上无此号"))
    res.append(U.ok((env["drop"] / f"job-{b['id']}.json").exists(), "改口后：档落在消失目录"))
    res.append(U.ok(not (env["park"] / f"job-{b['id']}.json").exists(), "改口后：暂存目录已清"))
    res.append(U.ok(U.seam(c)["一致"], "改口后：合缝一致，不同时当真"))

    # 3) 永远只消失则不算交付：消失档不可召回
    d = U.enqueue(c, "D")
    U.erase(c, d["id"], "消失")
    r = c.post(f"/api/暂存/{d['id']}/召回")
    res.append(U.ok(r.status_code == 400, "消失档：召回被拒（未转入暂存匣不算交付）"))
    res.append(U.ok(U.stash(c) == [], "消失档：暂存匣始终为空"))

    # 4) 串档构造应被合缝揪出：直接往 stash 写一个也处于消失档的号
    from app.db import dbw  # noqa: E402
    from app import archive  # noqa: E402

    with dbw() as con:
        # 让 d 同时「记作消失」且出现在暂存匣 —— 正是禁止的串档。
        con.execute(
            "INSERT OR REPLACE INTO stash(job_id,title,head_id,pages,erased_pos,note) VALUES (?,?,?,?,?,?)",
            (d["id"], "D", "head-a", 1, 1, "串档伪造"),
        )
    s = U.seam(c)
    res.append(U.ok(not s["一致"], "合缝：两档同时当真被抓出"))
    res.append(U.ok(any("同时" in p or "仍可被取到" in p or "仍在可开打" in p for p in s["问题"]), "合缝：问题描述点明串档"))
    return U.finish(res)


if __name__ == "__main__":
    raise SystemExit(main())
