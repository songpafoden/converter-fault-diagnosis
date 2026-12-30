import { diagnose, readModel, repairOrder, simulate } from "./core.js";

const $ = (id) => document.getElementById(id);
const T_EVENT = 0.505, FROM = 0.49;

const WRONG = { label: "Sensor shows", unit: "% of the real value" };
const VOLT = { ...WRONG, min: 85, max: 115, value: 93 }, AMP = { ...WRONG, min: 60, max: 140, value: 70 };
const WORN = { label: "Capacity left", min: 30, max: 80, value: 45, unit: "%" };
const AB = { A: "a", B: "b", C: "c" };
const zero = (p) => ({ name: `Current sensor ${p} reads 0`, fault: `i${AB[p]}_zero`, chart: "currents",
  look: `Phase ${p} drops to 0 at once. The controller believes it, and pushes the real currents too high.` });
const gridZero = (p) => ({ name: `Grid voltage sensor ${p} reads 0`, fault: `v${p.toLowerCase()}_zero`, chart: "grid", look: `Grid voltage ${p} drops to 0, while the other one goes on as before.` });
const ampGain = (p) => ({ name: `Current sensor ${p} reads wrong`, fault: `i${AB[p]}_gain`, chart: "currents", amount: AMP,
  look: "The controller corrects what it sees, so the waves look almost normal. The clue is the small bends that the gray lines do not have." });
const open = (p) => ({ name: `Switch ${p} never turns on`, fault: `s${AB[p]}_open`, chart: "currents", look: p === "C"
  ? "Phase C has no sensor. Phases A and B give it away: they get higher and bent." : `The current of phase ${p} stays flat near 0 for part of every cycle, where the switch should have helped.` });
const short = (p) => ({ name: `Switch ${p} never turns off`, fault: `s${AB[p]}_short`, chart: "currents", look: "The currents shoot up far above normal within a few milliseconds, because the switch no longer blocks." });
const worn = (p) => ({ name: `${p} capacitor is worn`, fault: p === "Upper" ? "cup_loss" : "clow_loss", chart: "caps", amount: WORN,
  look: "Almost nothing to see. This is why the network misses most worn capacitors, too." });

// fault: name in sim.py. amount: the slider for faults that have a size. chart: where the fault shows best.
const GROUPS = {
  "Current sensors": [zero("A"), zero("B"), ampGain("A"), ampGain("B")],
  "Voltage sensors": [gridZero("AB"), gridZero("BC"),
    { name: "Total voltage sensor reads wrong", fault: "vdc_gain", chart: "caps", amount: VOLT, look: "The lower capacitor is calculated as total minus upper. So a wrong total looks like a wrong lower capacitor." },
    { name: "Upper capacitor sensor reads wrong", fault: "vup_gain", chart: "caps", amount: VOLT, look: "The two capacitors seem to jump apart. A real capacitor cannot do that at once, a sensor can." }],
  "Switches": [open("A"), open("B"), open("C"), short("A"), short("B"), short("C")],
  "Capacitors": [worn("Upper"), worn("Lower")],
  "Nothing is broken": [
    { name: "Healthy", fault: "none", chart: "currents", look: "Nothing happens. The right answer is no alarm." },
    { name: "Load changes", fault: "none", load: true, chart: "currents", look: "The currents change, but nothing is broken. The right answer is no alarm." },
    { name: "Grid voltage drops 7 %", fault: "none", dip: true, chart: "grid", look: "The grid voltage falls a little, but nothing is broken. The right answer is no alarm." }],
};
const SITUATIONS = Object.values(GROUPS).flat();
const NAME = Object.fromEntries(SITUATIONS.map((s) => [s.fault, s.name]));
const CODES = ["", "Over-current", "Over-voltage", "Capacitor over-voltage", "Capacitor imbalance", "Current does not follow", "Grid voltage out of range"];

let module, model, unit = {}, seed = 1, ticket = 0, shown;
const now = () => SITUATIONS[$("situation").value];

function showSettings() {
  const { amount } = now();
  if (amount) $("amountOut").textContent = `${$("amount").value} ${amount.unit}`;
  $("loadOut").textContent = `${$("load").value} Ω`;
  $("gridOut").textContent = `${$("grid").value} %`;
  $("noiseOut").textContent = `${$("noise").value}×`;
}

function pickSituation() {
  const { amount, fault } = now();
  $("amountBox").hidden = !amount;
  $("keepBox").hidden = fault !== "ia_zero";                                  // the only fault with a calculated replacement
  if (amount) {
    Object.assign($("amount"), { min: amount.min, max: amount.max, value: amount.value });
    $("amountName").textContent = amount.label;
  }
}

// A sensor that is off by 1 % or less is as good as any other: nothing is broken
const isBroken = () => now().fault !== "none" && !(now().amount?.unit === WRONG.unit && Math.abs($("amount").value - 100) <= 1);
const keeping = () => now().fault === "ia_zero" && $("keep").checked;

function settings() {
  const s = now(), R = +$("load").value, noise = +$("noise").value;
  return {
    fault: model.faults.indexOf(s.fault), t_fault: T_EVENT, severity: s.amount ? $("amount").value / 100 : 0.5, tolerant: +keeping(), t_rule4: 0.1, // see check_startup.py
    t_rec: 0.41, // the first 80 ms are complete before the fault
    R, R_new: s.load ? (R > 300 ? 200 : 400) : 0, v_line: 3.8 * $("grid").value, v_new: s.dip ? 0.93 : 1,
    noise_i: 0.05 * noise, noise_v: 0.5 * noise, seed, ...unit,
  };
}

// Parts and sensors differ a little from one converter to the next. Same ranges as cases.py.
function newUnit() {
  seed++;
  unit = Object.fromEntries(Object.entries(model.spread).map(([k, v]) => [k, (k[0] === "o" ? 0 : 1) + v * (2 * Math.random() - 1)]));
}

const early = (r) => r.rule && r.rule.t < T_EVENT;
const ms = (t) => ((t - T_EVENT) * 1000).toFixed(1);
const after = (t) => (t < T_EVENT ? "before anything happened" : `after ${ms(t)} ms`);
const mark = (good, text) => `<span class="${good ? "ok" : "no"}">${good ? "✓" : "✗"} ${text}</span>`;

function verdict(r) {
  const s = now(), broken = isBroken(), named = r.alarm && model.faults[r.alarm.fault];
  const card = (title, body, extra = "") => `<div class="card ${extra}"><span class="muted">${title}</span>${body}</div>`;
  if (early(r)) {
    $("verdict").innerHTML = card("Six protection rules", `<strong>Code ${r.rule.code}: ${CODES[r.rule.code]}</strong>${mark(false, "Stopped during start-up")} <span class="muted">Nothing was broken yet. The two capacitors of this converter differ, so they did not charge evenly. Press “Try another converter”.</span>`);
    return;
  }
  const rule = r.rule
    ? `<strong>Code ${r.rule.code}: ${CODES[r.rule.code]}</strong>${mark(broken, broken ? "Stopped the converter" : "False alarm")} <span class="muted">${after(r.rule.t)}, but the code does not name the part</span>`
    : `<strong>No code</strong>${keeping() ? `${mark(true, "Keeps running")} <span class="muted">on a calculated current</span>` : mark(!broken, broken ? "Did not notice the fault" : "Right, nothing is broken")}`;
  const right = named === s.fault && r.alarm.t >= T_EVENT;
  const net = r.alarm
    ? `<strong>${NAME[named]}</strong>${mark(right, right ? "Right part" : broken ? "Wrong answer" : "False alarm")} <span class="muted">${after(r.alarm.t)}</span>`
    : `<strong>No alarm</strong>${mark(!broken, broken ? "Did not notice the fault" : "Right, nothing is broken")}${s.amount === WORN ? ' <span class="muted">A 20-second health check finds this one, see below</span>' : ""}`;
  $("verdict").innerHTML = card("What really happened", `<strong>${s.name}</strong>${broken || s.fault === "none" ? "" : '<span class="muted">by 1 % or less, which is normal. So nothing is broken</span>'}`, broken ? "truth" : "") + card("Protection says", rule) + card("Network says", net);
}

function parts(r) {
  const named = r?.alarm && !early(r) && model.faults[r.alarm.fault];
  for (const g of $("circuit").querySelectorAll(".spot")) {
    const list = g.dataset.faults.split(" "), broken = list.includes(now().fault);
    g.classList.toggle("broken", broken && isBroken());
    g.classList.toggle("named", list.includes(named));
    g.setAttribute("aria-pressed", broken);
    if (broken) { // on a phone the circuit is wider than the screen
      const box = $("circuit"), a = g.getBoundingClientRect(), b = box.getBoundingClientRect();
      box.scrollLeft += a.left + a.width / 2 - b.left - b.width / 2;
    }
  }
}

function repair(r) {
  $("repair").hidden = early(r) || !(r.rule || r.alarm);
  const rows = repairOrder(model, r.steps), show = rows.filter((c, k) => k === 0 || (k < 3 && c.chance >= 0.02));
  $("checks").innerHTML = show.map((c, k) => `<li><strong>${k + 1}. ${c.name}</strong><span>${Math.round(c.chance * 100)} % · ${c.minutes} min</span><p class="muted">${c.what}</p></li>`).join("");
}

const CHARTS = {
  currents: { title: "Phase currents (A)", unit: "A", series: (d) => [
    { name: "Phase A", y: keeping() ? d.m_ia.map((v, i) => (d.dead[i] ? d.i_calc[i] : v)) : d.m_ia }, { name: "Phase B", y: d.m_ib }] },
  caps: { title: "Capacitor voltages (V)", unit: "V", series: (d) => [
    { name: "Upper", y: d.m_vup }, { name: "Lower (total minus upper)", y: d.m_vdc.map((v, i) => v - d.m_vup[i]) }] },
  grid: { title: "Grid voltages (V)", unit: "V", series: (d) => [{ name: "A to B", y: d.m_vab }, { name: "B to C", y: d.m_vbc }] },
};
const COLORS = ["var(--s1)", "var(--s2)"];

function chart(box, d, series, ghosts, unit, events, to, stop) {
  const W = Math.max(300, box.clientWidth), H = 280, left = 46, right = 10, top = 62, bottom = 28;
  const a = d.t.findIndex((t) => t >= FROM), end = d.t.findIndex((t) => t > to), n = end < 0 ? d.t.length : end;
  let lo = Infinity, hi = -Infinity;
  for (const s of [...series, ...ghosts]) for (let i = a; i < n; i++) { lo = Math.min(lo, s.y[i]); hi = Math.max(hi, s.y[i]); }
  const pad = (hi - lo) * 0.05, step = [1, 2, 5, 10, 20, 50, 100, 200].find((v) => (hi - lo) / v <= 6) ?? 500;
  lo -= pad; hi += pad;
  const X = (t) => left + ((t - FROM) / (to - FROM)) * (W - left - right);
  const Y = (v) => H - bottom - ((v - lo) / (hi - lo)) * (H - top - bottom);
  let svg = stop ? `<rect x="${X(stop)}" y="${top}" width="${W - right - X(stop)}" height="${H - top - bottom}" fill="var(--line)" opacity=".45"/>` : "";
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) svg += `<line x1="${left}" x2="${W - right}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--line)"/><text x="${left - 7}" y="${Y(v) + 4}" text-anchor="end">${v}</text>`;
  const tick = [5, 10, 20, 50, 100].find((v) => ((to - FROM) * 1000) / v <= (W < 500 ? 5 : 10));
  for (let m = Math.ceil(((FROM - T_EVENT) * 1000) / tick) * tick; m <= (to - T_EVENT) * 1000 + 0.01; m += tick) {
    const x = X(T_EVENT + m / 1000);
    if (x < W - 20) svg += `<text x="${x}" y="${H - 8}" text-anchor="middle">${m} ms</text>`;
  }
  const line = (y, color, width) => {
    let path = "";
    for (let i = a; i < n; i++) path += `${path ? "L" : "M"}${X(d.t[i]).toFixed(1)} ${Y(y[i]).toFixed(1)}`;
    return `<path d="${path}" fill="none" stroke="${color}" stroke-width="${width}" stroke-linejoin="round"/>`;
  };
  for (const s of ghosts) svg += line(s.y, "var(--ghost)", 1.5);
  series.forEach((s, k) => (svg += line(s.y, COLORS[k], 2)));
  let labels = "";
  events.forEach((e, k) => {
    const x = X(Math.max(FROM, e.t)), y = 14 + 18 * k, flip = x + 6 + 7.4 * e.name.length > W;
    svg += `<line x1="${x}" x2="${x}" y1="${y - 10}" y2="${H - bottom}" stroke="${k ? "var(--mark)" : "var(--bad)"}" stroke-width="${k ? 1 : 2}" ${k ? 'stroke-dasharray="4 3"' : ""}/>`;
    labels += `<text class="event" x="${x + (flip ? -6 : 6)}" y="${y}" ${flip ? 'text-anchor="end"' : ""}>${e.name}</text>`;
  });
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Waveforms. ${events.map((e) => `${e.name} at ${ms(e.t)} ms`).join(", ")}">${svg}${labels}<line class="cursor" y1="${top}" y2="${H - bottom}" stroke="var(--muted)" visibility="hidden"/></svg><p class="tip muted">Point at the chart to read values.</p>`;
  const el = box.firstChild, cursor = el.querySelector(".cursor"), tip = box.lastChild;
  el.onpointermove = el.onpointerdown = (ev) => {
    const r = el.getBoundingClientRect(), t = FROM + (((ev.clientX - r.left) * W / r.width - left) / (W - left - right)) * (to - FROM);
    const i = Math.max(a, Math.min(n - 1, Math.round((t - d.t[0]) / model.dt)));
    cursor.setAttribute("x1", X(d.t[i])); cursor.setAttribute("x2", X(d.t[i])); cursor.setAttribute("visibility", "visible");
    tip.textContent = `${ms(d.t[i])} ms: ${series.map((s, k) => `${s.name} ${s.y[i].toFixed(1)} ${unit}${ghosts[k] ? ` (gray ${ghosts[k].y[i].toFixed(1)})` : ""}`).join(", ")}`;
  };
  el.onpointerleave = () => cursor.setAttribute("visibility", "hidden");
}

function draw() {
  const { d, r, healthy } = shown, s = now(), broken = isBroken();
  $("look").textContent = keeping() ? "The sensor of phase A is dead, but the blue line goes on: it is now the calculated current." : s.look;
  $("charts").hidden = $("look").parentElement.hidden = !!early(r);
  if (early(r)) return;
  const events = [{ name: broken ? "Fault" : s.load || s.dip ? "Change" : null, t: T_EVENT }, r.rule && { name: "Converter stops", t: r.rule.t }, r.alarm && { name: "Network answers", t: r.alarm.t }].filter((e) => e?.name);
  // zoom in on the moments that matter, not on the empty output after the stop
  const to = r.rule || r.alarm ? Math.min(0.7, Math.max(0.535, ...events.map((e) => e.t + 0.012))) : 0.6;
  const names = [s.chart, ...Object.keys(CHARTS).filter((k) => k !== s.chart)];
  $("charts").innerHTML = names.map((k) => `<section class="card"><h2>${CHARTS[k].title}</h2><div class="legend">${CHARTS[k].series(d).map((x, j) => `<span><i class="key" style="background:${COLORS[j]}"></i>${x.name}</span>`).join("")}</div><div class="chart"></div></section>`).join("");
  names.forEach((k, j) => chart($("charts").children[j].lastChild, d, CHARTS[k].series(d), broken && healthy ? CHARTS[k].series(healthy) : [], CHARTS[k].unit, events, to, r.rule?.t));
}

const paint = () => new Promise((r) => setTimeout(r, 60));
async function go() {
  showSettings();
  if (!model) return;
  const mine = ++ticket;
  parts();
  await paint(); // let the page show the new settings first
  if (mine !== ticket) return;
  try {
    // shortcut: blocks the page for about a third of a second per run, move to a Web Worker if it gets slower
    const all = settings(), d = await simulate(module, model, all);
    shown = { d, r: diagnose(model, d) };
    verdict(shown.r); parts(shown.r); repair(shown.r); draw();
    if (!all.fault) return;
    await paint();
    if (mine !== ticket) return;
    shown.healthy = await simulate(module, model, { ...all, fault: 0, tolerant: 0 });
    draw();
  } catch (e) { fail(e); }
}
const fail = (e) => { $("verdict").innerHTML = `<p class="card no"></p>`; $("verdict").firstChild.textContent = `This did not work: ${e.message}`; };

function choose(k) {
  $("situation").value = k;
  pickSituation();
  go();
}
function clickPart(g) {
  const list = g.dataset.faults.split(" "); // a second click on the same part picks its other fault
  const next = list[(list.indexOf(now().fault) + 1) % list.length];
  choose(SITUATIONS.findIndex((s) => s.fault === next));
}

let k = 0;
$("situation").innerHTML = Object.entries(GROUPS).map(([g, list]) => `<optgroup label="${g}">${list.map((s) => `<option value="${k++}">${s.name}</option>`).join("")}</optgroup>`).join("");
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
  const [json, bytes, circuit] = await Promise.all([get("model.json").then((r) => r.json()), get("sim.wasm").then((r) => r.arrayBuffer()), get("circuits/vienna-faults.svg").then((r) => r.text())]);
  $("circuit").innerHTML = circuit;
  const svg = $("circuit").firstChild;
  svg.removeAttribute("role");
  for (const g of svg.querySelectorAll(".spot")) {
    const box = g.querySelector("rect"), ring = box.cloneNode(), n = (k) => +box.getAttribute(k);
    ring.setAttribute("class", "ring");
    for (const [k, v] of Object.entries({ x: n("x") - 5, y: n("y") - 5, width: n("width") + 10, height: n("height") + 10, rx: 13 })) ring.setAttribute(k, v);
    g.append(ring);
    g.setAttribute("role", "button");
    g.setAttribute("tabindex", 0);
    g.setAttribute("aria-label", g.querySelector("title").textContent);
    g.addEventListener("click", () => clickPart(g));
    g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); clickPart(g); } });
  }
  module = await WebAssembly.compile(bytes);
  model = readModel(json);
  go();
} catch (e) { fail(e); }
