"use strict";
/* Тусгай нөхцөл: тоон үзүүлэлт (COSMOS (2).zip): шийдвэрийн сан (бүх хэрэг, бүх үр дүн) + архив (батлагдсан) */
const ST_CLS = {approved: "green", returned: "amber", switched: "", blocked: "red"};
const CONF = {high: "өндөр", medium: "дунд", low: "бага"};

(async () => {
  let me, d;
  try { me = await frame("sc"); d = await api("/api/dash/sc"); } catch (e) { return fail(e); }
  const app = $("#app"); app.innerHTML = "";
  const k = d.kpi;
  const top = document.createElement("div"); top.className = "row sp";
  top.innerHTML = `<span class="chip${d.demo_date ? "" : " acc"}">${d.demo_date ? "Demo огноо" : "Огноо"}: ${esc(d.today)}</span><a class="btn" href="/#new-special">+ Шинэ хүсэлт</a>`;
  app.append(top);
  if (d.run && d.run.pending) {
    const a = document.createElement("div"); a.className = "alert";
    a.innerHTML = `Хүлээгдэж буй шалгах цэг: <b>${esc(d.run.pending.title)}</b>. <a href="/sc/">Нээх →</a>`;
    app.append(a);
  }
  if (k.tampered) {
    const a = document.createElement("div"); a.className = "alert red";
    a.textContent = `Архивын ${k.tampered} хэрэгт файл архивласнаас хойш өөрчлөгдсөн байна (SHA-256). Шалгана уу.`;
    app.append(a);
  }
  app.append(kpis([
    {label: "Нийт хэрэг", value: num(k.cases), note: "шийдвэрийн сан"},
    {label: "Батлагдсан", value: num(k.approved), cls: "hot", note: `${mln(k.approved_amount)} ₮`},
    {label: "Батлагдсан хувь", value: pct(k.approval_rate)},
    {label: "Буцаасан", value: num(k.returned), cls: k.returned ? "warn" : ""},
    {label: "Өөр арга руу", value: num(k.switched), note: "ихэвчлэн Харьцуулалт"},
    {label: "Хаалттай", value: num(k.blocked), cls: k.blocked ? "bad" : "", note: "улаан ШИЙДЭХ карт"},
    {label: "Дундаж гарын үсэг", value: k.avg_signers ?? "—", note: "цахим батлалтын мөр"},
  ]));

  app.append(section(1, "Үр дүн ба нөхцөл"));
  let g = grid(app);
  put(g, "Хэргийн үр дүн", "Агент + хоёр шалгах цэг + цахим батлалт", donut(d.status.map((s, i) => ({label: s.label, value: s.value, k: [0, 1, 2, 3][i]})), k.cases, "хэрэг"));
  put(g, "Тусгай нөхцөл (журам 3.6)", "Агентын тогтоосон нөхцөл", hbars(d.conditions.map(c => ({label: c.label.replace(/\s*\(.*\)\s*$/, ""), value: c.value}))));
  put(g, "Дүнгийн бүс", "Эрх шилжүүлэх матрицын босгоор (НӨАТ-тэй)", hbars(d.bands.map((b, i) => ({...b, cls: i >= 5 ? "red" : i >= 3 ? "vio" : ""}))));
  put(g, "Хаалт, буцаалтын шалтгаан", "Батлагдаагүй хэргүүдийн шийдэх зүйл", hbars(d.blockers.map(b => ({...b, cls: "red"})), num, "Шалтгаан бүртгэгдээгүй"));
  put(g, "Захиалагч нэгж", "Хэргийн тоо · батлагдсан дүн", table(d.units, [
    {h: "Нэгж", f: u => esc(u.label)}, {h: "Хэрэг", n: 1, f: u => u.value}, {h: "Батлагдсан", n: 1, f: u => u.amount ? mln(u.amount) + " ₮" : "—"}]));
  put(g, "Нотлох баримтын хугацаа", "Архивын хэргүүд, 120 хоногийн дотор дуусах", table(d.expiring, [
    // нарийн карт: дугаар + нийлүүлэгчийг нэг нүдэнд (4 багана багтахгүй байсан)
    {h: "Хэрэг", f: e => `<b>${nw(e.number)}</b><div class="small mut">${esc(e.supplier)}</div>`},
    {h: "Хүчинтэй", f: e => nw(e.valid_until)},
    {h: "Үлдсэн", n: 1, f: e => `<span class="pill nw ${e.days_left < 0 ? "red" : e.days_left < 45 ? "amber" : "green"}">${e.days_left < 0 ? "дууссан" : e.days_left + " хоног"}</span>`}],
    "Ойрын хугацаанд дуусах баримт алга"));

  app.append(section(2, "Архив ба сан"));
  put(app, "Архив (батлагдсан худалдан авалт)", "Файлууд read-only, SHA-256-аар шалгана. Файлуудыг «Шийдвэрийн сан» хэсгээс татна.", table(d.archive, [
    {h: "Дугаар", f: a => `<b>${nw(a.number)}</b><div class="small mut">${esc(a.date)}</div>`},
    {h: "Нийлүүлэгч", f: a => `${esc(a.supplier)}<div class="small mut">${esc(a.unit)}</div>`},
    {h: "Нөхцөл", f: a => `<span class="small">${esc(a.condition || "")}</span>${a.judgement ? `<div class="small mut">ХА үнэлгээтэй</div>` : ""}`},
    {h: "Гарын үсэг", n: 1, f: a => a.signers},
    {h: "Бүрэн бүтэн", f: a => a.changed ? `<span class="pill red">өөрчлөгдсөн</span>` : `<span class="pill green">зөв</span>`},
    {h: "Дүн", n: 1, f: a => money(a.amount_incl_vat)}], "Архив хоосон"), "wide");
  put(app, "Шийдвэрийн сан: сүүлийн хэргүүд", "Үр дүнгээс үл хамааран бүх хэрэг, буцаасан шалтгаантай", table(d.recent, [
    {h: "Огноо", f: r => nw(r.date)},
    {h: "Нийлүүлэгч", f: r => `${esc(r.supplier)}<div class="small mut">${esc(r.unit)}</div>`},
    {h: "Нөхцөл", f: r => `<span class="small">${esc(r.condition || "—")}</span>${r.confidence ? `<div class="small mut">итгэл ${esc(CONF[r.confidence] || r.confidence)}</div>` : ""}`},
    {h: "Үр дүн", f: r => `<span class="pill ${ST_CLS[r.status] || ""}">${esc(r.status_label)}</span>${r.reason ? `<div class="small mut">${esc(r.reason)}</div>` : ""}`},
    {h: "Архив", f: r => nw(r.archive_number || "")},
    {h: "Дүн", n: 1, f: r => money(r.amount)}], "Сан хоосон"), "wide");
})();
