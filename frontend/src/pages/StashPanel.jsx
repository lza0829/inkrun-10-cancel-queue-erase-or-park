import { useState } from "react";
import { api } from "../api";

export default function StashPanel({ stash, onChanged }) {
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function recall(id) {
    setErr("");
    setMsg("");
    try {
      const r = await api.recall(id);
      setMsg(`作业#${r.id} 已召回，回排队 · 位次 ${r.queue_pos}`);
      await onChanged?.();
    } catch (ex) {
      setErr(ex.message);
    }
  }

  return (
    <div className="panel">
      <h3 style={{ marginTop: 0, fontFamily: "var(--display)" }}>
        暂存匣 · {stash.length} 号
      </h3>
      <p className="lead" style={{ marginTop: 0 }}>
        暂存档落在这里。召回前不占机头；召回后同号回可开打集合。
      </p>
      <table>
        <thead>
          <tr>
            <th>编号</th>
            <th>标题</th>
            <th>机头</th>
            <th>原页</th>
            <th>原位次</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {stash.map((s) => (
            <tr key={s.job_id}>
              <td>{s.job_id}</td>
              <td>{s.title}</td>
              <td>{s.head_id}</td>
              <td>{s.pages}</td>
              <td>{s.erased_pos}</td>
              <td>
                <button type="button" onClick={() => recall(s.job_id)}>
                  召回
                </button>
              </td>
            </tr>
          ))}
          {!stash.length && (
            <tr>
              <td colSpan={6}>暂存匣为空</td>
            </tr>
          )}
        </tbody>
      </table>
      {msg && <p className="okmsg">{msg}</p>}
      {err && <p className="msg">{err}</p>}
    </div>
  );
}
