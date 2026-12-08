import { useState } from "react";
import { api } from "../api";

const MODES = [
  ["消失", "消失档：整行删除，开打手取不到"],
  ["暂存", "暂存档：搬进暂存匣，可召回同号"],
];

export default function ErasePanel({ jobs, onChanged }) {
  const [jobId, setJobId] = useState("");
  const [mode, setMode] = useState("消失");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const erasable = jobs.filter((j) => j.status === "排队");

  async function submit(e) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      const r = await api.erase(Number(jobId), mode);
      setMsg(
        `作业#${r.job_id} 以「${r.mode}」剔除 · 离列=${r["失于可开打集合"]} · 在暂存匣=${r["在暂存匣"]}`
      );
      setJobId("");
      await onChanged?.();
    } catch (ex) {
      setErr(ex.message);
    }
  }

  return (
    <div className="panel">
      <h3 style={{ marginTop: 0, fontFamily: "var(--display)" }}>剔除选择</h3>
      <p className="lead" style={{ marginTop: 0 }}>
        在列册旁剔除排队笔。两档只能认一个：消失档离列且暂存匣无该号；暂存档进匣、
        召回后仍是同一号。改口会两档对调，绝不同时当真。
      </p>
      <form className="row" onSubmit={submit}>
        <label>
          排队作业
          <select value={jobId} onChange={(e) => setJobId(e.target.value)} required>
            <option value="">— 选择 —</option>
            {erasable.map((j) => (
              <option key={j.id} value={j.id}>
                #{j.id} {j.title}（位次 {j.queue_pos}）
              </option>
            ))}
          </select>
        </label>
        <label>
          剔除档
          <select value={mode} onChange={(e) => setMode(e.target.value)}>
            {MODES.map(([v, label]) => (
              <option key={v} value={v}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <button type="submit" disabled={!jobId}>
          剔除
        </button>
      </form>
      {msg && <p className="okmsg">{msg}</p>}
      {err && <p className="msg">{err}</p>}
    </div>
  );
}
