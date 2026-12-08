#!/usr/bin/env python3
"""peer_queue_safe：甲列另一排队稿禁被乙剔除误伤。

甲、乙两笔同列排队。剔除甲后，乙必须原样（同号、同标题、仍在列）。
再剔除乙入暂存、召回，甲的状态不受影响。且甲若被剔除，乙不被误删。
"""
import _util as U


def main() -> int:
    c, env = U.client()
    res = []
    a = U.enqueue(c, "甲稿")
    b = U.enqueue(c, "乙稿")
    res.append(U.ok([x["title"] for x in U.jobs(c)] == ["甲稿", "乙稿"], "初始：甲、乙两笔在列"))

    # 剔除甲（消失）：乙必须毫发无损。
    U.erase(c, a["id"], "消失")
    after = U.jobs(c)
    res.append(U.ok([x["id"] for x in after] == [b["id"]], "剔除甲：乙仍在列，甲消失"))
    res.append(U.ok(after[0]["title"] == "乙稿", "剔除甲：乙的标题不变（未被误伤）"))

    # 剔除乙入暂存：甲既已消失不应复活。
    U.erase(c, b["id"], "暂存")
    res.append(U.ok([x["job_id"] for x in U.stash(c)] == [b["id"]], "剔除乙入暂存：暂存匣只有乙"))
    res.append(U.ok(a["id"] not in [x["id"] for x in U.jobs(c)], "甲仍未被乙的操作误伤复活"))

    # 召回乙：只回乙一号，甲不出现。
    c.post(f"/api/暂存/{b['id']}/召回")
    res.append(U.ok([x["id"] for x in U.jobs(c)] == [b["id"]], "召回乙：只回乙，甲不复活"))
    res.append(U.ok(U.seam(c)["一致"], "合缝一致"))
    return U.finish(res)


if __name__ == "__main__":
    raise SystemExit(main())
