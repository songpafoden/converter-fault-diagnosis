"""Does the browser version give the same answers as Python? Needs Node, dataset_all.py and export_web.py first."""
import json, subprocess
import numpy as np
import torch
from cases import make_hard_cases
from dataset import simulate
from dataset_all import OUT, SETS
from export_web import FILE
from repair import opinion, order
from sim import ALL_FAULTS, ROOT, build
from train import DEV, Net, first_alarm, predict

NODE = """
import { readFileSync } from "node:fs";
import { diagnose, readModel, repairOrder, simulate } from "./docs/core.js";
const model = readModel(JSON.parse(readFileSync("docs/model.json"))), module = new WebAssembly.Module(readFileSync("docs/sim.wasm"));
const out = [], start = Date.now();
for (const settings of JSON.parse(readFileSync("build/web_cases.json"))) {
  const r = diagnose(model, await simulate(module, model, settings));
  out.push([r.rule?.code ?? 0, r.alarm?.fault ?? 0, r.steps.map((s) => s.p), repairOrder(model, r.steps).map((c) => c.index)]);
}
console.log(JSON.stringify({ out, ms: (Date.now() - start) / out.length }));
"""

if __name__ == "__main__":
    exe = build()
    n, seed, far = SETS["test"]
    every = make_hard_cases(n, seed, far)
    pick = [k for k in range(len(every)) if k % n < 4]                      # 4 of each situation
    x, code = np.load(OUT / "test.npy", mmap_mode="r")[pick], np.load(OUT / "test.npz")["code"][pick]
    # the native program must still give the stored data bit for bit
    assert all(np.array_equal(simulate(exe, every[k])[0], x[i]) for i, k in list(enumerate(pick))[::4]), "sim.c changed its results"
    saved = torch.load(FILE, map_location=DEV)
    net = Net(len(ALL_FAULTS), saved["width"]).to(DEV)
    net.load_state_dict(saved["net"])
    p, times = predict(net.eval(), {"x": torch.tensor(x, device=DEV)})
    fault, t = first_alarm(p, times, saved["limit"])
    steps = order(opinion(p, "surest"))[0]

    (ROOT / "build/web_cases.json").write_text(json.dumps(
        [every[k][1] | {"fault": ALL_FAULTS.index(every[k][1]["fault"])} for k in pick], default=float))
    r = json.loads(subprocess.run(["node", "--input-type=module", "-e", NODE], cwd=ROOT, check=True, capture_output=True, text=True).stdout)
    web = r["out"]
    rules = np.mean([w[0] == c for w, c in zip(web, code)])
    names = np.mean([w[1] == c for w, c in zip(web, fault)])
    first = np.mean([w[3][0] == s[0] for w, s in zip(web, steps)])
    diff = np.abs(np.array([w[2] for w in web]) - p)
    print(f"{len(pick)} cases, {r['ms']:.0f} ms each in Node\nsame rule code    {rules:.1%}\nsame diagnosis    {names:.1%}\nsame first check  {first:.1%}")
    print(f"probability difference: median {np.median(diff):.1e}, largest {diff.max():.1e}")
    raise SystemExit(not (rules == names == first == 1))
