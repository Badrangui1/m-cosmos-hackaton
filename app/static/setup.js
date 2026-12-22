"use strict";
const $ = s => document.querySelector(s);
const form = $("#f");
const esc = v => String(v).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const show = (cls, html) => $("#out").innerHTML = `<div class="card al ${cls}">${html}</div>`;

async function api(path, body) {
  const res = await fetch("/api/setup" + path, body === undefined ? {} :
    {method: "POST", headers: {"X-Requested-With": "shha", "Content-Type": "application/json"}, body: JSON.stringify(body)});
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Оруулсан мэдээллээ шалгана уу");
  return data;
}
const fields = () => Object.fromEntries(new FormData(form));

async function run(button, job) {
  button.disabled = true; show("amber", "Түр хүлээнэ үү…");
  try { await job(); } catch (err) { show("red", esc(err.message)); }
  button.disabled = false;
}

function usersStep(tables) {
  show("green", `<b>${tables.length} хүснэгт бэлэн боллоо</b>${esc(tables.join(", "))}
    <p><button class="pri" type="button" id="demo">Туршилтын хэрэглэгч үүсгэх</button></p>`);
  $("#demo").onclick = e => run(e.target, async () => {
    const d = await api("/demo", {});
    form.hidden = true;
    show("green", `<b>Бэлэн боллоо. Нууц үгээ одоо хуулж аваарай, дахин харагдахгүй.</b>
      <p>Нууц үг: <code>${esc(d.password)}</code></p>
      <p>Нэвтрэх нэр: ajiltan, udirdlaga, ha, sanhuu, zahiral, admin</p><p><a href="/">Нэвтрэх хуудас руу орох</a></p>`);
  });
}

form.port.addEventListener("input", () => form.port.value = form.port.value.replace(/\D/g, ""));
$("#test").onclick = e => form.reportValidity() && run(e.target, async () => show("green", esc((await api("/test", fields())).message)));
// schema нэрэнд зөвхөн жижиг латин үсэг, тоо, _
form.schema_name.addEventListener("input", () => form.schema_name.value = form.schema_name.value.toLowerCase().replace(/[^a-z0-9_]/g, ""));
form.onsubmit = e => {
  e.preventDefault();
  run($("#create"), async () => {
    const d = await api("/create", fields());
    if (d.users) { form.hidden = true; return show("green", `Хүснэгтүүд бэлэн, хэрэглэгч бүртгэлтэй байна. <a href="/">Нэвтрэх</a>`); }
    usersStep(d.tables);
  });
};

(async () => {
  try {
    const s = await api("", undefined);
    if (s.locked) { form.hidden = true; return show("green", `Тохируулга хийгдсэн байна. <a href="/">Нэвтрэх</a>`); }
    for (const [k, v] of Object.entries(s.saved)) form.elements[k].value = v;
  } catch (err) { form.hidden = true; show("red", esc(err.message)); }
})();
