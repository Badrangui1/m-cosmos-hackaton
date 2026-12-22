"use strict";
/* Шууд худалдан авалт: тоон үзүүлэлт. Өгөгдөл серверт эрхээр шүүгдэнэ:
   proc/fin/admin бүгдийг, бусад нь өөрийн үүсгэсэн, удирдсан, оролцсон хүсэлтийг харна. */
const STAGE_CLS = {draft: "mut", manager: "blue", proc1: "blue", finance: "blue", proc2: "blue", approver: "vio", done: "", returned: "amb", cancelled: "red"};

(async () => {
  let me, d;
  try { me = await frame("direct"); d = await api("/api/dash/direct"); } catch (e) { return fail(e); }
  const app = $("#app"); app.innerHTML = "";
  const k = d.kpi;
  const scope = document.createElement("div"); scope.className = "row sp";
  scope.innerHTML = `<span class="chip acc">Хамрах хүрээ: ${esc(d.scope)}</span><a class="btn" href="/#new-direct">+ Шинэ хүсэлт</a>`;
  app.append(scope);
  app.append(kpis([
    {label: "Таны шийдвэр хүлээж буй", value: num(k.mine), cls: k.mine ? "hot" : "", note: "одоо таны ээлж"},
    {label: "Нийт хүсэлт", value: num(k.total), note: `${mln(k.amount)} ₮ (цуцалснаас бусад)`},
    {label: "Явцад", value: num(k.in_progress), note: "удирдлага → ХА → санхүү → батлагч"},
    {label: "Батлагдсан", value: num(k.done), note: `${mln(k.done_amount)} ₮`},
    {label: "Засварт буцсан", value: num(k.returned), cls: k.returned ? "warn" : ""},
    {label: "Дундаж хугацаа", value: k.avg_days == null ? "—" : k.avg_days + " хоног", note: "илгээснээс батлах хүртэл"},
    {label: "Улаан анхааруулгатай", value: pct(k.red_share), cls: k.red_share > 30 ? "bad" : "", note: "ХА хяналтад орсон хүсэлтээс"},
  ]));

  if (d.queue.length) {
    app.append(section(1, "Таны ээлж"));
    put(app, "Шийдвэр хүлээж буй хүсэлтүүд", "Нээгээд батлах, буцаах эсвэл цуцлана", table(d.queue, [
      {h: "Дугаар", f: r => `<a href="/#r-${r.id}">${esc(r.no)}</a>`},
      {h: "Зориулалт", f: r => `${esc(r.purpose)}<div class="small mut">${esc(r.supplier)} · ${esc(r.requester)}</div>`},
      {h: "Шат", f: r => `<span class="pill">${esc(r.stage_label)}</span>`},
      {h: "Хүлээсэн", n: 1, f: r => r.age_days + " хоног"},
      {h: "Дүн", n: 1, f: r => money(r.total)}]), "wide");
  }

  app.append(section(d.queue.length ? 2 : 1, "Урсгал"));
  let g = grid(app);
  const flow = d.stages.filter(s => s.count);
  const bar = document.createElement("div"); bar.className = "stack";
  const total = flow.reduce((s, x) => s + x.count, 0) || 1;
  for (const s of flow) { const sp = document.createElement("span"); sp.className = "f " + STAGE_CLS[s.stage]; sp.style.width = (100 * s.count / total) + "%"; sp.title = `${s.label}: ${s.count}`; bar.append(sp); }
  put(g, "Шат бүрийн хүсэлт", "Тоо ба дүн", [bar, hbars(d.stages.map(s => ({label: s.label, value: s.count, cls: STAGE_CLS[s.stage]})), num, "Хүсэлт алга")]);
  const span = d.months.length ? `${d.months[0].month.replace("-", ".")} – ${d.months[d.months.length - 1].month.replace("-", ".")}` : "";
  put(g, "Сар бүрийн хүсэлт", `Сүүлийн 12 сар (${span}), цуцалснаас бусад`, columns(d.months.map(m => ({x: String(Number(m.month.slice(5))), value: m.count}))));
  put(g, "Хамгийн удаж буй", "Явцад байгаа, сүүлд хөдөлснөөс хойш", table(d.oldest, [
    {h: "Дугаар", f: r => `<a href="/#r-${r.id}">${esc(r.no)}</a>`},
    {h: "Шат", f: r => esc(r.stage_label)}, {h: "Хоног", n: 1, f: r => r.age_days > 3 ? `<span class="pill amber">${r.age_days}</span>` : r.age_days}],
    "Явцад хүсэлт алга"));

  app.append(section(d.queue.length ? 3 : 2, "Журмын хяналт"));
  g = grid(app, "two");
  put(g, "Түгээмэл анхааруулга", "ХА хяналтын (proc1) үеийн журмын шалгалт, хүсэлтийн тоогоор", hbars(d.alerts.map(a => ({...a, cls: /хэтэрсэн|дууссан|хавсаргаагүй|гэрээтэй|зөрчил|давхард/i.test(a.label) ? "red" : "amb"})), num, "Анхааруулга бүртгэгдээгүй"));
  put(g, "Буцаалт шатаар", "Аль шатанд засварт буцаасан бэ", hbars(d.returns.map(r => ({...r, cls: "amb"})), num, "Буцаалт алга"));
  put(g, "Нийлүүлэгч", `Дүнгээр эхний 8 · шууд аргын босго ${mln(d.limit)} ₮`, hbars(d.suppliers, v => mln(v)));
  put(g, "Нэгж", "Хүсэлтийн тоогоор", hbars(d.departments));

  put(app, "Сүүлийн хүсэлтүүд", "", table(d.recent, [
    {h: "Дугаар", f: r => `<a href="/#r-${r.id}">${esc(r.no)}</a>`},
    {h: "Нэгж", f: r => `${esc(r.department)}<div class="small mut">${esc(r.purpose)}</div>`},
    {h: "Нийлүүлэгч", f: r => esc(r.supplier)},
    {h: "Санал хүчинтэй", f: r => r.valid_until ? nw(r.valid_until) : `<span class="mut">—</span>`},
    {h: "Шат", f: r => `<span class="pill ${r.stage === "done" ? "green" : r.stage === "returned" ? "amber" : r.stage === "cancelled" ? "red" : ""}">${esc(r.stage_label)}</span>`},
    {h: "Дүн", n: 1, f: r => money(r.total)}], "Хүсэлт алга"), "wide");
})();
