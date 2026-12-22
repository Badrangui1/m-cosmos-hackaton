"use strict";
const $ = s => document.querySelector(s);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const money = n => (Number(n) || 0).toLocaleString("en-US", {maximumFractionDigits: 2}) + " ₮";
const ACT = {submit: "Илгээв", approve: "Батлав", return: "Буцаав", cancel: "Цуцлав"};
let me = null, onlyMine = true;
// Тоон талбарт зөвхөн тоо (бутархай нь цэгээр, 2 орон) бичигдэнэ; буруу тэмдэгт, буулгасан текстийг хүлээж авахгүй
document.addEventListener("input", e => {
  const el = e.target, kind = el.dataset?.num;
  if (!kind) return;
  const ok = kind === "int" ? /^\d{0,3}$/ : /^\d{0,12}(\.\d{0,2})?$/;
  if (ok.test(el.value)) el.dataset.last = el.value;
  else el.value = el.dataset.last ?? el.defaultValue;
}, true);
const UNITS = ["ш", "ком", "багц", "хайрцаг", "боодол", "хос", "м", "м²", "м³", "кг", "тн", "л", "цаг", "хоног", "сар", "жил"];
const PERIODS = ["хоног", "сар", "жил"];
const options = (list, cur) => (cur && !list.includes(cur) ? `<option value="">сонгох</option>` : "") +
  list.map(v => `<option${v === cur ? " selected" : ""}>${v}</option>`).join("");
const warrantyParts = v => /^(\d{1,3}) (хоног|сар|жил)$/.exec(v || "") || [null, "", "сар"];
const warrantyField = v => { const [, n, u] = warrantyParts(v); return `<label>Баталгаат хугацаа<span class="pair"><input id="wn" data-num="int" inputmode="numeric" value="${n}" aria-label="Баталгаат хугацааны тоо"><select id="wu" aria-label="Баталгаат хугацааны нэгж">${options(PERIODS, u)}</select></span></label>`; };
const readWarranty = () => { const n = Number(document.querySelector("#wn").value); return n ? `${n} ${document.querySelector("#wu").value}` : ""; };

async function api(path, method = "GET", body) {
  const headers = {"X-Requested-With": "shha"};
  if (body && !(body instanceof FormData)) { headers["Content-Type"] = "application/json"; body = JSON.stringify(body); }
  const res = await fetch("/api" + path, {method, headers, body});
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && path !== "/login") { me = null; loginView(); throw new Error("Нэвтэрнэ үү"); }
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Оруулсан мэдээллээ шалгана уу");
  return data;
}

function loginView() {
  $("#who").innerHTML = ""; $("#nav").innerHTML = "";
  $("#view").innerHTML = `<form class="card narrow" id="lf"><h2>Нэвтрэх</h2>
    <label>Нэвтрэх нэр<input name="username" autocomplete="username" required></label>
    <label>Нууц үг<input name="password" type="password" autocomplete="current-password" required></label>
    <div class="err" id="msg" role="alert"></div><button class="pri">Нэвтрэх</button></form>`;
  $("#lf").onsubmit = async e => {
    e.preventDefault();
    try { await api("/login", "POST", Object.fromEntries(new FormData(e.target))); await start(); }
    catch (err) { $("#msg").textContent = err.message; }
  };
}

async function start() {
  try { me = await api("/me"); } catch { return loginView(); }
  $("#who").innerHTML = `<span>${esc(me.full_name)} · <span class="mut">${esc(me.department)}</span></span><button id="out">Гарах</button>`;
  $("#out").onclick = async () => { await api("/logout", "POST"); me = null; loginView(); };
  $("#nav").innerHTML = `<button id="nl">Хүсэлтүүд</button><button id="nn">+ Шинэ хүсэлт</button>`;
  $("#nl").onclick = () => { location.hash = "list"; route(); };
  $("#nn").onclick = () => { location.hash = "new"; route(); };
  route();
}

async function route() {
  if (!me) return;
  const h = location.hash.slice(1);
  try {
    if (h === "new") formView(null);
    else if (/^r-\d+$/.test(h)) await detailView(h.slice(2));
    else await listView();
  } catch (err) { $("#view").innerHTML = `<div class="card err">${esc(err.message)}</div>`; }
}
window.addEventListener("hashchange", route);

async function listView() {
  const all = await api("/requests"), mine = all.filter(r => r.mine), rows = onlyMine ? mine : all;
  $("#view").innerHTML = `<div class="card"><div class="row sp"><h2>Хүсэлтүүд</h2><div class="row">
    <button id="fm" class="${onlyMine ? "on" : ""}">Надаас хүлээж буй (${mine.length})</button>
    <button id="fa" class="${onlyMine ? "" : "on"}">Бүгд (${all.length})</button></div></div>
    ${rows.length ? `<div class="tbl"><table><tr><th>Дугаар</th><th>Нэгж, зориулалт</th><th>Нийлүүлэгч</th><th class="n">Дүн</th><th>Төлөв</th></tr>
    ${rows.map(r => `<tr><td><a href="#r-${r.id}">${esc(r.no)}</a></td><td>${esc(r.department)}<div class="small mut">${esc(r.purpose)}</div></td>
      <td>${esc(r.supplier)}</td><td class="n">${money(r.total)}</td><td><span class="pill ${r.stage === "done" ? "green" : r.stage === "cancelled" ? "red" : ""}">${esc(me.labels[r.stage])}</span></td></tr>`).join("")}
    </table></div>` : `<p class="mut">Хүсэлт алга.</p>`}</div>`;
  $("#fm").onclick = () => { onlyMine = true; listView(); };
  $("#fa").onclick = () => { onlyMine = false; listView(); };
}

function formView(old) {
  const r = old || {items: [{}]};
  const f = (k, label, type = "text", extra = "") => `<label>${label}<input name="${k}" type="${type}" ${extra} value="${esc(r[k] ?? "")}"></label>`;
  const date = (k, label, extra = "") => f(k, label, "date", `max="2099-12-31" ${extra}`);
  const today = new Date().toLocaleDateString("sv-SE");
  const has = k => (r.files || []).find(x => x.kind === k)?.filename || "";
  let savedId = old ? old.id : null;
  $("#view").innerHTML = `<form id="f" novalidate>
  <div class="card"><h2>${old ? esc(old.no) + " засварлах" : "Шинэ хүсэлт"}</h2><div class="grid">
    ${f("purpose", "Захиалгын зориулалт *")}${f("supplier", "Нийлүүлэгч *")}${f("supplier_reg", "Нийлүүлэгчийн регистр")}
    ${f("quote_no", "Үнийн саналын дугаар")}${date("valid_until", "Санал хүчинтэй хугацаа")}${f("quote_total", "Саналын нийт дүн (₮, НӨАТ-тэй)", "text", 'data-num="dec" inputmode="decimal"')}</div></div>
  <div class="card"><h2>Бараа, үйлчилгээ (үнэ НӨАТ-тэй)</h2><div class="tbl"><table id="items"><thead><tr><th>Нэр *</th><th>Техникийн тодорхойлолт</th><th>Нэгж</th><th>Тоо *</th><th>Нэгж үнэ *</th><th></th></tr></thead><tbody></tbody></table></div>
    <div class="row sp"><button type="button" id="add">+ Мөр нэмэх</button><div>Нийт: <b id="sum"></b></div></div></div>
  <div class="card"><h2>Бусад нөхцөл ба хавсралт</h2><div class="grid">
    ${f("pay_terms", "Төлбөрийн нөхцөл *")}${date("delivery", "Нийлүүлэх огноо", `min="${today}"`)}${warrantyField(r.warranty)}
    <label>Үнийн санал (PDF, зураг)<input type="file" id="quote" accept=".pdf,.png,.jpg,.jpeg">${esc(has("quote"))}</label>
    <label>Нэхэмжлэх (PDF, зураг)<input type="file" id="invoice" accept=".pdf,.png,.jpg,.jpeg">${esc(has("invoice"))}</label></div>
    <div class="err" id="msg" role="alert"></div><button class="pri" id="send">Шууд удирдлагад илгээх</button></div></form>`;
  const read = () => [...document.querySelectorAll("#items tbody tr")].map(tr =>
    Object.fromEntries([...tr.querySelectorAll("[data-k]")].map(i => [i.dataset.k, i.value.trim()]))).filter(i => i.name || i.qty || i.price);
  const sum = () => $("#sum").textContent = money(read().reduce((s, i) => s + (+i.qty || 0) * (+i.price || 0), 0));
  const addRow = (i = {}) => {
    const tr = document.createElement("tr");
    const cell = k => k === "unit" ? `<select data-k="unit" aria-label="Нэгж">${options(UNITS, i.unit || "ш")}</select>`
      : `<input data-k="${k}" aria-label="${k}" ${k === "qty" || k === "price" ? 'data-num="dec" inputmode="decimal"' : ""} value="${esc(i[k] ?? "")}">`;
    tr.innerHTML = ["name", "spec", "unit", "qty", "price"].map(k => `<td>${cell(k)}</td>`).join("") + `<td><button type="button" aria-label="Мөр устгах">×</button></td>`;
    tr.querySelector("button").onclick = () => { tr.remove(); sum(); };
    $("#items tbody").appendChild(tr);
  };
  r.items.forEach(addRow); sum();
  $("#items").oninput = sum; $("#add").onclick = () => addRow();
  $("#f").onsubmit = async e => {
    e.preventDefault();
    const body = Object.fromEntries([...new FormData(e.target)]);
    body.valid_until ||= null; body.delivery ||= null; body.quote_total ||= null; body.warranty = readWarranty(); body.items = read();
    if ([...e.target.querySelectorAll('input[type="date"]')].some(i => !i.validity.valid))
      return $("#msg").textContent = "Огноогоо бүтэн, зөв сонгоно уу. Нийлүүлэх огноо өнөөдрөөс өмнө байж болохгүй.";
    if (body.items.some(i => !i.unit)) return $("#msg").textContent = "Хэмжих нэгжээ жагсаалтаас сонгоно уу.";
    if (!body.purpose || !body.supplier || !body.pay_terms || !body.items.length || body.items.some(i => !i.name || !(i.qty > 0) || !(i.price > 0)))
      return $("#msg").textContent = "Од (*) тэмдэгтэй талбаруудыг бүрэн бөглөнө үү.";
    $("#send").disabled = true; $("#msg").textContent = "";
    try {
      if (savedId) await api("/requests/" + savedId, "PUT", body);
      else savedId = (await api("/requests", "POST", body)).id;       // алдаа гарвал дахин үүсгэхгүй
      for (const kind of ["quote", "invoice"]) {
        const file = $("#" + kind).files[0];
        if (file) { const fd = new FormData(); fd.append("file", file); await api(`/requests/${savedId}/files/${kind}`, "POST", fd); }
      }
      await api(`/requests/${savedId}/submit`, "POST");
      location.hash = "r-" + savedId;
    } catch (err) { $("#msg").textContent = err.message; $("#send").disabled = false; }
  };
}

async function detailView(id) {
  const r = await api("/requests/" + id);
  const red = r.alerts?.some(a => a.level === "red"), editable = ["draft", "returned"].includes(r.stage);
  const info = [["Захиалагч нэгж", r.department], ["Хүсэлт үүсгэгч", r.requester], ["Зориулалт", r.purpose],
    ["Нийлүүлэгч", r.supplier + (r.supplier_reg ? ` (${r.supplier_reg})` : "")], ["Үнийн санал", (r.quote_no || "—") + (r.valid_until ? ` · ${r.valid_until} хүртэл` : "")],
    ["Төлбөрийн нөхцөл", r.pay_terms], ["Нийлүүлэх огноо", r.delivery || "—"], ["Баталгаат хугацаа", r.warranty || "—"],
    ["Төсөв", r.budget_amount ? `${r.budget_line} · ${money(r.budget_amount)}` : "—"]];
  let act = "";
  if (r.can_act && editable) act = `<label>Цуцлах шалтгаан<textarea id="note" rows="2"></textarea></label><div class="err" id="msg"></div>
    <div class="row"><button class="pri" id="edit">Засаад илгээх</button><button class="dan" data-a="cancel">Цуцлах</button></div>`;
  else if (r.can_act) act = `${r.stage === "finance" ? `<div class="grid"><label>Төсвийн зүйл<input id="bl"></label><label>Боломжит төсөв (₮)<input id="ba" data-num="dec" inputmode="decimal"></label></div>` : ""}
    <label>Тайлбар<textarea id="note" rows="2"></textarea></label>
    ${red && r.stage !== "manager" ? `<p class="err small">Улаан анхааруулгатай тул батлах боломжгүй.</p>` : ""}<div class="err" id="msg" role="alert"></div>
    <div class="row"><button class="pri" data-a="approve" ${red && r.stage !== "manager" ? "disabled" : ""}>Батлах</button>
    <button data-a="return">Засварлуулахаар буцаах</button><button class="dan" data-a="cancel">Цуцлах</button></div>`;
  $("#view").innerHTML = `<div class="card"><div class="row sp"><h2>${esc(r.no)}</h2><div class="row"><a class="btn" href="/api/requests/${r.id}/sheet.xlsx">Excel татах</a>
    <span class="pill">${esc(me.labels[r.stage])}</span></div></div>
    <div class="grid">${info.map(([k, v]) => `<div><div class="small mut">${k}</div>${esc(v)}</div>`).join("")}</div>
    <div class="tbl"><table><tr><th>Бараа</th><th>Тодорхойлолт</th><th class="n">Тоо</th><th class="n">Нэгж үнэ</th><th class="n">Нийт</th></tr>
    ${r.items.map(i => `<tr><td>${esc(i.name)}</td><td>${esc(i.spec)}</td><td class="n">${Number(i.qty)} ${esc(i.unit)}</td><td class="n">${money(i.price)}</td><td class="n">${money(i.qty * i.price)}</td></tr>`).join("")}
    <tr><th colspan="4">Худалдан авалтын дүн</th><td class="n"><b>${money(r.total)}</b></td></tr></table></div>
    <p class="small">${r.files.map(f => `<a href="/api/files/${f.id}">${f.kind === "quote" ? "Үнийн санал" : "Нэхэмжлэх"}: ${esc(f.filename)}</a>`).join("<br>") || "Хавсралтгүй"}</p></div>
    ${r.alerts ? `<div class="card"><h2>Журмын шалгалт</h2>${r.alerts.map(a => `<div class="al ${a.level}"><b>${esc(a.title)}</b>${esc(a.hint)}</div>`).join("") || `<div class="al green">Асуудал илрээгүй.</div>`}</div>` : ""}
    ${act ? `<div class="card"><h2>Шийдвэр</h2>${act}</div>` : ""}
    <div class="card"><h2>Баталгаажуулалтын түүх</h2><div class="tbl"><table><tr><th>Огноо</th><th>Шат</th><th>Хэн</th><th>Үйлдэл</th><th>Тайлбар</th></tr>
    ${r.history.map(h => `<tr><td>${esc(new Date(h.at).toLocaleString("sv-SE").slice(0, 16))}</td><td>${esc(me.labels[h.stage])}</td><td>${esc(h.who)}</td><td>${ACT[h.action]}</td><td>${esc(h.note)}</td></tr>`).join("")}
    </table></div></div>`;
  if ($("#edit")) $("#edit").onclick = () => formView(r);
  document.querySelectorAll("[data-a]").forEach(b => b.onclick = async () => {
    b.disabled = true;
    try {
      await api(`/requests/${r.id}/decision`, "POST", {action: b.dataset.a, version: r.version, note: $("#note").value,
        budget_line: $("#bl")?.value || "", budget_amount: $("#ba")?.value || null});
      await detailView(r.id);
    } catch (err) { $("#msg").textContent = err.message; b.disabled = false; }
  });
}
start();
