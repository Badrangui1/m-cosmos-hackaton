"use strict";
/* Нэгдсэн платформын самбаруудын нийтлэг функц. CSP хатуу тул inline код, style attribute ашиглахгүй:
   өргөн, өнгийг el.style.* болон class-аар тавина. */
const $ = s => document.querySelector(s);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const num = n => (Number(n) || 0).toLocaleString("en-US", {maximumFractionDigits: 0});
const money = n => num(n) + " ₮";
const mln = n => { const v = Number(n) || 0; return v >= 1e9 ? (v / 1e9).toFixed(2) + " тэрбум" : v >= 1e6 ? (v / 1e6).toFixed(1) + " сая" : num(v); };
const pct = n => n == null ? "—" : n + "%";
const nw = v => `<span class="nw">${esc(v)}</span>`;   // огноо, дугаар тасрахгүй

async function api(path, method = "GET", body) {
  const headers = {"X-Requested-With": "shha"};
  if (body !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(body); }
  const res = await fetch(path, {method, headers, body});
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) { location.href = "/"; throw new Error("Нэвтэрнэ үү"); }
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Алдаа ${res.status}`);
  return data;
}

const TAB = {sc: "special", tender: "comparison", admin: "comparison"};      // дэд хуудас аль үндсэн цэсэд харьяалагдах
/* Толгой хэсэг: хэрэглэгч, эрх, зөвхөн эрхтэй самбаруудын таб */
async function frame(active, known) {
  active = TAB[active] || active;
  const me = known || await api("/api/portal/me?v=4");
  const roleChips = [...me.roles, ...me.derived].map(r => `<span class="chip${me.roles.includes(r) ? " acc" : ""}">${esc(me.labels[r] || r)}</span>`).join("");
  $("header").innerHTML = `<div class="brand"><img class="logo" src="/logo.png" alt="M bank"><h1><a href="/">Худалдан авалтын платформ</a></h1></div>
    <div class="row"><span>${esc(me.full_name)} <span class="mut small">· ${esc(me.department || "")}</span></span>
    <button id="out">Гарах</button></div>`;
  $("#out").onclick = async () => { await api("/api/logout", "POST"); location.href = "/"; };
  // Бүх хуудсанд нэг цэс: нүүр, худалдан авалтын төрлүүд
  $("#tabs").innerHTML = me.workspaces.map(x =>
    `<a href="${esc(x.path)}" data-key="${esc(x.key)}" class="${x.key === active ? "on" : ""}"${x.key === active ? ' aria-current="page"' : ""}>${esc(x.title)}</a>`).join("");
  if ($("#roles")) $("#roles").innerHTML = roleChips;
  return me;
}

function fail(err) {
  $("#app").innerHTML = `<div class="alert red">${esc(err.message || err)}</div>`;
}

function card(title, sub, cls = "") {
  const el = document.createElement("section");
  el.className = "card " + cls;
  el.innerHTML = `<h3>${esc(title)}</h3>${sub ? `<p class="sub">${esc(sub)}</p>` : ""}<div class="body"></div>`;
  return el;
}

function kpis(list) {
  const el = document.createElement("div");
  el.className = "kpis";
  el.innerHTML = list.map(k => `<div class="kpi ${k.cls || ""}"><span>${esc(k.label)}</span><b>${esc(k.value)}</b>${k.note ? `<small>${esc(k.note)}</small>` : ""}</div>`).join("");
  return el;
}

function section(n, title) {
  const el = document.createElement("div");
  el.className = "sec";
  el.innerHTML = `<span class="num">${n}</span><h2>${esc(title)}</h2>`;
  return el;
}

/* Хэвтээ багана: [{label, value, cls?}] */
function hbars(rows, fmt = num, empty = "Өгөгдөл алга") {
  const el = document.createElement("div");
  if (!rows.length || rows.every(r => !r.value)) { el.className = "empty"; el.textContent = empty; return el; }
  el.className = "hb";
  const max = Math.max(...rows.map(r => r.value), 1);
  for (const r of rows) {
    const l = document.createElement("div"); l.className = "l"; l.textContent = r.label; l.title = r.label;
    const t = document.createElement("div"); t.className = "t";
    const f = document.createElement("div"); f.className = "f " + (r.cls || ""); f.style.width = (100 * r.value / max) + "%";
    t.append(f);
    const v = document.createElement("div"); v.className = "v"; v.textContent = fmt(r.value);
    el.append(l, t, v);
  }
  return el;
}

/* Босоо багана: [{x, value}] */
function columns(rows, fmt = num) {
  const el = document.createElement("div");
  el.className = "colchart";
  const max = Math.max(...rows.map(r => r.value), 1);
  for (const r of rows) {
    const c = document.createElement("div"); c.className = "c";
    const b = document.createElement("div"); b.className = "bar"; b.style.height = (100 * r.value / max) + "%";
    b.title = `${r.x}: ${fmt(r.value)}`;
    if (r.value) { const i = document.createElement("i"); i.textContent = fmt(r.value); b.append(i); }
    const x = document.createElement("div"); x.className = "x"; x.textContent = r.x;
    c.append(b, x); el.append(c);
  }
  return el;
}

/* Цагираг: [{label, value}] — өнгийг k0..k5 class-аар */
function donut(rows, center, centerLabel) {
  const total = rows.reduce((s, r) => s + r.value, 0);
  const el = document.createElement("div");
  el.className = "donut";
  const NS = "http://www.w3.org/2000/svg", R = 52, C = 2 * Math.PI * R;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("width", "140"); svg.setAttribute("height", "140"); svg.setAttribute("viewBox", "0 0 140 140");
  const bg = document.createElementNS(NS, "circle");
  bg.setAttribute("cx", 70); bg.setAttribute("cy", 70); bg.setAttribute("r", R); bg.setAttribute("class", "ring k5");
  bg.setAttribute("stroke-opacity", ".35"); svg.append(bg);
  let off = 0;
  rows.forEach((r, i) => {
    if (!r.value || !total) return;
    const len = C * r.value / total;
    const c = document.createElementNS(NS, "circle");
    c.setAttribute("cx", 70); c.setAttribute("cy", 70); c.setAttribute("r", R);
    c.setAttribute("class", "ring k" + (r.k ?? i % 6));
    c.setAttribute("stroke-dasharray", `${Math.max(len - 2, 1)} ${C}`);
    c.setAttribute("stroke-dashoffset", -off);
    c.setAttribute("transform", "rotate(-90 70 70)");
    svg.append(c); off += len;
  });
  const t1 = document.createElementNS(NS, "text"); t1.setAttribute("x", 70); t1.setAttribute("y", 72); t1.setAttribute("text-anchor", "middle");
  t1.setAttribute("class", "ctr"); t1.textContent = center ?? total;
  const t2 = document.createElementNS(NS, "text"); t2.setAttribute("x", 70); t2.setAttribute("y", 90); t2.setAttribute("text-anchor", "middle");
  t2.setAttribute("class", "ctr2"); t2.textContent = centerLabel || "";
  svg.append(t1, t2);
  const lg = document.createElement("div"); lg.className = "legend";
  lg.innerHTML = rows.map((r, i) => `<div><i class="k${r.k ?? i % 6}"></i>${esc(r.label)} <b>${num(r.value)}</b>${total ? ` <span class="mut">${Math.round(100 * r.value / total)}%</span>` : ""}</div>`).join("");
  el.append(svg, lg);
  return el;
}

/* Хүснэгт: cols = [{h, f(row) → html, n?}] */
function table(rows, cols, empty = "Мөр алга") {
  const el = document.createElement("div");
  if (!rows.length) { el.className = "empty"; el.textContent = empty; return el; }
  el.className = "tbl";
  el.innerHTML = `<table class="t"><thead><tr>${cols.map(c => `<th class="${c.n ? "n" : ""}">${esc(c.h)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(r => `<tr>${cols.map(c => `<td class="${c.n ? "n" : ""}">${c.f(r)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
  return el;
}

function put(parent, title, sub, content, cls) {
  const c = card(title, sub, cls);
  c.querySelector(".body").append(...[].concat(content));
  parent.append(c);
  return c;
}

function grid(parent, cls = "") {
  const g = document.createElement("div");
  g.className = "cols " + cls;
  parent.append(g);
  return g;
}
