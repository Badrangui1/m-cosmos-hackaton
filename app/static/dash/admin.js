"use strict";
/* Харьцуулалт (админ): Харьцуулалтын шинжилгээ + гурван модулийн тойм + хэрэглэгчийн эрх */
const REQ = {fully_met: "Бүрэн хангасан", partially_met: "Хэсэгчлэн", not_met: "Хангаагүй"};
const STAGE = {draft: "Ноорог", manager: "Шууд удирдлага", proc1: "ХА хянах", finance: "Санхүү", proc2: "ХА дахин хянах",
  approver: "Удирдлагын батлалт", done: "Батлагдсан", returned: "Засварт буцсан", cancelled: "Цуцлагдсан"};
const SC = {approved: "Батлагдсан", returned: "Буцаасан", switched: "Өөр арга руу", blocked: "Хаалттай"};
const ROLES = ["admin", "proc", "fin", "approver"];

(async () => {
  let me, d;
  try { me = await frame("admin"); d = await api("/api/dash/admin"); } catch (e) { return fail(e); }
  const app = $("#app"); app.innerHTML = "";
  const t = d.tender;

  // 1. Харьцуулалтын шинжилгээ
  app.append(section(1, "AI шинжилгээ"));
  const keyAlert = document.createElement("div"); keyAlert.className = "alert"; keyAlert.id = "keyalert";
  keyAlert.innerHTML = `Claude API түлхүүр тохируулаагүй тул харьцуулалтын AI шинжилгээ ажиллахгүй, COSMOS-ийн AI шалгалтыг алгасна. <a href="#settings">Тохиргоо →</a>`;
  keyAlert.hidden = d.claude.configured;
  app.append(keyAlert);
  const top = document.createElement("div"); top.className = "row sp";
  top.innerHTML = `<p class="note">Нийлүүлэгч бүрийн ZIP баримтыг харьцуулалтын шаардлагатай Claude-оор тулгаж, шаардлага тус бүрийн жингээр оноо гаргана.</p>
    <a class="btn" href="/tender/">+ Шинэ шинжилгээ</a>`;
  app.append(top);
  app.append(kpis([
    {label: "Шинжилгээ", value: num(t.kpi.analyses), cls: "hot"},
    {label: "Үнэлсэн нийлүүлэгч", value: num(t.kpi.suppliers)},
    {label: "Дундаж оноо", value: t.kpi.avg_score ?? "—", note: "100-аас"},
    {label: "Чухал асуудал", value: num(t.kpi.critical), cls: t.kpi.critical ? "warn" : ""},
    {label: "Амжилтгүй шинжилгээ", value: num(t.kpi.errors), cls: t.kpi.errors ? "bad" : "", note: "API алдаа, түлхүүр"},
  ]));
  let g = grid(app, "two");
  if (t.latest) {
    const rows = t.latest.companies.map(c => ({label: c.name, value: c.score, cls: c.error ? "red" : c.score >= 70 ? "" : c.score >= 50 ? "amb" : "red"}));
    const c = put(g, "Сүүлийн шинжилгээ: нийлүүлэгчийн оноо", `${(t.latest.created_at || "").replace("T", " ")} · жигнэсэн нийт оноо`, hbars(rows, v => v + " оноо"));
    const best = t.latest.companies.filter(x => !x.error).sort((a, b) => b.score - a.score)[0];
    if (best) {
      const p = document.createElement("p"); p.className = "note";
      p.innerHTML = `<b>${esc(best.name)}</b>: ${esc(best.summary)}${best.issues.length ? `<br>Анхаарах: ${best.issues.map(esc).join("; ")}` : ""}`;
      c.querySelector(".body").append(p);
    }
  } else {
    put(g, "Сүүлийн шинжилгээ", "", Object.assign(document.createElement("p"), {className: "empty", textContent: "Одоогоор хадгалсан шинжилгээ алга. «Шинэ шинжилгээ» дарж эхлүүлнэ."}));
  }
  put(g, "Шаардлагын биелэлт", "Бүх шинжилгээний шаардлага бүрийн үнэлгээ",
    donut(Object.entries(t.req_status).map(([k, v], i) => ({label: REQ[k], value: v, k: [0, 1, 3][i]})), undefined, "шаардлага"));
  put(g, "Онооны тархалт", "Нийлүүлэгчийн нийт оноо",
    columns(["0–49", "50–69", "70–84", "85–100"].map((x, i) => ({x, value: t.score_bins[i]}))));
  put(g, "Нийлүүлэгчийн жагсаалт", "Шалгарсан тоо, дундаж оноогоор",
    table(t.board, [{h: "Нийлүүлэгч", f: r => esc(r.name)}, {h: "Үнэлсэн", n: 1, f: r => r.evaluated},
      {h: "Дундаж", n: 1, f: r => r.avg}, {h: "Шалгарсан", n: 1, f: r => r.wins ? `<span class="pill green">${r.wins}</span>` : "0"}], "Нийлүүлэгч алга"));
  put(app, "Шинжилгээний түүх", "Дууссан шинжилгээ бүрийн шалгарсан нийлүүлэгч, Excel тайлан",
    table(t.jobs, [
      {h: "Огноо", f: r => nw((r.created_at || "").replace("T", " ").slice(0, 16))},
      {h: "Шаардлага", f: r => `<span class="small">${esc(r.requirements)}</span>`},
      {h: "Тоо", n: 1, f: r => r.companies},
      {h: "Шалгарсан", f: r => r.winner ? `${esc(r.winner)} <span class="mut">(${r.winner_score})</span>` : "—"},
      {h: "Үнэ", n: 1, f: r => r.winner_price ? money(r.winner_price) : "—"},
      {h: "Төсөв", n: 1, f: r => r.budget ? money(r.budget) : "—"},
      {h: "Эхлүүлсэн", f: r => esc(r.created_by || "")},
      {h: "", f: r => r.status === "done" ? `<a href="/api/tender/export/${esc(r.id)}">Excel ↓</a>` : esc(r.status)},
    ], "Шинжилгээ алга"), "wide");

  // 2. Платформын тойм
  app.append(section(2, "Платформын тойм"));
  g = grid(app);
  const dr = Object.entries(d.direct).map(([k, v]) => ({label: STAGE[k] || k, value: v.count, cls: k === "done" ? "" : k === "returned" || k === "cancelled" ? "red" : "blue"}));
  const dAmt = Object.entries(d.direct).filter(([k]) => k !== "cancelled").reduce((s, [, v]) => s + v.amount, 0);
  put(g, "Худалдан авалтын хүсэлтүүд", `Нийт ${mln(dAmt)} ₮ (цуцалснаас бусад)`, [hbars(dr), Object.assign(document.createElement("p"), {className: "note", innerHTML: `<a href="/dash/direct.html">Дэлгэрэнгүй →</a>`})]);
  if (d.sc._error) put(g, "Тусгай нөхцөл", "", Object.assign(document.createElement("p"), {className: "empty", textContent: d.sc._error}));
  else put(g, "Тусгай нөхцөл (COSMOS)", "Шийдвэрийн сангийн хэргүүд",
    [donut(Object.keys(SC).map((k, i) => ({label: SC[k], value: d.sc[k] || 0, k: [0, 1, 2, 3][i]})), undefined, "хэрэг"),
     Object.assign(document.createElement("p"), {className: "note", innerHTML: `<a href="/dash/sc.html">Дэлгэрэнгүй →</a>`})]);
  put(g, "Эрхийн хуваарилалт", "Идэвхтэй хэрэглэгч, эрх тус бүрээр",
    hbars(ROLES.map(r => ({label: d.role_labels[r], value: d.role_counts[r] || 0, cls: r === "admin" ? "vio" : ""}))));

  // 3. Хэрэглэгч ба эрх
  app.append(section(3, "Хэрэглэгч ба эрх"));
  const users = put(app, "Хэрэглэгчид", "Эрхийг шууд өөрчилнө; өөрчлөлт бүр role_audit-д бичигдэнэ. Захиалагч, шууд удирдлага нь нэгж, manager_id-аас автоматаар тодорхойлогдоно.",
    table(d.users, [
      {h: "Нэр", f: u => `${esc(u.full_name)}<div class="small mut">${esc(u.username)}${u.is_active ? "" : " · идэвхгүй"}</div>`},
      {h: "Нэгж", f: u => esc(u.department || "—") + (u.manager ? `<div class="small mut">удирдлага: ${esc(u.manager)}</div>` : "")},
      {h: "Нөхцөлөөс", f: u => [u.department ? "Захиалагч" : "", u.is_manager ? "Шууд удирдлага" : ""].filter(Boolean).map(x => `<span class="chip">${x}</span>`).join(" ")},
      {h: "Эрх", f: u => `<div class="rolebox" data-uid="${u.id}">${ROLES.map(r => `<label class="${u.roles.includes(r) ? "on" : ""}"><input type="checkbox" value="${r}"${u.roles.includes(r) ? " checked" : ""}${u.id === me.id && r === "admin" ? " disabled" : ""}>${esc(d.role_labels[r])}</label>`).join("")}</div>`},
    ]), "wide");
  const msg = document.createElement("div"); msg.className = "note"; msg.setAttribute("role", "status"); users.querySelector(".body").append(msg);
  users.addEventListener("change", async e => {
    const box = e.target.closest(".rolebox"); if (!box) return;
    const picked = [...box.querySelectorAll("input:checked")].map(i => i.value);
    try {
      await api(`/api/admin/users/${box.dataset.uid}/roles`, "PUT", {roles: picked});
      box.querySelectorAll("label").forEach(l => l.classList.toggle("on", l.querySelector("input").checked));
      msg.textContent = "Хадгаллаа.";
    } catch (err) { e.target.checked = !e.target.checked; msg.textContent = err.message; }
  });
  g = grid(app);
  const head = ["Үйлдэл", "Захиалагч", "Шууд удирдлага", "ХА", "Санхүү", "Батлагч", "Админ"];
  const mx = document.createElement("div"); mx.className = "tbl";
  mx.innerHTML = `<table class="mx"><thead><tr>${head.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${d.matrix.map(row =>
    `<tr>${row.map((c, i) => i === 0 ? `<td>${esc(c)}</td>` : `<td class="${c === "✓" ? "y" : c ? "p" : ""}">${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
  put(g, "Эрхийн матриц", "Нэгдсэн платформд хэн юу хийж болох вэ. Эрхүүд нэмэгдэнэ: нэгжтэй хүн бүр захиалагч, админ ч өөрийн хүсэлтийг гаргаж болно. Админ батлалтын урсгалд оролцохгүй (үүргийн хуваарилалт).", mx, "wide");
  put(g, "Эрхийн өөрчлөлтийн түүх", "Сүүлийн 20", table(d.audit, [
    {h: "Огноо", f: a => esc(String(a.at).slice(0, 16).replace("T", " "))},
    {h: "Хэрэглэгч", f: a => esc(a.target)}, {h: "Эрх", f: a => esc(d.role_labels[a.role] || a.role)},
    {h: "", f: a => a.granted ? `<span class="pill green">олгосон</span>` : `<span class="pill red">хассан</span>`},
    {h: "Хэн", f: a => esc(a.by)}], "Өөрчлөлт алга"), "wide");

  // 4. Тохиргоо: Claude API-ийн ганц түлхүүр
  app.append(section(4, "Тохиргоо"));
  keyCard(app, d.claude);
})();

const when = v => String(v || "").slice(0, 16).replace("T", " ");

function keyCard(parent, first) {
  const card = put(parent, "Claude API түлхүүр", "Харьцуулалтын AI шинжилгээ болон Тусгай нөхцөлийн (COSMOS) AI шалгалт энэ ганц түлхүүрийг ашиглана. Түлхүүр доорх нэг файлд хадгалагдана: энд оруулах, файлыг шууд засах хоёр адилхан. Түлхүүрийг бүтнээр нь энд хэн ч харахгүй.", [], "wide");
  card.id = "settings";
  const body = card.querySelector(".body");
  body.innerHTML = `<div class="row keystate"></div>
    <p class="small mut keyfile"></p>
    <p class="small mut keymodels"></p>
    <form class="keyform" autocomplete="off">
      <label class="k">Түлхүүр<input type="password" name="api_key" autocomplete="new-password" spellcheck="false"></label>
      <label class="ws">Workspace ID <span class="mut">(байгууллагын түвшний түлхүүрт л)</span><input name="workspace_id" placeholder="wrkspc_…" autocomplete="off" spellcheck="false"></label>
      <button class="pri" type="submit">Хадгалах</button>
      <button type="button" data-a="verify">Холболт шалгах</button>
      <button type="button" class="dan" data-a="clear">Устгах</button>
    </form>
    <div class="keymsg" role="status" aria-live="polite"></div>
    <p class="note">Түлхүүрийг Claude Console → API keys хэсгээс үүсгэнэ (хувийн эсвэл service account-ийн Developer API түлхүүр). Дуудлагын төлбөр тухайн Console байгууллагад бичигдэнэ. Файлыг засварласны дараа сервер дахин асаах шаардлагагүй. Түлхүүрийг чат, имэйлд бүү хуулаарай.</p>
    <div class="keyhist"></div>`;
  const form = body.querySelector("form"), msg = body.querySelector(".keymsg");
  const say = (text, cls = "") => { msg.innerHTML = text ? `<div class="alert ${cls}">${text}</div>` : ""; };

  const render = s => {
    body.querySelector(".keystate").innerHTML = (s.configured
      ? `<span class="pill green">Тохируулсан</span> <code>${esc(s.hint)}</code>${s.workspace_id ? ` <code>${esc(s.workspace_id)}</code>` : ""} <span class="small mut">файл засагдсан: ${esc(when(s.updated_at))}</span>`
      : `<span class="pill red">Тохируулаагүй</span> <span class="small mut">Харьцуулалтын AI шинжилгээ ажиллахгүй, COSMOS-ийн AI шалгалтыг алгасна.</span>`)
      + (s.problem ? ` <span class="pill red">${esc(s.problem)}</span>` : "");
    body.querySelector(".keyfile").innerHTML = `Файл: <code>${esc(s.file)}</code>`;
    body.querySelector(".keymodels").innerHTML = "Ашиглах загвар: " + s.models.map(m => `${esc(m.use)} <code>${esc(m.model)}</code>`).join(" · ");
    form.elements.api_key.placeholder = s.configured ? "Хоосон бол одоогийн түлхүүр хэвээр" : "sk-ant-…";
    form.elements.workspace_id.value = s.workspace_id || "";
    form.querySelector("[data-a=verify]").disabled = form.querySelector("[data-a=clear]").disabled = !s.configured;
    const hist = body.querySelector(".keyhist"); hist.innerHTML = "";
    if (s.history.length) hist.append(table(s.history, [
      {h: "Огноо", f: a => nw(when(a.at))},
      {h: "", f: a => a.action === "set" ? `<span class="pill green">хадгалсан</span>` : `<span class="pill red">устгасан</span>`},
      {h: "Түлхүүр", f: a => `<code>${esc(a.hint)}</code>`},
      {h: "Хэн", f: a => esc(a.by)}]));
    const alert = document.getElementById("keyalert"); if (alert) alert.hidden = s.configured;
  };

  const verify = async () => {
    say("Anthropic API-д холбогдож шалгаж байна…");
    try {
      const r = await api("/api/admin/claude/verify", "POST");
      say(esc(r.detail) + r.models.map(m => `<br>${m.ok ? "✓" : "✗"} ${esc(m.use)}: <code>${esc(m.model)}</code>${m.ok ? "" : " (" + esc(m.detail) + ")"}`).join(""), r.ok ? "ok" : "red");
    } catch (err) { say(esc(err.message), "red"); }
  };

  form.addEventListener("submit", async e => {
    e.preventDefault();
    const input = form.elements.api_key;
    say("Хадгалж байна…");
    try {
      render(await api("/api/admin/claude", "PUT", {api_key: input.value.trim(), workspace_id: form.elements.workspace_id.value.trim()}));
      input.value = "";
      await verify();
    } catch (err) { say(esc(err.message), "red"); }
  });
  form.querySelector("[data-a=verify]").addEventListener("click", verify);
  form.querySelector("[data-a=clear]").addEventListener("click", async () => {
    if (!confirm("Claude API түлхүүрийг устгах уу? Харьцуулалтын AI шинжилгээ зогсож, COSMOS-ийн AI шалгалтыг алгасна.")) return;
    try { render(await api("/api/admin/claude", "DELETE")); say("Түлхүүрийг устгалаа."); }
    catch (err) { say(esc(err.message), "red"); }
  });
  render(first);
  if (location.hash === "#settings") card.scrollIntoView();
}
