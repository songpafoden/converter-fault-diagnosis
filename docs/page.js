import { diagnose, readModel, simulate } from "./core.js";

const $ = (id) => document.getElementById(id);
const T_EVENT = 0.505, FROM = 0.48, TO = 0.7;

// fault: number used by sim.c (0 = healthy). amount: the slider for faults that have a size.
const SITUATIONS = [
  { name: "Current sensor A reads 0", fault: 1 },
  { name: "Grid voltage sensor reads 0", fault: 2 },
  { name: "Upper capacitor sensor reads wrong", fault: 3, amount: { label: "Sensor shows", min: 85, max: 115, value: 95, unit: "% of the real value" } },
  { name: "Switch A never turns on", fault: 4 },
  { name: "Switch A never turns off", fault: 5 },
  { name: "Upper capacitor is worn", fault: 6, amount: { label: "Capacity left", min: 40, max: 80, value: 45, unit: "%" } },
  { name: "Nothing (healthy)", fault: 0 },
  { name: "Load changes (healthy)", fault: 0, load: true },
  { name: "Grid voltage drops 10 % (healthy)", fault: 0, dip: true },
];
const PARTS = ["Healthy", ...SITUATIONS.slice(0, 6).map((s) => s.name)];
const CODES = ["", "Over-current", "Over-voltage", "Capacitor over-voltage", "Capacitor imbalance", "Current does not follow", "Grid voltage out of range"];

let module, model, unit = {}, seed = 1, ticket = 0;
const now = () => SITUATIONS[$("situation").value];

function showSettings() {
  const { amount } = now();
  if (amount) $("amountOut").textContent = `${$("amount").value} ${amount.unit}`;
  $("loadOut").textContent = `${$("load").value} Ω`;
  $("gridOut").textContent = `${$("grid").value} %`;
  $("noiseOut").textContent = `${$("noise").value}×`;
}

function pickSituation() {
  const { amount } = now();
  $("amountBox").hidden = !amount;
  if (amount) {
    Object.assign($("amount"), { min: amount.min, max: amount.max, value: amount.value });
    $("amountName").textContent = amount.label;
  }
}

function settings() {
  const s = now(), R = +$("load").value, noise = +$("noise").value;
  return {
    fault: s.fault, t_fault: T_EVENT, severity: s.amount ? $("amount").value / 100 : 0.5,
    R, R_new: s.load ? (R > 300 ? 200 : 400) : 0, v_line: 3.8 * $("grid").value, v_new: s.dip ? 0.9 : 1,
    noise_i: 0.05 * noise, noise_v: 0.5 * noise, seed, ...unit,
  };
}

// Parts and sensors differ a little from one converter to the next. Same ranges as cases.py.
function newUnit() {
  seed++;
  unit = Object.fromEntries(Object.entries(model.spread).map(([k, v]) => [k, (k[0] === "o" ? 0 : 1) + v * (2 * Math.random() - 1)]));
}

const after = (t) => (t < T_EVENT ? "before anything happened" : `after ${((t - T_EVENT) * 1000).toFixed(1)} ms`);
const mark = (good, text) => `<span class="${good ? "ok" : "no"}">${good ? "✓" : "✗"} ${text}</span>`;

function verdict(r) {
  const s = now(), broken = s.fault > 0;
  if (r.rule && r.rule.t < T_EVENT) {
    $("verdict").innerHTML = `<div class="card"><span class="muted">Six protection rules</span><strong>Code ${r.rule.code}: ${CODES[r.rule.code]}</strong>${mark(false, "Stopped during start-up")} <span class="muted">Nothing was broken yet. The two capacitors of this converter differ, so they did not charge evenly. Try another converter.</span></div>`;
    return;
  }
  const rule = r.rule
    ? `<strong>Code ${r.rule.code}: ${CODES[r.rule.code]}</strong>${mark(broken, broken ? "Stopped the converter" : "False alarm")} <span class="muted">${after(r.rule.t)}. The code does not name the part.</span>`
    : `<strong>No code</strong>${mark(!broken, broken ? "Missed the fault" : "Right, nothing is broken")}`;
  const right = r.alarm && r.alarm.fault === s.fault && r.alarm.t >= T_EVENT;
  const net = r.alarm
    ? `<strong>${PARTS[r.alarm.fault]}</strong>${mark(right, right ? "Right part" : broken ? "Wrong part" : "False alarm")} <span class="muted">${after(r.alarm.t)}</span>`
    : `<strong>No alarm</strong>${mark(!broken, broken ? "Missed the fault" : "Right, nothing is broken")}${s.fault === 6 ? ' <span class="muted">A 20-second health check finds this one, see below.</span>' : ""}`;
  $("verdict").innerHTML = [["What really happened", `<strong>${s.name}</strong><span class="muted">at ${T_EVENT * 1000} ms</span>`], ["Six protection rules", rule], ["Neural network", net]]
    .map(([title, body]) => `<div class="card"><span class="muted">${title}</span>${body}</div>`).join("");
}

function chart(box, d, series, unit, events) {
  const W = Math.max(320, box.clientWidth), H = 250, left = 40, right = 8, top = 54, bottom = 24;
  const a = d.t.findIndex((t) => t >= FROM), n = d.t.length;
  let lo = Infinity, hi = -Infinity;
  for (const s of series) for (let i = a; i < n; i++) { lo = Math.min(lo, s.y[i]); hi = Math.max(hi, s.y[i]); }
  const step = [1, 2, 5, 10, 20, 50, 100, 200].find((v) => (hi - lo) / v <= 5) ?? 500;
  lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
  const X = (t) => left + ((t - FROM) / (TO - FROM)) * (W - left - right);
  const Y = (v) => H - bottom - ((v - lo) / (hi - lo)) * (H - top - bottom);
  let svg = "";
  for (let v = lo; v <= hi; v += step) svg += `<line x1="${left}" x2="${W - right}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--line)"/><text x="${left - 6}" y="${Y(v) + 4}" text-anchor="end">${v}</text>`;
  for (let ms = 500; ms <= 700; ms += W < 500 ? 100 : 50) svg += `<text x="${X(ms / 1000)}" y="${H - 6}" text-anchor="${ms === 700 ? "end" : "middle"}">${ms} ms</text>`;
  for (const s of series) {
    let path = "";
    for (let i = a; i < n; i++) path += `${path ? "L" : "M"}${X(d.t[i]).toFixed(1)} ${Y(s.y[i]).toFixed(1)}`;
    svg += `<path d="${path}" fill="none" stroke="${s.color}" stroke-width="1.5" stroke-linejoin="round"/>`;
  }
  events.forEach((e, k) => {
    const x = X(Math.max(FROM, e.t)), y = 12 + 16 * k, flip = x > W * 0.6;
    svg += `<line x1="${x}" x2="${x}" y1="${y - 8}" y2="${H - bottom}" stroke="var(--mark)" ${k ? 'stroke-dasharray="4 3"' : ""}/><text class="event" x="${x + (flip ? -5 : 5)}" y="${y}" ${flip ? 'text-anchor="end"' : ""}>${e.name}</text>`;
  });
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Waveforms from ${FROM * 1000} to ${TO * 1000} ms. ${events.map((e) => `${e.name} at ${(e.t * 1000).toFixed(1)} ms`).join(", ")}">${svg}<line class="cursor" y1="${top}" y2="${H - bottom}" stroke="var(--muted)" visibility="hidden"/></svg><p class="tip muted">Point at the chart to read values.</p>`;
  const el = box.firstChild, cursor = el.querySelector(".cursor"), tip = box.lastChild;
  el.onpointermove = (ev) => {
    const r = el.getBoundingClientRect(), t = FROM + (((ev.clientX - r.left) * W / r.width - left) / (W - left - right)) * (TO - FROM);
    const i = Math.max(a, Math.min(n - 1, Math.round((t - d.t[0]) / model.dt)));
    cursor.setAttribute("x1", X(d.t[i])); cursor.setAttribute("x2", X(d.t[i])); cursor.setAttribute("visibility", "visible");
    tip.textContent = `${(d.t[i] * 1000).toFixed(1)} ms: ${series.map((s) => `${s.name} ${s.y[i].toFixed(1)} ${unit}`).join(", ")}`;
  };
  el.onpointerleave = () => cursor.setAttribute("visibility", "hidden");
}

let shown;
function draw() {
  const { d, r } = shown;
  const started = !(r.rule && r.rule.t < T_EVENT);
  const events = !started ? [] : [{ name: now().fault ? "Fault" : now().load || now().dip ? "Change" : null, t: T_EVENT }, r.rule && { name: "Rules stop the converter", t: r.rule.t }, r.alarm && { name: "Network names the part", t: r.alarm.t }].filter((e) => e?.name);
  chart($("currents"), d, [{ name: "A", y: d.m_ia, color: "var(--s1)" }, { name: "B", y: d.m_ib, color: "var(--s2)" }], "A", events);
  chart($("caps"), d, [{ name: "upper", y: d.m_vup, color: "var(--s1)" }, { name: "lower", y: d.m_vdc.map((v, i) => v - d.m_vup[i]), color: "var(--s2)" }], "V", events);
  $("sure").closest("section").hidden = !started;
  const at = r.alarm ? r.steps.find((s) => s.t >= r.alarm.t) : r.steps.at(-1);
  $("sureWhen").textContent = `At ${(at.t * 1000).toFixed(0)} ms, ${r.alarm ? "when it raised the alarm" : "the end of the run"}. It speaks up only when it is at least ${model.limit * 100} % sure three times in a row.`;
  $("sure").innerHTML = at.p.map((p, k) => `<tr><th scope="row">${PARTS[k]}</th><td><div class="bar" style="width:${p * 100}%"></div></td><td>${(p * 100).toFixed(p > 0.0005 && p < 0.9995 ? 1 : 0)} %</td></tr>`).join("");
}

async function go() {
  showSettings();
  if (!model) return;
  const mine = ++ticket;
  await new Promise((r) => setTimeout(r, 60)); // let the page paint the new settings first
  if (mine !== ticket) return;
  try {
    // shortcut: blocks the page for about a third of a second, move to a Web Worker if it gets slower
    const d = await simulate(module, model, settings());
    shown = { d, r: diagnose(model, d) };
    verdict(shown.r);
    draw();
  } catch (e) { fail(e); }
}
const fail = (e) => { $("verdict").innerHTML = `<p class="card no"></p>`; $("verdict").firstChild.textContent = `This did not work: ${e.message}`; };

$("situation").innerHTML = SITUATIONS.map((s, k) => `<option value="${k}">${s.name}</option>`).join("");
$("situation").addEventListener("change", pickSituation);
$("form").addEventListener("input", showSettings);
$("form").addEventListener("change", go);
$("form").addEventListener("submit", (e) => { e.preventDefault(); if (model) newUnit(); go(); });
let width = innerWidth;
addEventListener("resize", () => { if (shown && innerWidth !== width) { width = innerWidth; draw(); } });
pickSituation();
showSettings();

const get = async (f) => { const r = await fetch(f); if (!r.ok) throw new Error(`${f} is missing (${r.status})`); return r; };
try {
  const [json, bytes] = await Promise.all([get("model.json").then((r) => r.json()), get("sim.wasm").then((r) => r.arrayBuffer())]);
  module = await WebAssembly.compile(bytes);
  model = readModel(json);
  go();
} catch (e) { fail(e); }
