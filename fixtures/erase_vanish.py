#!/usr/bin/env python3
"""erase_vanish：消失档。

消失档只能认：作业**离列**，且**暂存匣无该号**。开打手取不到，暂存过滤为空。
"""
import _util as U


def main() -> int:
    c, env = U.client()
    j = U.enqueue(c, "甲日报")
    res = [U.erase(c, j["id"], "消失")]
    res.append(U.ok(res[0]["失于可开打集合"], "消失档：离可开打集合"))
    res.append(U.ok(not res[0]["在暂存匣"], "消失档：暂存匣无该号"))
    res.append(U.ok(U.jobs(c) == [], "消失档：列上已无此笔"))
    res.append(U.ok(U.stash(c) == [], "消失档：暂存过滤为空"))
    # 开打手取不到：单笔开打必须 400。
    r = c.post(f"/api/作业/{j['id']}/开打")
    res.append(U.ok(r.status_code == 400, "消失档：开打手取不到该号"))
    # 取下一笔也取不到（列已空）。
    r = c.post("/api/开打手/下一笔", json={})
    res.append(U.ok(r.status_code == 400, "消失档：取下一笔无笔可取"))
    # 归档落在消失档目录。
    res.append(U.ok((env["drop"] / f"job-{j['id']}.json").exists(), "消失档：收口档落在 queue_erase_drop"))
    res.append(U.ok(not (env["park"] / f"job-{j['id']}.json").exists(), "消失档：暂存目录无此号"))
    res.append(U.ok(U.seam(c)["一致"], "消失档：合缝一致"))
    return U.finish(res)


if __name__ == "__main__":
    raise SystemExit(main())
