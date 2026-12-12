"""内置网页 UI（单文件，无外部依赖）。

以字符串常量形式打包，因此 PyInstaller 单文件模式下无需额外数据文件。
页面只做四件事：看统计、建任务、推进状态、加成员，全部通过已有的 REST API 完成。
"""

from __future__ import annotations

__all__ = ["INDEX_HTML"]

INDEX_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>TaskFlow · 本地任务管理</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--line:#e3e6ea;--text:#1f2328;--muted:#6b7280;--accent:#2563eb}
*{box-sizing:border-box}
body{margin:0;font:14px/1.6 "Segoe UI","Microsoft YaHei",system-ui,sans-serif;background:var(--bg);color:var(--text)}
header{background:var(--card);border-bottom:1px solid var(--line);padding:14px 24px;display:flex;align-items:center;gap:24px;flex-wrap:wrap}
h1{font-size:18px;margin:0}
.stats{display:flex;gap:18px;color:var(--muted);font-size:13px}
.stats b{color:var(--text);font-size:16px;margin-left:4px}
main{max-width:1080px;margin:24px auto;padding:0 24px}
form{display:flex;gap:8px;flex-wrap:wrap;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px;margin-bottom:16px}
input,select,button{font:inherit;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:#fff;color:inherit}
input#title{flex:1 1 240px}
button{background:var(--accent);color:#fff;border-color:transparent;cursor:pointer}
button.ghost{background:#fff;color:var(--accent);padding:4px 10px;font-size:12px}
button:disabled{opacity:.5;cursor:not-allowed}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}
th,td{padding:10px 12px;text-align:left;border-bottom:1px solid var(--line);font-size:13px}
th{background:#fafbfc;color:var(--muted);font-weight:600}
tr:last-child td{border-bottom:none}
.tag{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;background:#eef2ff;color:#3730a3}
.tag.urgent{background:#fee2e2;color:#991b1b}.tag.high{background:#ffedd5;color:#9a3412}.tag.low{background:#f1f5f9;color:#475569}
.err{color:#dc2626;margin:0 0 12px;min-height:20px}
.muted{color:var(--muted)}
</style>
</head>
<body>
<header>
  <h1>TaskFlow</h1>
  <div class="stats" id="stats"></div>
  <div style="margin-left:auto;display:flex;gap:8px">
    <input id="userName" placeholder="姓名" size="6" />
    <input id="userEmail" placeholder="邮箱" size="16" />
    <button class="ghost" id="addUser">添加成员</button>
  </div>
</header>
<main>
  <form id="create">
    <input id="title" placeholder="任务标题，例如：修复登录接口 500 错误" required />
    <select id="priority">
      <option value="normal">normal</option>
      <option value="high">high</option>
      <option value="urgent">urgent</option>
      <option value="low">low</option>
    </select>
    <select id="assignee"><option value="">未指派</option></select>
    <input id="due" placeholder="截止：+3d 或 2026-01-31" size="18" />
    <button type="submit">添加任务</button>
  </form>
  <p class="err" id="err"></p>
  <table>
    <thead><tr><th>任务</th><th>状态</th><th>优先级</th><th>指派人</th><th>截止</th><th>操作</th></tr></thead>
    <tbody id="rows"></tbody>
  </table>
</main>
<script>
const NEXT = {
  backlog: ["todo", "cancelled"],
  todo: ["in_progress", "cancelled"],
  in_progress: ["review", "cancelled"],
  review: ["done", "cancelled"],
  done: [],
  cancelled: []
};
const LABEL = { backlog: "需求池", todo: "待开始", in_progress: "进行中", review: "待验收", done: "已完成", cancelled: "已取消" };
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
};

let users = [];

async function api(path, options) {
  const res = await fetch(path, options);
  const data = res.status === 204 ? null : await res.json();
  if (!res.ok) throw new Error((data && data.error && data.error.message) || ("HTTP " + res.status));
  return data;
}

function flash(msg) { document.getElementById("err").textContent = msg || ""; }
function jsonBody(payload) {
  return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) };
}

async function loadUsers() {
  const data = await api("/api/users");
  users = data.items || [];
  const select = document.getElementById("assignee");
  select.length = 1;
  users.forEach(u => {
    const opt = el("option", null, u.name + " <" + u.email + ">");
    opt.value = u.id;
    select.appendChild(opt);
  });
}

function fmtTime(iso) {
  if (!iso) return "-";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  const p = n => String(n).padStart(2, "0");
  return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) + " " + p(d.getHours()) + ":" + p(d.getMinutes());
}

async function refresh() {
  const [tasks, stats] = await Promise.all([api("/api/tasks?limit=200"), api("/api/stats/overview")]);
  const box = document.getElementById("stats");
  box.textContent = "";
  const s = stats.data;
  [["总计", s.total], ["未完成", s.open], ["逾期", s.overdue], ["完成率", Math.round(s.completion_rate * 100) + "%"]].forEach(pair => {
    const span = el("span", null, pair[0]);
    span.appendChild(el("b", null, String(pair[1])));
    box.appendChild(span);
  });

  const rows = document.getElementById("rows");
  rows.textContent = "";
  (tasks.items || []).forEach(task => {
    const tr = el("tr");
    tr.appendChild(el("td", null, task.title));
    tr.appendChild(el("td", null, LABEL[task.status] || task.status));
    const p = el("td");
    p.appendChild(el("span", "tag " + task.priority, task.priority));
    tr.appendChild(p);
    const owner = users.find(u => u.id === task.assignee_id);
    tr.appendChild(el("td", null, owner ? owner.name : "-"));
    tr.appendChild(el("td", "muted", fmtTime(task.due_at)));
    const op = el("td");
    (NEXT[task.status] || []).forEach(next => {
      const btn = el("button", "ghost", LABEL[next]);
      btn.onclick = async () => {
        try {
          await api("/api/tasks/" + task.id + "/status", jsonBody({ status: next }));
          await refresh();
        } catch (e) { flash(e.message); }
      };
      op.appendChild(btn);
    });
    tr.appendChild(op);
    rows.appendChild(tr);
  });
}

document.getElementById("create").onsubmit = async ev => {
  ev.preventDefault();
  flash("");
  const payload = {
    title: document.getElementById("title").value.trim(),
    priority: document.getElementById("priority").value
  };
  const due = document.getElementById("due").value.trim();
  if (due) payload.due_at = due;
  const assignee = document.getElementById("assignee").value;
  if (assignee) payload.assignee_id = assignee;
  try {
    await api("/api/tasks", jsonBody(payload));
    document.getElementById("title").value = "";
    document.getElementById("due").value = "";
    await refresh();
  } catch (e) { flash(e.message); }
};

document.getElementById("addUser").onclick = async () => {
  const name = document.getElementById("userName").value.trim();
  const email = document.getElementById("userEmail").value.trim();
  if (!name || !email) { flash("姓名和邮箱都要填"); return; }
  try {
    await api("/api/users", jsonBody({ name: name, email: email }));
    document.getElementById("userName").value = "";
    document.getElementById("userEmail").value = "";
    await loadUsers();
  } catch (e) { flash(e.message); }
};

(async () => {
  try { await loadUsers(); await refresh(); }
  catch (e) { flash(e.message); }
})();
</script>
</body>
</html>
"""
