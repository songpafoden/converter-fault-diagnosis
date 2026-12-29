"""Does the browser version give the same answers as Python? Needs Node, dataset.py units and train.py first."""
import json, subprocess
import numpy as np
import torch
from cases import make_cases
from dataset import SETS, simulate
from sim import FAULTS, ROOT, build
from train import DEV, Net, first_alarm, predict

NODE = """
import { readFileSync } from "node:fs";
import { diagnose, readModel, simulate } from "./docs/core.js";
const model = readModel(JSON.parse(readFileSync("docs/model.json"))), module = new WebAssembly.Module(readFileSync("docs/sim.wasm"));
const out = [], start = Date.now();
for (const settings of JSON.parse(readFileSync("build/web_cases.json"))) {
  const r = diagnose(model, await simulate(module, model, settings));
  out.push([r.rule?.code ?? 0, r.alarm?.fault ?? 0, r.alarm?.t ?? 0, r.steps.map((s) => s.p)]);
}
console.log(JSON.stringify({ out, ms: (Date.now() - start) / out.length }));
"""

if __name__ == "__main__":
    exe = build()
    every = make_cases(*SETS["units"])
    pick = [k for k in range(len(every)) if k % 100 < 8]                    # 8 of each situation
    with np.load(ROOT / "build/units.npz") as f:
        x, code = f["x"][pick], f["code"][pick]
    # the native program must still give the stored data bit for bit
    assert all(np.array_equal(simulate(exe, every[k])[0], x[n]) for n, k in list(enumerate(pick))[::8]), "sim.c changed its results"
    saved = torch.load(ROOT / "build/net.pt")
    net = Net().to(DEV)
    net.load_state_dict(saved["net"])
    p, times = predict(net.eval(), {"x": torch.tensor(x, device=DEV)})
    fault, t = first_alarm(p, times, saved["limit"])

    (ROOT / "build/web_cases.json").write_text(json.dumps(
        [every[k][1] | {"fault": FAULTS.index(every[k][1]["fault"])} for k in pick], default=float))
    r = json.loads(subprocess.run(["node", "--input-type=module", "-e", NODE], cwd=ROOT, check=True, capture_output=True, text=True).stdout)
    web = r["out"]
    rules = np.mean([w[0] == c for w, c in zip(web, code)])
    names = np.mean([w[1] == c for w, c in zip(web, fault)])
    diff = np.abs(np.array([w[3] for w in web]) - p)
    print(f"{len(pick)} cases, {r['ms']:.0f} ms each in Node\nsame rule code  {rules:.1%}\nsame diagnosis  {names:.1%}")
    print(f"probability difference: median {np.median(diff):.1e}, largest {diff.max():.1e}")
    raise SystemExit(not (rules == 1 and names == 1))
