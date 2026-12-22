"use strict";
/* Нэгдсэн урсгал: 1 Хүсэлт → 2 Төрөл → 3 Шалгалт ба шийдвэрийн хуудас → 4 Батлалт → 5 Шийдвэрийн сан.
   Хуудас (hash): #home, #direct, #special, #comparison (админ), #new[-төрөл], #e-<id>-<алхам>, #r-<id>. CSP хатуу: inline style, inline код ашиглахгүй. */
const STEPS = ["Хүсэлт", "Төрөл", "Шалгалт ба шийдвэрийн хуудас", "Батлалт", "Шийдвэрийн сан"];
const KIND = {
  direct: ["Шууд худалдан авалт", "5 сая ₮ хүртэл. Нэг нийлүүлэгчийн үнийн санал, нэхэмжлэх."],
  special: ["Тусгай нөхцөл", "Дүнгийн босго хамаарахгүй. Журмын 3.6-ийн нөхцөлийг нотлох баримт заавал."],
  comparison: ["Харьцуулалт", "5 сая ₮-өөс дээш. 3+ нийлүүлэгчийг оноогоор харьцуулна. 300 сая ₮-өөс дээш бол үнэлгээний хороо үнэлнэ."]};
// Төрөл бүрийн үндсэн хуудас: систем юу шалгадаг, холбоотой хэрэгсэл
const TYPE = {
  direct: {checks: ["Дүн 5 сая ₮-өөс хэтрээгүй эсэх (журам 3.1)", "Үнийн санал, нэхэмжлэх, хүчинтэй хугацаа, нийлбэр дүнгийн зөрүү", "30 хоногт хувааж авсан эсэх (3.2), давхардсан санал", "Өмнөх үнээс 15%-иас их өссөн эсэх, гэрээтэй бараа, ашиг сонирхлын зөрчил"],
    links: [["Тоон үзүүлэлт", "/dash/direct.html"]]},
  special: {checks: ["Нотлох баримтын PDF-ээс 1–5-р нөхцөлийг тогтоох (3.6, 3.7)", "Үнийн саналын тооцоо, хугацаа, захиалгын хүрээ, мастер гэрээ", "Дүрэм шийдээгүй асуултад AI хоёр дахь шалгалт", "Өмнөх ижил шийдвэр, үнийн түүх; банкны албан ёсны шийдвэрийн хуудас"],
    links: [["COSMOS агентаар файл шалгах", "/sc/"], ["Тоон үзүүлэлт", "/dash/sc.html", "review"]]},
  comparison: {checks: ["3 ба түүнээс дээш санал, файл бүрийн бүрдэл (3.4)", "Оноо: үнэ 45%, хугацаа 10%, техник 45% (8.3)", "Нийлүүлэгчийн ZIP баримтыг шаардлага бүртэй AI-аар тулгах", "300 сая ₮-өөс дээш: хорооны тушаал, үнэлгээний тайлан, хорооны оноо"],
    links: [["AI шинжилгээ хийх", "/tender/"], ["Тоон үзүүлэлт", "/dash/admin.html"], ["Тохиргоо", "/dash/admin.html#settings"]]}};
const isAdmin = () => me.roles.includes("admin");
const group = k => k === "tender" ? "comparison" : k || "direct";          // нээлттэй нь харьцуулалтын 300 сая ₮-өөс дээш хэлбэр
const COND = {1: "Хэвийн үйл ажиллагаа алдагдах", 2: "Нийлүүлэгч хязгаарлагдмал", 3: "Анхны нийлүүлэгч", 4: "Анхны гэрээлэгч", 5: "Төслийн захиалагчийн шаардлага"};
const FILES = {quote: "Үнийн санал", invoice: "Нэхэмжлэх", evidence: "Нотлох баримт", offer: "Нийлүүлэгчийн санал", committee: "Хороо томилсон тушаал", report: "Үнэлгээний тайлан, хурлын тэмдэглэл"};
const NEED = {direct: ["quote", "invoice"], comparison: ["offer", "evidence"], special: ["quote", "evidence"], tender: ["committee", "report", "offer"]};
const MANY = ["evidence", "offer", "report"];
const ACT = {submit: "Илгээв", approve: "Батлав", return: "Буцаав", cancel: "Цуцлав"};
const UNITS = ["ш", "ком", "багц", "хайрцаг", "боодол", "хос", "м", "м²", "м³", "кг", "тн", "л", "цаг", "хоног", "сар", "жил"];
const PERIODS = ["хоног", "сар", "жил"];
const PILL = {done: "green", approved: "green", cancelled: "red", blocked: "red", returned: "amber"};
let me = null, labels = {}, viewSeq = 0;

// Тоон талбарт зөвхөн тоо (бутархай нь цэгээр, 2 орон) бичигдэнэ
document.addEventListener("input", e => {
  const el = e.target, kind = el.dataset?.num;
  if (!kind) return;
  const ok = kind === "int" ? /^\d{0,4}$/ : /^\d{0,12}(\.\d{0,2})?$/;
  if (ok.test(el.value)) el.dataset.last = el.value;
  else el.value = el.dataset.last ?? el.defaultValue;
}, true);

const options = (list, cur) => list.map(v => `<option${v === cur ? " selected" : ""}>${v}</option>`).join("");
const field = (k, label, v, extra = "") => `<label>${label}<input name="${k}" ${extra} value="${esc(v ?? "")}"></label>`;
const DEC = 'data-num="dec" inputmode="decimal"';
const pill = (text, cls) => `<span class="pill ${cls || ""}">${esc(text)}</span>`;
const stepper = n => `<ol class="stepper" aria-label="Алхам">${STEPS.map((s, i) => `<li class="${i + 1 < n ? "past" : i + 1 === n ? "now" : ""}"${i + 1 === n ? ' aria-current="step"' : ""}><b>${i + 1 < n ? "✓" : i + 1}</b><span>${s}</span></li>`).join("")}</ol>`;
const alertsHtml = list => ["red", "amber", "green", "info"].flatMap(l => list.filter(a => a.level === l))
  .map(a => `<div class="al ${a.level}"><b>${esc(a.title)}</b>${esc(a.hint)}</div>`).join("");
const say = text => { const m = $("#msg"); if (m) { m.textContent = text; if (text) m.scrollIntoView({block: "nearest"}); } };

async function send(path, file) {
  const fd = new FormData(); fd.append("file", file);
  const res = await fetch(path, {method: "POST", headers: {"X-Requested-With": "shha"}, body: fd});
  if (!res.ok) { const d = await res.json().catch(() => ({})); throw new Error(`${file.name}: ${typeof d.detail === "string" ? d.detail : "файл хадгалагдсангүй"}`); }
}

/* ---------------------------------------------------------------- нэвтрэх, чиглүүлэх */

// Нүдний дүрс (нууц үг харуулах / нуух)
const EYE = `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>`;
const EYE_OFF = `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.7 5.1A10 10 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-2.2 3.2M6.6 6.6A17 17 0 0 0 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/><path d="M2 2l20 20"/></svg>`;
// Баруун талын зураг (Future Cities хэв маяг, ногоон өнгөөр): изометр барилгууд, хөвөгч шоо, цагаан тууз
// tower(x, y, w, h, faces): x,y = дээд талын оройн цэг, w = хагас өргөн, h = өндөр
const tower = (x, y, w, h, [l, r, t], extra = "") => {
  const L = [x - w, y + w / 2], B = [x, y + w], R = [x + w, y + w / 2];
  const pts = a => a.map(p => p.join(",")).join(" ");
  return `<g${extra}><polygon fill="url(#${l})" points="${pts([L, B, [B[0], B[1] + h], [L[0], L[1] + h]])}"/>
    <polygon fill="url(#${r})" points="${pts([B, R, [R[0], R[1] + h], [B[0], B[1] + h]])}"/>
    <polygon fill="url(#${t})" points="${pts([[x, y], R, B, L])}"/></g>`;
};
const grad = (id, stops, x2 = 0, y2 = 1) => `<linearGradient id="${id}" x1="0" y1="0" x2="${x2}" y2="${y2}">${stops.map((c, i) => `<stop offset="${i / (stops.length - 1)}" stop-color="${c}"/>`).join("")}</linearGradient>`;
const T1 = ["tL", "tR", "tT"], T2 = ["sL", "tR2", "tT2"], CB = ["cL", "cR", "cT"], CB2 = ["c2L", "c2R", "cT"];
const COVER = `<svg class="scene" viewBox="0 0 600 900" preserveAspectRatio="xMaxYMax slice" aria-hidden="true">
  <defs>
    ${grad("tL", ["#2ee0a8", "#16a6b0", "#0b5a6a"])}${grad("tR", ["#a8f5e0", "#3cc8c0", "#13708a"])}${grad("tT", ["#eaff6a", "#9ff5df"], 1, 1)}
    ${grad("tR2", ["#d9ff8a", "#3fd8b0", "#0f6f80"])}${grad("tT2", ["#ffffff", "#c9fbea"], 1, 1)}
    ${grad("cL", ["#8ff5d6", "#3aa8f0"])}${grad("cR", ["#14a088", "#0b5f6a"])}${grad("cT", ["#ffffff", "#dcfdf3"], 1, 1)}
    ${grad("c2L", ["#c8ff9a", "#2ee0a8"])}${grad("c2R", ["#3aa8f0", "#13608a"])}
    <pattern id="sL" width="7" height="10" patternUnits="userSpaceOnUse"><rect width="7" height="10" fill="#1fb89a"/><rect width="3" height="10" fill="#0a4a52"/></pattern>
    <filter id="soft" x="-10%" y="-30%" width="120%" height="160%"><feGaussianBlur stdDeviation="10"/></filter>
    <filter id="shade" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="14"/></filter>
  </defs>
  <path d="M-700 700 C -400 620, -150 560, 120 560 C 200 580, 260 720, 420 600 S 640 470, 700 520" fill="none" stroke="#fff" stroke-opacity=".45" stroke-width="70" stroke-linecap="round" filter="url(#soft)"/>
  <path d="M-700 860 C -400 800, -100 760, 160 740 C 230 760, 300 880, 470 760 S 660 660, 720 700" fill="none" stroke="#fff" stroke-opacity=".22" stroke-width="54" stroke-linecap="round" filter="url(#soft)"/>
  <g fill="#03302f" fill-opacity=".4" filter="url(#shade)"><ellipse cx="470" cy="610" rx="70" ry="22"/><ellipse cx="375" cy="710" rx="60" ry="18"/><ellipse cx="545" cy="760" rx="55" ry="16"/></g>
  ${tower(470, 250, 44, 330, T1)}
  ${tower(375, 430, 38, 250, T2)}
  ${tower(545, 470, 36, 260, T1)}
  ${tower(440, 610, 30, 160, ["tL", "tR2", "tT"])}
  ${tower(395, 210, 22, 22, CB, ' class="float f1"')}
  ${tower(210, 560, 26, 26, CB2, ' class="float f2"')}
  ${tower(560, 340, 18, 18, CB, ' class="float f3"')}
  ${tower(250, 700, 24, 24, CB2, ' class="float f1"')}
  ${tower(520, 680, 20, 20, CB, ' class="float f2"')}
</svg>`;

function login() {
  me = null;
  document.body.classList.add("login");
  $("#tabs").innerHTML = "";
  $("header").innerHTML = `<div class="brand"><img class="logo" src="/logo.png" alt="M bank"><h1>Худалдан авалтын платформ</h1></div>`;
  $("#app").innerHTML = `<div class="login-page">
    <section class="lp-side">
      <div class="brand lp-brand"><img class="logo" src="/logo.png" alt="M bank"><span>Худалдан авалтын платформ</span></div>
      <div class="lp-center"><form class="lp-form" id="lf" novalidate>
        <div class="lp-head"><h1>Тавтай морил</h1><p>Байгууллагын бүртгэлээрээ нэвтэрнэ үү</p></div>
        <div class="lp-field"><label for="lu">Нэвтрэх нэр</label><input id="lu" name="username" autocomplete="username" placeholder="ajiltan" required></div>
        <div class="lp-field"><label for="lpw">Нууц үг</label>
          <div class="lp-pw"><input id="lpw" name="password" type="password" autocomplete="current-password" required>
          <button type="button" class="eye" id="eye" aria-label="Нууц үг харуулах" aria-pressed="false">${EYE}</button></div></div>
        <div class="err" id="msg" role="alert"></div>
        <button class="pri lp-submit" id="lsub">Нэвтрэх</button>
      </form></div>
    </section>
    <aside class="lp-cover" aria-hidden="true"><div class="lp-art">${COVER}
      <div class="lp-copy"><span class="lp-mark"></span><h2>Худалдан<br>авалтын<br>платформ</h2><p>Хүсэлт, Шалгалт, Харьцуулалт, Баталгаажуулалт нэг дор.</p></div>
      <ol class="lp-steps"><li class="on"><b>01 Хүсэлт</b><span>Бараа, үнийн санал</span></li><li><b>02 Шалгалт</b><span>Журам, AI шинжилгээ</span></li><li><b>03 Харьцуулалт</b><span>Нийлүүлэгчийн санал, оноо</span></li><li><b>04 Баталгаажуулалт</b><span>Батлалт, шийдвэрийн сан</span></li></ol></div>
    </aside>

  </div>`;
  const pw = $("#lpw"), eye = $("#eye");
  eye.onclick = () => {
    const show = pw.type === "password";
    pw.type = show ? "text" : "password";
    eye.innerHTML = show ? EYE_OFF : EYE;
    eye.setAttribute("aria-label", show ? "Нууц үг нуух" : "Нууц үг харуулах");
    eye.setAttribute("aria-pressed", String(show));
  };
  $("#lu").focus();
  $("#lf").onsubmit = async e => {
    e.preventDefault();
    const data = Object.fromEntries(new FormData(e.target)), btn = $("#lsub");
    if (!data.username.trim() || !data.password) return say("Нэвтрэх нэр, нууц үгээ оруулна уу.");
    btn.disabled = true; btn.textContent = "Нэвтэрч байна…"; say("");
    try {
      const res = await fetch("/api/login", {method: "POST", headers: {"X-Requested-With": "shha", "Content-Type": "application/json"},
        body: JSON.stringify(data)});
      if (!res.ok) { const d = (await res.json().catch(() => ({}))).detail; throw new Error(typeof d === "string" ? d : "Нэвтэрч чадсангүй"); }
      start();
    } catch (err) { say(err.message); btn.disabled = false; btn.textContent = "Нэвтрэх"; }
  };
}

async function start() {
  try {
    const res = await fetch("/api/portal/me?v=4");
    if (res.status === 401) return login();
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || "Сервертэй холбогдсонгүй");
    me = await res.json();
    document.body.classList.remove("login");
    labels = (await api("/api/me")).labels;
    await frame("home", me);
  } catch (e) { return fail(e); }
  route();
}

async function route() {
  if (!me) return;
  const h = location.hash.slice(1) || "home", seq = ++viewSeq;
  const tab = k => document.querySelectorAll("#tabs a").forEach(a => a.classList.toggle("on", a.dataset.key === k));
  tab(h.replace(/^new-/, ""));
  const live = () => seq === viewSeq;          // хоцорч ирсэн хариу шинэ хуудсыг дарж зурахгүй
  let m;
  try {
    if (h === "comparison" && !isAdmin()) return location.replace("#home");
    if ((m = /^new(?:-(direct|special|comparison))?$/.exec(h))) step1(null, m[1]);
    else if (h === "home") { const d = await api("/api/requests"); if (live()) home(d); }
    else if (TYPE[h]) { const [d, b] = await Promise.all([api("/api/requests"), api("/api/decisions")]); if (live()) typePage(h, d, b); }
    else if ((m = /^e-(\d+)-([123])$/.exec(h))) {
      const r = await api("/api/requests/" + m[1]);
      if (!live()) return;
      if (r.requester_id !== me.id || !["draft", "returned"].includes(r.stage)) return location.replace("#r-" + r.id);
      tab(group(r.kind)); [step1, step2, step3][m[2] - 1](r);
    } else if ((m = /^r-(\d+)$/.exec(h))) { const r = await api("/api/requests/" + m[1]); if (live()) { tab(group(r.kind)); detail(r); } }
    else return location.replace("#home");
  } catch (err) { if (live() && me) fail(err); }
  if (live()) window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);
const go = h => { if (location.hash === "#" + h) route(); else location.hash = h; };

/* ---------------------------------------------------------------- нүүр, төрлийн хуудас */

const tile = (href, title, text, foot) => `<a class="tile" href="${href}"><h3>${esc(title)}</h3><p>${esc(text)}</p><span class="pill">${esc(foot)}</span></a>`;
const requestTable = (rows, empty) => table(rows, [
  {h: "Дугаар", f: r => `<a class="nw" href="#${r.stage === "draft" && r.mine ? `e-${r.id}-1` : `r-${r.id}`}">${esc(r.no)}</a>`},
  {h: "Зориулалт", f: r => `${esc(r.purpose)}<div class="small mut">${esc(r.department)}</div>`},
  {h: "Төрөл", f: r => esc(r.kind_label)},
  {h: "Нийлүүлэгч", f: r => esc(r.supplier || "—")},
  {h: "Дүн", n: 1, f: r => money(r.total)},
  {h: "Төлөв", f: r => pill(labels[r.stage], PILL[r.stage]) + (r.mine && r.stage !== "draft" ? " " + pill("Таны ээлж", "amber") : "")}], empty);

function home(all) {
  const mine = all.filter(r => r.mine), types = Object.keys(TYPE).filter(k => k !== "comparison" || isAdmin());
  $("#app").innerHTML = `<div class="hero"><div><h2>Сайн байна уу, ${esc(me.full_name)}</h2>
      <p>${mine.length ? `${mine.length} хүсэлт таны үйлдлийг хүлээж байна.` : "Таныг хүлээж буй хүсэлт алга."}</p></div></div>
    <div class="tiles main">${types.map(k => tile("#" + k, KIND[k][0], KIND[k][1], `${all.filter(r => group(r.kind) === k).length} хүсэлт`)).join("")}</div>
    ${mine.length ? `<div class="card"><h2>Таныг хүлээж буй</h2><div id="rows"></div></div>` : ""}`;
  if (mine.length) $("#rows").append(requestTable(mine));
}

function typePage(k, all, decisions) {
  const bank = decisions.filter(d => group(d.kind) === k), closed = new Set(bank.map(d => d.id)), review = me.roles.length > 0;
  const rows = all.filter(r => group(r.kind) === k && !closed.has(r.id)).sort((a, b) => b.mine - a.mine);
  $("#app").innerHTML = `<div class="hero"><div><h2>${KIND[k][0]}</h2><p>${KIND[k][1]}</p></div>
      <div class="row">${TYPE[k].links.filter(l => !l[2] || review).map(l => `<a class="btn" href="${l[1]}">${l[0]}</a>`).join("")}<a class="btn pri" href="#new-${k}">Шинэ хүсэлт</a></div></div>
    <div class="card"><h2>Явцад байгаа хүсэлт</h2><div id="rows"></div></div>
    <div class="card"><h2>Шийдвэрийн сан</h2><p class="note">Дууссан худалдан авалт. Засах, устгах боломжгүй.</p><div id="bank"></div></div>
    <details class="card"><summary>Систем юу шалгах вэ</summary><ul class="checks">${TYPE[k].checks.map(c => `<li>${c}</li>`).join("")}</ul></details>`;
  $("#rows").append(requestTable(rows, "Явцад хүсэлт алга. «Шинэ хүсэлт» дарж эхлүүлнэ."));
  bankTable($("#bank"), bank);
}

/* ---------------------------------------------------------------- 1. Хүсэлтийн маягт */

// Сервер бүтэн маягт хүлээж авдаг тул алхам бүр өөрийн талбарыг сольж бүтнээр нь илгээнэ
const body = (r, changes) => ({
  purpose: r.purpose || "", supplier: r.supplier || "", supplier_reg: r.supplier_reg || "", quote_no: r.quote_no || "",
  valid_until: r.valid_until || null, quote_total: r.quote_total ?? null, pay_terms: r.pay_terms || "", delivery: r.delivery || null,
  warranty: r.warranty || "", kind: r.kind || null, kind_reason: r.kind_reason || "", condition_no: r.condition_no || null,
  justification: r.justification || "", portal: !!r.portal,
  offers: (r.offers || []).map(({total_score, ...o}) => o),
  items: (r.items || []).map(({name, spec, unit, qty, price}) => ({name, spec, unit, qty, price})), ...changes});

function step1(old, preset) {
  const r = old || {items: [{}], kind: preset};
  $("#app").innerHTML = `${stepper(1)}<form id="f" novalidate>
    ${r.stage === "returned" ? `<div class="alert">Засварт буцсан: ${esc([...r.history].reverse().find(h => h.action === "return")?.note || "")}</div>` : ""}
    <div class="card"><h2>${old ? esc(old.no) : "Шинэ хүсэлт" + (preset ? ": " + KIND[preset][0] : "")}</h2><div class="grid">
      ${field("purpose", "Захиалгын зориулалт *", r.purpose, 'maxlength="500" placeholder="Юунд, яагаад хэрэгтэй вэ"')}
      ${field("supplier", "Нийлүүлэгч (мэдэгдэж байгаа бол)", r.supplier, 'maxlength="200"')}</div>
      <p class="note">Зориулалтаа дэлгэрэнгүй бичвэл систем худалдан авалтын төрлийг зөв таамаглана: яаралтай эсэх, сэлбэг, гэрээ сунгах, цорын ганц нийлүүлэгч гэх мэт.</p></div>
    <div class="card"><h2>Бараа, үйлчилгээ (үнэ НӨАТ-тэй)</h2><div class="tbl"><table id="items"><thead><tr><th>Нэр *</th><th>Техникийн тодорхойлолт</th><th>Нэгж</th><th>Тоо *</th><th>Нэгж үнэ *</th><th></th></tr></thead><tbody></tbody></table></div>
      <div class="row sp"><button type="button" id="add">+ Мөр нэмэх</button><div>Нийт: <b id="sum"></b></div></div></div>
    <div class="err" id="msg" role="alert"></div>
    <div class="row end"><button class="pri" id="next">Хадгалаад төрөл тодорхойлох →</button></div></form>`;
  const read = () => [...document.querySelectorAll("#items tbody tr")].map(tr =>
    Object.fromEntries([...tr.querySelectorAll("[data-k]")].map(i => [i.dataset.k, i.value.trim()]))).filter(i => i.name || i.qty || i.price);
  const sum = () => $("#sum").textContent = money(read().reduce((s, i) => s + (+i.qty || 0) * (+i.price || 0), 0));
  const NAMES = {name: "Нэр", spec: "Техникийн тодорхойлолт", qty: "Тоо", price: "Нэгж үнэ"};
  const addRow = (i = {}) => {
    const tr = document.createElement("tr");
    const cell = k => k === "unit" ? `<select data-k="unit" aria-label="Нэгж">${options(UNITS, i.unit || "ш")}</select>`
      : `<input data-k="${k}" aria-label="${NAMES[k]}" ${k === "qty" || k === "price" ? DEC : ""} value="${esc(i[k] ?? "")}">`;
    tr.innerHTML = ["name", "spec", "unit", "qty", "price"].map(k => `<td>${cell(k)}</td>`).join("") + `<td><button type="button" aria-label="Мөр устгах">×</button></td>`;
    tr.querySelector("button").onclick = () => { tr.remove(); sum(); };
    $("#items tbody").appendChild(tr);
  };
  r.items.forEach(addRow); sum();
  $("#items").oninput = sum; $("#add").onclick = () => addRow();
  let savedId = old?.id;
  $("#f").onsubmit = async e => {
    e.preventDefault();
    const f = e.target.elements, data = body(r, {purpose: f.purpose.value.trim(), supplier: f.supplier.value.trim(), items: read()});
    if (!data.purpose || !data.items.length || data.items.some(i => !i.name || !(i.qty > 0) || !(i.price > 0)))
      return say("Зориулалт, бараа бүрийн нэр, тоо, нэгж үнийг бөглөнө үү.");
    $("#next").disabled = true; say("");
    try {
      if (savedId) await api("/api/requests/" + savedId, "PUT", data);
      else savedId = (await api("/api/requests", "POST", data)).id;
      go(`e-${savedId}-2`);
    } catch (err) { say(err.message); $("#next").disabled = false; }
  };
}

/* ---------------------------------------------------------------- 2. Төрөл */

function step2(r) {
  // Гурван төрөл; харьцуулалт зөвхөн админд. Нээлттэй хэлбэрийг дүнгээр систем өөрөө сонгоно
  const s = r.suggestion, types = Object.keys(KIND).filter(k => k !== "comparison" || isAdmin());
  const value = k => k === "comparison" && ["comparison", "tender"].includes(s.kind) ? s.kind : k === "comparison" && r.total > 300e6 ? "tender" : k;
  const want = group(s.kind), cur = group(r.kind || s.kind), blocked = !types.includes(want);
  $("#app").innerHTML = `${stepper(2)}<form id="f">
    <div class="card"><h2>${esc(r.no)}: худалдан авалтын төрөл</h2>
      <div class="al ${blocked ? "amber" : "info"}"><b>${blocked ? "Харьцуулалт шаардлагатай: админд хандана уу" : `Системийн санал: ${KIND[want][0]}`}</b>${s.reasons.map(esc).join(" ")}${blocked ? " Харьцуулалтыг зөвхөн админ гүйцэтгэнэ. Нотлох баримттай бол тусгай нөхцөл сонгож болно." : ""}</div>
      <fieldset class="kinds"><legend class="sr">Төрөл сонгох</legend>${types.map(k => `<label class="kind">
        <input type="radio" name="kind" value="${value(k)}"${k === cur ? " checked" : ""}><b>${KIND[k][0]}</b><span>${KIND[k][1]}</span>${k === want ? pill("Санал болгосон", "green") : ""}</label>`).join("")}</fieldset>
      <label id="why">Өөр төрөл сонгосон үндэслэл *<textarea name="kind_reason" rows="2" maxlength="500">${esc(r.kind_reason)}</textarea></label></div>
    <div class="err" id="msg" role="alert"></div>
    <div class="row sp"><a class="btn" href="#e-${r.id}-1">← Хүсэлт засах</a><button class="pri" id="next">Үргэлжлүүлэх →</button></div></form>`;
  const f = $("#f").elements, sync = () => { $("#why").hidden = !f.kind.value || f.kind.value === s.kind; };
  $("#f").onchange = sync; sync();
  $("#f").onsubmit = async e => {
    e.preventDefault();
    const kind = f.kind.value, reason = kind === s.kind ? "" : f.kind_reason.value.trim();
    if (!kind) return say("Худалдан авалтын төрлөө сонгоно уу.");
    if (kind !== s.kind && !reason) return say("Системийн саналаас өөр төрөл сонгосон үндэслэлээ бичнэ үү.");
    // Төрөл өөрчлөгдвөл өмнөх төрөлд зориулсан үндэслэл, нөхцөл тохирохгүй тул шинээр гаргана
    const changed = kind !== r.kind ? {justification: "", condition_no: kind === "special" ? s.condition_no : null} : {};
    $("#next").disabled = true;
    try { await api("/api/requests/" + r.id, "PUT", body(r, {kind, kind_reason: reason, ...changed})); go(`e-${r.id}-3`); }
    catch (err) { say(err.message); $("#next").disabled = false; }
  };
}

/* ---------------------------------------------------------------- 3. Баримт, шалгалт, шийдвэрийн хуудас */

function step3(r) {
  const kind = r.effective_kind, many = kind === "comparison" || kind === "tender";
  const w = /^(\d{1,3}) (хоног|сар|жил)$/.exec(r.warranty || "") || [null, "", "сар"];
  const today = new Date().toLocaleDateString("sv-SE"), red = r.alerts.filter(a => a.level === "red").length;
  const fileBox = k => `<div class="filebox"><label>${FILES[k]}${k === "evidence" && kind === "comparison" ? " (зөвхөн 2 саналтай бол)" : ""}
      <input type="file" data-file="${k}" accept=".pdf,.png,.jpg,.jpeg${k === "quote" || k === "offer" ? ",.xlsx" : ""}"${MANY.includes(k) ? " multiple" : ""}></label>
    ${r.files.filter(x => x.kind === k).map(x => `<div class="file"><a href="/api/files/${x.id}">${esc(x.filename)}</a><button type="button" data-rm="${x.id}" aria-label="${esc(x.filename)} хасах">×</button></div>`).join("")}</div>`;
  $("#app").innerHTML = `${stepper(3)}<form id="f" novalidate>
    <div class="card"><div class="row sp"><h2>${esc(r.no)}: ${esc(r.kind_label)}</h2><b>${money(r.total)}</b></div>
      ${many ? `<p class="sub">${kind === "comparison" ? "Оноо = үнэ 45% + хугацаа 10% + техник 45% (журам 8.3). Хамгийн бага үнэ, хамгийн богино хугацаа бүтэн оноо авна." : "Хорооны өгсөн нийт оноог (0–100) оруулна."} «Шалгарсан» нэгийг сонгоно.</p>
        <div class="tbl"><table id="offers"><thead><tr><th>Шалгарсан</th><th>Нийлүүлэгч *</th><th>Үнэ (₮) *</th><th>Хугацаа (хоног)${kind === "comparison" ? " *" : ""}</th><th>${kind === "comparison" ? "Техник (0–100) *" : "Нийт оноо (0–100) *"}</th><th>Шаардлага хангасан</th><th>Тайлбар</th><th class="n">Оноо</th><th></th></tr></thead><tbody></tbody></table></div>
        <div class="row"><button type="button" id="addo">+ Санал нэмэх</button><select id="aijob" aria-label="AI шинжилгээ" hidden></select><a href="/tender/">AI шинжилгээ хийх</a></div>
        <label class="check"><input type="checkbox" name="portal"${r.portal ? " checked" : ""}> М-Си-Эс нийлүүлэгчийн порталаар зарласан</label>` : ""}
      ${kind === "special" ? `<label>Тусгай нөхцөл (журам 3.6)<select name="condition_no"><option value="">Нотлох баримтаас системээр тогтоох</option>${Object.entries(COND).map(([n, t]) => `<option value="${n}"${+n === r.condition_no ? " selected" : ""}>${n}. ${t}</option>`).join("")}</select></label>` : ""}
      <div class="grid">${many ? "" : field("supplier", "Нийлүүлэгч *", r.supplier, 'maxlength="200"')}
        ${field("supplier_reg", "Нийлүүлэгчийн регистр", r.supplier_reg, 'maxlength="30"')}
        ${field("quote_no", "Үнийн саналын дугаар", r.quote_no, 'maxlength="60"')}
        ${field("valid_until", "Санал хүчинтэй хугацаа", r.valid_until, 'type="date" max="2099-12-31"')}
        ${field("quote_total", "Саналын нийт дүн (₮, НӨАТ-тэй)", r.quote_total, DEC)}
        ${field("pay_terms", "Төлбөрийн нөхцөл *", r.pay_terms, 'maxlength="200"')}
        ${field("delivery", "Нийлүүлэх огноо *", r.delivery, `type="date" min="${today}" max="2099-12-31"`)}
        <label>Баталгаат хугацаа *<span class="pair"><input name="wn" data-num="int" inputmode="numeric" maxlength="3" value="${w[1]}" aria-label="Баталгаат хугацааны тоо"><select name="wu" aria-label="Баталгаат хугацааны нэгж">${options(PERIODS, w[2])}</select></span></label></div></div>
    <div class="card"><h2>Хавсралт</h2><p class="sub">PDF, PNG, JPEG. Үнийн санал Excel (.xlsx) байж болно.</p><div class="grid">${NEED[kind].map(fileBox).join("")}</div></div>
    <div class="card"><div class="row sp"><h2>Журмын шалгалт</h2>${red ? pill(`Шийдэх ${red}`, "red") : pill("Илгээхэд бэлэн", "green")}</div>${alertsHtml(r.alerts)}
      <div class="row"><button type="button" id="recheck">Хадгалаад дахин шалгах</button>${aiButton(r)}</div></div>
    <div class="card"><div class="row sp"><h2>Шийдвэрийн хуудас</h2><a class="btn" href="/api/requests/${r.id}/sheet.xlsx">Төслийг Excel-ээр харах</a></div>
      ${sheetFacts(r)}
      <label>Тайлбар, үндэслэл<textarea name="justification" rows="5" maxlength="3000">${esc(r.justification || r.draft_justification)}</textarea></label>
      <p class="note">Үндэслэлийг систем төсөллөсөн, та засаж болно. Бусад мэдээлэл дээрх маягтаас автоматаар бөглөгдөнө.</p></div>
    <div class="err" id="msg" role="alert"></div>
    <div class="row sp"><a class="btn" href="#e-${r.id}-2">← Төрөл солих</a><button class="pri" id="send">Шууд удирдлагад илгээх</button></div></form>`;

  const f = $("#f").elements;
  const addOffer = (o = {}) => {
    const tr = document.createElement("tr"), win = o.supplier && o.supplier.toLowerCase() === (r.supplier || "").toLowerCase();
    tr.innerHTML = `<td><input type="radio" name="win" aria-label="Шалгарсан"${win ? " checked" : ""}></td>
      <td><input data-o="supplier" aria-label="Нийлүүлэгч" maxlength="200" value="${esc(o.supplier ?? "")}"></td>
      <td><input data-o="price" aria-label="Үнэ" ${DEC} value="${esc(o.price ?? "")}"></td>
      <td><input data-o="days" aria-label="Хугацаа, хоног" data-num="int" inputmode="numeric" value="${esc(o.days ?? "")}"></td>
      <td><input data-o="score" aria-label="Оноо" ${DEC} value="${esc(o.score ?? "")}"></td>
      <td><input type="checkbox" data-o="ok" aria-label="Шаардлага хангасан"${o.ok === false ? "" : " checked"}></td>
      <td><input data-o="note" aria-label="Тайлбар" maxlength="500" value="${esc(o.note ?? "")}"></td>
      <td class="n"><b>${o.total_score ?? "—"}</b></td><td><button type="button" aria-label="Санал устгах">×</button></td>`;
    tr.querySelector("button").onclick = () => tr.remove();
    $("#offers tbody").append(tr);
  };
  if (many) { (r.offers.length ? r.offers : [{supplier: r.supplier}, {}, {}]).forEach(addOffer); $("#addo").onclick = () => addOffer(); importAi(addOffer); }

  const collect = () => {
    const v = k => f[k].value.trim();
    const data = {supplier_reg: v("supplier_reg"), quote_no: v("quote_no"), valid_until: v("valid_until") || null, quote_total: v("quote_total") || null,
      pay_terms: v("pay_terms"), delivery: v("delivery") || null, warranty: +v("wn") ? `${+v("wn")} ${v("wu")}` : ""};
    if (["valid_until", "delivery"].some(k => f[k].validity.badInput)) throw new Error("Огноогоо бүтэн, зөв сонгоно уу.");
    if (data.delivery && data.delivery < today && data.delivery !== r.delivery) throw new Error("Нийлүүлэх огноо өнөөдрөөс өмнө байж болохгүй.");
    // Гараар засаагүй төслийг хадгалахгүй: мэдээлэл өөрчлөгдөхөд систем шинээр төсөллөнө
    const j = v("justification"); data.justification = !r.justification && j === (r.draft_justification || "").trim() ? "" : j;
    if (kind === "special") data.condition_no = +v("condition_no") || null;
    if (!many) { data.supplier = v("supplier"); return data; }
    data.portal = f.portal.checked; data.offers = []; data.supplier = "";
    for (const tr of document.querySelectorAll("#offers tbody tr")) {
      const o = Object.fromEntries([...tr.querySelectorAll("[data-o]")].map(i => [i.dataset.o, i.type === "checkbox" ? i.checked : i.value.trim()]));
      if (!o.supplier && !o.price) continue;
      if (!o.supplier || !(o.price > 0)) throw new Error("Санал бүрийн нийлүүлэгч, үнийг бөглөнө үү.");
      if (o.score !== "" && o.score > 100) throw new Error("Оноо 0–100 хооронд байна.");
      data.offers.push({...o, days: o.days === "" ? null : +o.days, score: o.score === "" ? null : o.score});
      if (tr.querySelector("[name=win]").checked) data.supplier = o.supplier;
    }
    return data;
  };
  const busy = on => $("#f").querySelectorAll("button, input[type=file]").forEach(b => { b.disabled = on; });
  // Үйлдэл бүр эхлээд маягтыг хадгална: дахин зурахад бичсэн зүйл алга болохгүй
  const run = async (fn, after) => {
    say("");
    let data;
    try { data = collect(); } catch (err) { return say(err.message); }
    busy(true);
    const y = window.scrollY;
    try {
      await api("/api/requests/" + r.id, "PUT", body(r, data));
      let problem = "";
      try { await fn(); if (after) return after(); } catch (err) { problem = err.message; }
      const fresh = await api("/api/requests/" + r.id);
      if (location.hash !== `#e-${r.id}-3`) return;
      step3(fresh); window.scrollTo(0, y); if (problem) say(problem);
    } catch (err) { busy(false); say(err.message); }
  };
  document.querySelectorAll("[data-file]").forEach(i => i.onchange = () => {
    const files = [...i.files], k = i.dataset.file;
    if (files.length) run(async () => { for (const x of files) await send(`/api/requests/${r.id}/files/${k}`, x); });
  });
  document.querySelectorAll("[data-rm]").forEach(b => b.onclick = () => run(() => api(`/api/requests/${r.id}/files/${b.dataset.rm}`, "DELETE")));
  $("#recheck").onclick = () => run(async () => {});
  if ($("#ai")) $("#ai").onclick = () => run(() => api(`/api/requests/${r.id}/ai`, "POST"));
  $("#f").onsubmit = e => { e.preventDefault(); run(() => api(`/api/requests/${r.id}/submit`, "POST"), () => go("r-" + r.id)); };
}

// Тусгай нөхцөл: дүрэм шийдээгүй асуулт байвал л AI товч гарна
const aiButton = r => r.ai && r.ai.questions && !r.ai.done ? `<button type="button" id="ai">AI-аар дахин шалгах (${r.ai.questions} асуулт)</button>` : "";

/* Харьцуулалт: хадгалсан AI шинжилгээний нийлүүлэгч, үнэ, шаардлагын оноог саналын хүснэгтэд оруулна */
async function importAi(addOffer) {
  const jobs = (await api("/api/tender/jobs").catch(() => [])).filter(j => j.status === "done"), sel = $("#aijob");
  if (!sel || !jobs.length) return;
  sel.hidden = false;
  sel.innerHTML = `<option value="">AI шинжилгээнээс оруулах…</option>` + jobs.map((j, n) => `<option value="${n}">${esc((j.created_at || "").slice(0, 10))} · ${esc((j.requirements || "").trim().split("\n")[0].slice(0, 50))} (${j.companies.length})</option>`).join("");
  sel.onchange = () => {
    if (sel.value === "") return;
    const ok = jobs[sel.value].companies.filter(c => c.result && !c.result._error);
    const rows = [...document.querySelectorAll("#offers tbody tr")], name = tr => tr.querySelector("[data-o=supplier]").value.trim();
    if (rows.some(name) && !confirm("Хүснэгтэд байгаа саналуудыг AI шинжилгээнийхээр солих уу?")) { sel.value = ""; return; }
    rows.forEach(tr => tr.remove());
    ok.forEach(c => addOffer({supplier: c.name, price: Number(c.result.price_total) || "", score: c.result.overall_score, note: "AI шинжилгээний оноо"}));
    say("AI-ийн өгсөн оноо, үнийг баримттай тулгаж, хугацааг бөглөөд «Хадгалаад дахин шалгах» дарна уу.");
  };
}

/* ---------------------------------------------------------------- шийдвэрийн хуудас, дэлгэрэнгүй */

const facts = list => `<dl class="facts">${list.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v || "—")}</dd></div>`).join("")}</dl>`;
const sheetFacts = r => facts([["Захиалагч нэгж", r.department], ["Хүсэлт үүсгэгч", r.requester], ["Зориулалт", r.purpose],
  ["Төрөл", r.kind_label], ...(r.effective_kind === "special" ? [["Тусгай нөхцөл", r.condition_no ? `${r.condition_no}. ${r.condition_label}` : "Баримтаас тогтоогдоно"]] : []),
  ["Нийлүүлэгч", r.supplier + (r.supplier_reg ? ` (${r.supplier_reg})` : "")],
  ["Үнийн санал", (r.quote_no || "—") + (r.valid_until ? ` · ${r.valid_until} хүртэл` : "")],
  ["Төлбөрийн нөхцөл", r.pay_terms], ["Нийлүүлэх огноо", r.delivery], ["Баталгаат хугацаа", r.warranty],
  ["Төсөв", r.budget_amount ? `${r.budget_line} · ${money(r.budget_amount)}` : "Санхүүгийн шатанд баталгаажна"], ["Нийт дүн", money(r.total)]]);

function detail(r) {
  const editable = ["draft", "returned"].includes(r.stage), closed = ["done", "cancelled"].includes(r.stage);
  const red = r.alerts.some(a => a.level === "red"), amber = r.alerts.some(a => a.level === "amber");
  const blocked = red && r.stage !== "manager";
  let act = "";
  if (r.can_act && editable) act = `<label>Цуцлах шалтгаан<textarea id="note" rows="2"></textarea></label><div class="err" id="msg" role="alert"></div>
    <div class="row"><a class="btn pri" href="#e-${r.id}-1">Засаад илгээх</a><button class="dan" data-a="cancel">Цуцлах</button></div>`;
  else if (r.can_act) act = `${r.stage === "finance" ? `<div class="grid"><label>Төсвийн зүйл *<input id="bl" maxlength="100"></label><label>Боломжит төсөв (₮) *<input id="ba" ${DEC}></label></div>` : ""}
    <label>Тайлбар${r.stage === "proc1" && amber ? " (шар анхааруулгад заавал)" : ""}<textarea id="note" rows="3" maxlength="1000"></textarea></label>
    ${blocked ? `<p class="err small">Улаан анхааруулгатай тул батлах боломжгүй. Засварлуулахаар буцаана уу.</p>` : ""}<div class="err" id="msg" role="alert"></div>
    <div class="row"><button class="pri" data-a="approve"${blocked ? " disabled" : ""}>Батлах</button>
    <button data-a="return">Засварлуулахаар буцаах</button><button class="dan" data-a="cancel">Цуцлах</button></div>`;
  const d = r.decision;
  const lock = r.stage === "done" || d ? `<div class="alert ${d && !d.intact ? "red" : r.stage === "done" ? "ok" : ""}">${r.stage === "done" ? "Батлагдсан" : "Цуцлагдсан"}: засах боломжгүй түгжигдсэн.
    ${d ? `Шийдвэрийн санд ${esc(new Date(d.decided_at).toLocaleString("sv-SE").slice(0, 16))}-д хадгалсан. ${d.intact ? "Бүрэн бүтэн байдал: зөв." : "Анхаар: файл хадгалснаас хойш өөрчлөгдсөн байна (SHA-256)."}` : ""}</div>` : "";
  $("#app").innerHTML = `${stepper(editable ? 1 : closed ? 6 : 4)}${lock}
    <div class="card"><div class="row sp"><h2>${esc(r.no)}: ${esc(r.kind_label)}</h2><div class="row">${pill(labels[r.stage], PILL[r.stage])}
      <a class="btn" href="/api/requests/${r.id}/sheet.xlsx">Шийдвэрийн хуудас (Excel)</a></div></div>
      ${sheetFacts(r)}
      <div class="tbl"><table><tr><th>Бараа</th><th>Тодорхойлолт</th><th class="n">Тоо</th><th class="n">Нэгж үнэ</th><th class="n">Нийт</th></tr>
      ${r.items.map(i => `<tr><td>${esc(i.name)}</td><td>${esc(i.spec)}</td><td class="n">${Number(i.qty)} ${esc(i.unit)}</td><td class="n">${money(i.price)}</td><td class="n">${money(i.qty * i.price)}</td></tr>`).join("")}
      <tr><th colspan="4">Худалдан авалтын дүн</th><td class="n"><b>${money(r.total)}</b></td></tr></table></div>
      <h3>Тайлбар, үндэслэл</h3><p class="just">${esc(r.justification || r.draft_justification || "—")}</p>
      <h3>Хавсралт</h3><p>${r.files.map(f => `${esc(FILES[f.kind])}: <a href="/api/files/${f.id}">${esc(f.filename)}</a>`).join("<br>") || "Хавсралтгүй"}</p></div>
    ${r.offers.length ? `<div class="card"><h2>Саналууд</h2><div id="of"></div></div>` : ""}
    ${r.alerts.length ? `<div class="card"><h2>Журмын шалгалт</h2>${alertsHtml(r.alerts)}${editable ? "" : aiButton(r)}</div>` : ""}
    ${act ? `<div class="card hot"><h2>${editable ? "Таны хүсэлт" : "Таны шийдвэр: " + esc(labels[r.stage])}</h2>${act}</div>` : ""}
    <div class="card"><h2>Батлалт</h2>${route4(r)}<div id="hist"></div></div>`;
  if (r.offers.length) $("#of").append(table(r.offers, [
    {h: "Нийлүүлэгч", f: o => esc(o.supplier) + (o.supplier.toLowerCase() === r.supplier.toLowerCase() ? " " + pill("Шалгарсан", "green") : "")},
    {h: "Үнэ", n: 1, f: o => money(o.price)}, {h: "Хоног", n: 1, f: o => o.days ?? "—"}, {h: "Шаардлага", f: o => o.ok ? "Хангасан" : "Хангаагүй"},
    {h: "Тайлбар", f: o => esc(o.note)}, {h: "Нийт оноо", n: 1, f: o => `<b>${o.total_score ?? "—"}</b>`}]));
  $("#hist").append(table(r.history, [
    {h: "Огноо", f: h => nw(new Date(h.at).toLocaleString("sv-SE").slice(0, 16))}, {h: "Шат", f: h => esc(labels[h.stage])},
    {h: "Хэн", f: h => esc(h.who)}, {h: "Үйлдэл", f: h => ACT[h.action]}, {h: "Тайлбар", f: h => esc(h.note)}], "Илгээгээгүй байна"));
  if ($("#ai")) $("#ai").onclick = async e => {
    e.target.disabled = true; e.target.textContent = "AI шалгаж байна…";
    try { await api(`/api/requests/${r.id}/ai`, "POST"); route(); }
    catch (err) { say(err.message); e.target.disabled = false; e.target.textContent = "AI-аар дахин шалгах"; }
  };
  document.querySelectorAll("[data-a]").forEach(b => b.onclick = async () => {
    if (b.dataset.a === "cancel" && !confirm("Хүсэлтийг цуцлах уу? Цуцалсны дараа засах, сэргээх боломжгүй.")) return;
    b.disabled = true;
    try {
      await api(`/api/requests/${r.id}/decision`, "POST", {action: b.dataset.a, version: r.version, note: $("#note").value,
        budget_line: $("#bl")?.value || "", budget_amount: $("#ba")?.value || null});
      route();
    } catch (err) { say(err.message); b.disabled = false; }
  });
}

/* Батлах дараалал: өнгөрсөн, одоогийн, дараагийн шат */
function route4(r) {
  const order = ["manager", "proc1", "finance", "proc2", "approver"], at = r.stage === "done" ? 5 : order.indexOf(r.stage);
  if (at < 0) return "";
  return `<ol class="route">${order.map((s, i) => {
    const who = s === "approver" ? r.approvers.map(a => a.full_name + (a.approved_at ? " ✓" : "")).join(", ") : "";
    return `<li class="${i < at ? "past" : i === at ? "now" : ""}"><b>${esc(labels[s])}</b><span>${i < at ? "Батласан" : i === at ? "Хүлээж байна" : "Дараагийн"}${who ? ": " + esc(who) : ""}</span></li>`;
  }).join("")}</ol>`;
}

/* ---------------------------------------------------------------- 5. Шийдвэрийн сан */

function bankTable(el, all) {
  if (!all.length) return el.append(table([], [], "Дууссан шийдвэр алга. Хүсэлт батлагдмагц энд хадгалагдана."));
  el.innerHTML = `<div class="grid"><label>Хайх<input id="q" type="search" placeholder="Дугаар, нийлүүлэгч, зориулалт, нэгж"></label>
    <label>Үр дүн<select id="k2"><option value="">Бүгд</option>${[...new Map(all.map(d => [d.outcome, d.outcome_label]))].map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("")}</select></label></div><div id="found"></div>`;
  const draw = () => {
    const q = $("#q").value.trim().toLowerCase(), k2 = $("#k2").value;
    const rows = all.filter(d => (!k2 || d.outcome === k2) && (!q || [d.no, d.supplier, d.purpose, d.department].join(" ").toLowerCase().includes(q)));
    $("#found").replaceChildren(table(rows, [
      {h: "Дугаар", f: d => d.id ? `<a class="nw" href="#r-${d.id}">${esc(d.no)}</a>` : `${nw(d.no || "—")}<div class="small mut">өмнөх COSMOS</div>`},
      {h: "Огноо", f: d => nw(d.date)},
      {h: "Зориулалт", f: d => `${esc(d.purpose)}<div class="small mut">${esc(d.department)}</div>`},
      {h: "Нийлүүлэгч", f: d => esc(d.supplier || "—")}, {h: "Дүн", n: 1, f: d => money(d.total)},
      {h: "Үр дүн", f: d => pill(d.outcome_label, PILL[d.outcome])},
      {h: "Хуудас, баримт", f: d => d.id ? `<a href="/api/requests/${d.id}/sheet.xlsx">Шийдвэрийн хуудас</a>` : d.files.filter(x => !x.name.endsWith(".json")).map(x => `<a class="small" href="/api/sc/file?path=${encodeURIComponent(x.path)}">${esc(x.name)}</a>`).join("<br>") || "—"}],
      "Хайлтад тохирох шийдвэр алга"));
  };
  $("#q").oninput = $("#k2").onchange = draw; draw();
}

start();
