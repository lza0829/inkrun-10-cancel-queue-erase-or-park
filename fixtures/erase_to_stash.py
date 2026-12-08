#!/usr/bin/env python3
"""erase_to_stash：暂存档。

暂存档只能认：作业**转入暂存匣**，可召回；召回前**不占机头**，召回后**同号**
回到可开打集合、号仍是 queue-park 那笔。
"""
import _util as U


def main() -> int:
    c, env = U.client()
    j = U.enqueue(c, "乙报表")
    res = [U.erase(c, j["id"], "暂存")]
    res.append(U.ok(res[0]["在暂存匣"], "暂存档：进暂存匣"))
    res.append(U.ok(res[0]["失于可开打集合"], "暂存档：离可开打集合"))
    res.append(U.ok(U.jobs(c) == [], "暂存档：列上已无此笔"))
    # 召回前不偷占机头。
    locks = c.get("/api/独占").json()
    res.append(U.ok(not any(l["held"] for l in locks), "暂存档：召回前不占机头"))
    # 归档落在暂存目录，不在消失目录。
    res.append(U.ok((env["park"] / f"job-{j['id']}.json").exists(), "暂存档：收口档落在 queue_erase_park"))
    res.append(U.ok(not (env["drop"] / f"job-{j['id']}.json").exists(), "暂存档：消失目录无此号"))
    # 同号召回：回可开打集合，号不变。
    r = c.post(f"/api/暂存/{j['id']}/召回")
    rec = r.json()
    res.append(U.ok(r.status_code == 200, "暂存档：可召回"))
    res.append(U.ok(rec["id"] == j["id"], "召回后号仍是原号"))
    res.append(U.ok(rec["status"] == "排队", "召回后回可开打集合"))
    res.append(U.ok([x["id"] for x in U.jobs(c)] == [j["id"]], "召回后列上有该号"))
    res.append(U.ok(U.stash(c) == [], "召回后暂存匣清空"))
    res.append(U.ok(U.seam(c)["一致"], "暂存档：合缝一致"))
    return U.finish(res)


if __name__ == "__main__":
    raise SystemExit(main())
