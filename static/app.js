const $ = s => document.querySelector(s), log = $("#log"), board = $("#board"), q = $("#q"), f = $("#f"), go = $("#go"), sel = $("#model"), hint = $("#hint"), hist = [];
const esc = s => String(s).replace(/[&<>]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;"}[c]));
const store = {get: k => { try { return localStorage.getItem(k) } catch { return null } }, set: (k, v) => { try { localStorage.setItem(k, v) } catch {} }};
const add = (c, t) => { const d = document.createElement("div"); d.className = "m " + c; d.textContent = t; log.append(d); log.scrollTop = log.scrollHeight; return d };

/* intro: plays once per session (add ?intro to the URL to replay) */
(async () => {
  const intro = $("#intro"), b = document.body, seen = store.get("seen");
  const done = () => { b.classList.replace("intro-on", "intro-done"); intro && intro.remove() };
  if ((seen && !location.search.includes("intro")) || matchMedia("(prefers-reduced-motion: reduce)").matches) return done();
  try { await document.fonts.ready } catch {}
  b.classList.add("play");
  let t = setTimeout(turn, 7800);
  function turn() {
    clearTimeout(t); if (intro.classList.contains("turning")) return;
    intro.classList.add("turning"); store.set("seen", "1");
    setTimeout(() => b.classList.replace("intro-on", "intro-done"), 600); setTimeout(() => intro.remove(), 1800);
  }
  intro.addEventListener("click", turn); $("#enter").addEventListener("click", turn); addEventListener("keydown", turn, {once: true});
})();

/* model picker */
let models = [];
async function loadModels() {
  try { models = await (await fetch("/api/models")).json() } catch { models = [] }
  sel.innerHTML = models.map(m => `<option value="${esc(m.id)}"${m.installed ? "" : " disabled"}>${esc(m.label)}${m.installed ? "" : " (not installed)"}</option>`).join("");
  const pick = models.find(m => m.id === store.get("model") && m.installed) || models.find(m => m.installed);
  if (pick) sel.value = pick.id;
  showHint();
}
function showHint() {
  const m = models.find(x => x.id === sel.value), miss = models.filter(x => !x.installed).map(x => "ollama pull " + x.id);
  hint.innerHTML = (m ? esc(m.note) : "No installed model found. Start Ollama, then run the command below.") +
    (miss.length ? `<details><summary>Get more free models</summary><code>${esc(miss.join("\n"))}</code></details>` : "");
}
sel.onchange = () => { store.set("model", sel.value); showHint() };
loadModels();

/* examples */
const EX = ["Plot 12 m x 20 m, street at the front. Two-storey family home, 10 m x 11 m footprint. Living, dining, kitchen on the ground floor; three bedrooms upstairs.",
  "Trapezoid plot with corners (0,0), (20,0), (16,14), (4,14) metres, street along the 12 m edge. Two-storey 3-bedroom house.",
  "Plot 15 m x 22 m. Single-storey 3-bedroom house, 12 m x 11 m footprint, kitchen with a back door to the garden."];
$("#chips").innerHTML = ["Two-storey house", "Trapezoid plot", "Single-storey + garden door"].map((t, i) => `<button type="button" data-i="${i}">${t}</button>`).join("");
$("#chips").onclick = e => { const i = e.target.dataset.i; if (i) { q.value = EX[i]; q.focus() } };

/* plan cards with floor tabs */
function card(title, fl) {
  const s = document.createElement("article"); s.className = "plan";
  s.innerHTML = '<div class="tabs"></div><div class="svg"></div><div class="bar"><b>' + esc(title) + '</b><span></span><button type="button">Download SVG</button></div><ul></ul>';
  const tabs = s.querySelector(".tabs"), svg = s.querySelector(".svg"), span = s.querySelector("span"), ul = s.querySelector("ul"); let cur, name;
  const pick = i => { cur = fl[i][1]; name = title + " " + fl[i][0]; svg.innerHTML = cur.svg;
    span.textContent = cur.issues.length ? cur.issues.length + " note(s)" : "All checks passed";
    ul.innerHTML = cur.issues.map(x => "<li>" + esc(x) + "</li>").join(""); [...tabs.children].forEach((b, k) => b.setAttribute("aria-pressed", k === i)) };
  if (fl.length > 1) fl.forEach(([n], i) => { const b = document.createElement("button"); b.type = "button"; b.className = "tab"; b.textContent = n; b.onclick = () => pick(i); tabs.append(b) });
  s.querySelector(".bar button").onclick = () => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([cur.svg], {type: "image/svg+xml"})); a.download = name.replace(/\s+/g, "_") + ".svg"; a.click() };
  pick(0); board.append(s);
}
function show(ds) {
  board.innerHTML = ""; const by = {};
  ds.forEach(d => { const m = d.title.match(/^(Option \w) - (.+)$/); if (!m) return card(d.title, [[d.title, d]]); (by[m[1]] = by[m[1]] || []).push([m[2], d]) });
  Object.entries(by).forEach(([k, fl]) => card(k, fl));
}

/* chat */
q.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); f.requestSubmit() } });
f.onsubmit = async e => {
  e.preventDefault(); const t = q.value.trim(); if (!t) return;
  if (!sel.value) return add("a err", "No installed model. Start Ollama and pull one (see the hint under the chat box).");
  q.value = ""; add("u", t); hist.push({role: "user", content: t}); go.disabled = true;
  const w = add("a busy hand", "Sketching");
  try {
    const r = await fetch("/api/chat", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({messages: hist, model: sel.value})});
    const j = await r.json(); if (!r.ok) throw new Error(j.detail || r.status);
    w.classList.remove("busy", "hand"); w.textContent = j.reply; hist.push({role: "assistant", content: j.reply});
    if (j.designs.length) show(j.designs);
  } catch (err) { w.classList.remove("busy", "hand"); w.classList.add("err"); w.textContent = "Something went wrong: " + err.message; hist.pop() }
  go.disabled = false;
};
