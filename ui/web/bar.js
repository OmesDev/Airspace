<script>
const $ = (id) => document.getElementById(id);
const api = () => window.pywebview.api;
const S = { asking: null, log: [], panel: false, typing: false };

// ---------- events from Python ----------
window.app = {
  onEvent(ev) {
    if (ev.type === "say") say(ev.text, ev.kind);
    else if (ev.type === "ask") S.asking = { choices: ev.choices };
    else if (ev.type === "answered") S.asking = null;
    else if (ev.type === "open") ev.what === "type" ? startTyping() : openMenu();
  },
};

// Python makes the window whatever size this needs, under the flower.
function fit() {
  if (!S.panel && !S.typing) return;
  api().resize(Math.ceil($("wrap").getBoundingClientRect().height));
}

function close() {
  S.panel = S.typing = false;
  input.value = "";
  api().close();
}

// Everything said is kept for the transcript.
function say(text, kind) {
  S.log.push({ text, kind });
  if (S.log.length > 200) S.log.shift();
  if (S.panel) addMessage(text, kind, true);
}

// ---------- typing ----------
const input = $("input");
function startTyping() {
  S.panel = false;
  S.typing = true;
  $("panel").hidden = true;
  $("line").hidden = false;
  input.placeholder = S.asking && !S.asking.choices ? "Type your answer…" : "Type a request…";
  fit();
  input.focus();
  setTimeout(() => input.focus(), 60);
}
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter") send();
  if (e.key === "Escape") close();
});

function send() {
  const text = input.value.trim();
  close();
  if (!text) return;
  if (S.asking && !S.asking.choices) { S.asking = null; return api().answer(text); }
  api().submit(text);
}

// ---------- buttons ----------
$("gear").onclick = () => { close(); api().open_settings(); };
$("close").onclick = () => api().quit();

// ---------- panel ----------
function openMenu() {
  S.typing = false;
  S.panel = true;
  $("line").hidden = true;
  $("panel").hidden = false;
  $("messages").innerHTML = "";
  if (!S.log.length) {
    $("messages").innerHTML = '<div class="empty">Nothing yet. What you say and what it does shows up here.</div>';
  }
  S.log.forEach((m) => addMessage(m.text, m.kind, false));
  fit();
  const box = $("messages");
  box.scrollTop = box.scrollHeight;
}

function addMessage(text, kind, scroll) {
  const box = $("messages");
  const empty = box.querySelector(".empty");
  if (empty) empty.remove();
  const div = document.createElement("div");
  div.className = "msg " + (kind || "info");
  div.textContent = text;
  box.appendChild(div);
  if (scroll) { box.scrollTop = box.scrollHeight; fit(); }
}

document.addEventListener("keydown", (e) => { if (e.key === "Escape" && S.panel) close(); });

// Clicking anywhere else puts it away (half-typed words are kept for next time).
window.addEventListener("blur", () => {
  if (S.panel || S.typing) api().blurred();
});

window.addEventListener("pywebviewready", () => { api().ready(); });
</script>
