// Runs the C simulator (WebAssembly) and the trained network. No page code here, so Node can test it.

const floats = (text) => new Float32Array(Uint8Array.from(atob(text), (c) => c.charCodeAt(0)).buffer);

export function readModel(json) {
  return {
    ...json,
    layers: json.layers.map((l) => ({ ...l, w: floats(l.w), b: floats(l.b) })),
    head: { w: floats(json.head.w), b: floats(json.head.b) },
  };
}

// module: compiled sim.wasm. settings: the same names as sim.c. Returns {signal name: Float32Array}.
export async function simulate(module, model, settings) {
  const sim = (await WebAssembly.instantiate(module, {})).exports; // a new instance, because the controller keeps state
  sim._initialize();
  const index = {};
  for (let k = 0, p; (p = sim.param_name(k)); k++) {
    const bytes = new Uint8Array(sim.memory.buffer, p);
    index[new TextDecoder().decode(bytes.subarray(0, bytes.indexOf(0)))] = k;
  }
  const all = { protection: 1, t_rec: model.t0, t_end: 0.7, rec_step: 50, ...settings };
  for (const [name, value] of Object.entries(all)) {
    if (!(name in index) || !Number.isFinite(value)) throw new Error(`bad setting ${name}=${value}`);
    sim.param_set(index[name], value);
  }
  const n = sim.run();
  if (n <= 0) throw new Error("the simulation diverged");
  const width = model.signals.length;
  const raw = new Float32Array(sim.memory.buffer, sim.records_ptr(), n * width);
  return Object.fromEntries(model.signals.map((s, k) => [s, Float32Array.from({ length: n }, (_, i) => raw[i * width + k])]));
}

// Same scaling as dataset.py
function channels(d) {
  const clip = (v) => Math.max(-8, Math.min(8, v));
  const make = (f) => Float32Array.from(d.t, (_, i) => clip(f(i)));
  const gap = (i) => 2 * d.m_vup[i] - d.m_vdc[i];
  return [
    make((i) => d.m_vab[i] / 540), make((i) => d.m_vbc[i] / 540), make((i) => d.m_ia[i] / 10), make((i) => d.m_ib[i] / 10),
    make((i) => (d.m_vdc[i] - 700) / 20), make((i) => gap(i) / 50), make((i) => gap(i) / 2),
  ];
}

// Convolution (batch norm already folded in) + ReLU
function layer(x, { outputs, size, stride, w, b }) {
  const pad = size >> 1, n = x[0].length, len = Math.floor((n + 2 * pad - size) / stride) + 1;
  return Array.from({ length: outputs }, (_, o) => Float32Array.from({ length: len }, (_, j) => {
    let sum = b[o];
    for (let c = 0; c < x.length; c++)
      for (let k = 0; k < size; k++) {
        const i = j * stride + k - pad;
        if (i >= 0 && i < n) sum += x[c][i] * w[(o * x.length + c) * size + k];
      }
    return Math.max(0, sum);
  }));
}

function classify(model, x) {
  for (const l of model.layers) x = layer(x, l);
  const h = [...x.map((c) => c.reduce((a, v) => a + v, 0) / c.length), ...x.map((c) => Math.max(...c))];
  const score = model.faults.map((_, o) => h.reduce((a, v, k) => a + v * model.head.w[o * h.length + k], model.head.b[o]));
  const top = Math.max(...score), e = score.map((s) => Math.exp(s - top)), total = e.reduce((a, v) => a + v, 0);
  return e.map((v) => v / total);
}

// The network looks at the last 80 ms (model.window) every 5 ms. An alarm needs the same sure answer three times in a row.
export function diagnose(model, d) {
  const x = channels(d), steps = [];
  let run = 0, last = 0, alarm = null;
  for (let end = model.window; end <= d.t.length; end += model.stride) {
    const p = classify(model, x.map((c) => c.subarray(end - model.window, end)));
    const best = p.indexOf(Math.max(...p)), named = p[best] >= model.limit ? best : 0;
    const t = d.t[0] + (end - 1) * model.dt;
    run = named && named === last ? run + 1 : named ? 1 : 0;
    last = named;
    steps.push({ t, p });
    if (!alarm && run === model.agree) alarm = { fault: named, t };
  }
  const k = d.code.findIndex((c) => c > 0);
  return { steps, alarm, rule: k < 0 ? null : { code: d.code[k], t: d.t[k] } };
}

// Same as order() and opinion(p, "surest") in repair.py: the best chance per minute goes first
export function repairOrder(model, steps) {
  const sure = (s) => Math.max(...s.p.slice(1));
  const { p } = steps.reduce((a, s) => (sure(s) > sure(a) ? s : a));
  const faults = p.length - 1, total = Math.max(p.slice(1).reduce((a, v) => a + v, 0), 1e-12);
  return model.checks
    .map(([name, minutes, shows, what], index) => {
      const chance = shows.reduce((a, f) => a + (p[model.faults.indexOf(f)] / total) * (1 - model.doubt) + model.doubt / faults, 0);
      return { index, name, minutes, what, chance };
    })
    .sort((a, b) => b.chance / b.minutes - a.chance / a.minutes);
}
