<script>
const $ = (id) => document.getElementById(id);
const api = () => window.pywebview.api;
const KEY_SITE = "https://aistudio.google.com";
let D = null;            // settings from Python

window.settings = {
  async open(reason) {
    try {
      D = await api().get_settings();
      $("err").textContent = $("wErr").textContent = "";
      fill();
      const missing = !!reason && reason.startsWith("missing_key:");
      $("welcome").hidden = !missing;
      if (missing) setTimeout(() => $("wKey").focus(), 150);
    } finally {
      api().reveal();   // shown only once filled in
    }
  },
};

// ---------- tabs ----------
function tab(name) {
  document.querySelectorAll("#nav button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
  document.querySelectorAll("#content section").forEach((s) => (s.hidden = s.dataset.tab !== name));
}
document.querySelectorAll("#nav button").forEach((b) => (b.onclick = () => tab(b.dataset.tab)));

// ---------- fill the form ----------
function seg(id, value) {
  document.querySelectorAll(`#${id} button`).forEach((b) => b.classList.toggle("on", b.dataset.v === value));
}
function segValue(id) { const on = document.querySelector(`#${id} button.on`); return on ? on.dataset.v : null; }
["confirmSeg", "captureSeg"].forEach((id) =>
  document.querySelectorAll(`#${id} button`).forEach((b) => (b.onclick = () => seg(id, b.dataset.v))));

function fill() {
  seg("confirmSeg", D.confirm);
  seg("captureSeg", D.hide_from_capture === false ? "show" : "hide");
  $("wAllow").checked = D.confirm === "never";
  $("talkSel").value = D.talk === "hands_free" ? "hands_free:" : "hold:" + (D.hold_keys || "ctrl+alt");
  const mic = $("micSel");
  mic.replaceChildren(new Option("Windows default", ""));
  const mics = [...(D.mics || [])];
  if (D.input_device && !mics.includes(D.input_device)) mics.push(D.input_device);   // unplugged right now
  mics.forEach((n) => mic.add(new Option(n, n)));
  mic.value = D.input_device || "";
  $("key").value = "";
  $("key").placeholder = D.key_hint ? "Paste a new key to replace it" : "Paste key";
  $("keyStatus").textContent = D.key_hint ? "Saved " + D.key_hint : "Not set";
  $("keyStatus").classList.toggle("set", !!D.key_hint);
}
["keyLink", "wLink"].forEach((id) => ($(id).onclick = (e) => { e.preventDefault(); api().open_url(KEY_SITE); }));

// ---------- save ----------
$("save").onclick = async () => {
  const [talk, keys] = $("talkSel").value.split(":");
  const res = await api().save_settings({
    confirm: segValue("confirmSeg"),
    hide_from_capture: segValue("captureSeg") !== "show",
    talk, hold_keys: keys || D.hold_keys,
    input_device: $("micSel").value,
    key: $("key").value.trim(),
  });
  if (res && res.error) { $("err").textContent = res.error; if (res.tab) tab(res.tab); return; }
  api().close_settings();
};
$("cancel").onclick = $("x").onclick = () => api().close_settings();
document.addEventListener("keydown", (e) => { if (e.key === "Escape") api().close_settings(); });

// ---------- welcome: just the key ----------
$("wGo").onclick = async () => {
  const key = $("wKey").value.trim();
  if (!key) { $("wErr").textContent = "Paste your key first."; return; }
  const res = await api().save_settings({ key, confirm: $("wAllow").checked ? "never" : D.confirm });
  if (res && res.error) { $("wErr").textContent = res.error; return; }
  $("wKey").value = "";
  api().close_settings();
};
$("wKey").addEventListener("keydown", (e) => { if (e.key === "Enter") $("wGo").onclick(); });

// Tell Python once the page has really been drawn (two frames), or after a moment regardless.
window.addEventListener("pywebviewready", () => {
  let told = false;
  const drawn = () => { if (!told) { told = true; api().settings_drawn(); } };
  requestAnimationFrame(() => requestAnimationFrame(drawn));
  setTimeout(drawn, 3000);
});
</script>
