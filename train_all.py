"""Does more data help? Trains the same networks on 300 to 9,600 cases per situation, every fault of ALL_FAULTS.
Usage: [WINDOW=1600] [KEEP=3] train_all.py steps per_situation:width[:seed] ...     Results are added to build/hard/results.jsonl
KEEP: also train on so many blocks where the controller replaces a dead current sensor and keeps running"""
import json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import torch
from torch import nn
from cases import ALL_SITUATIONS, NORMAL
from dataset import DT, T0
from dataset_all import BLOCK, OUT
from score_rules import summarize
from sim import ALL_FAULTS
from train import DEV, W, Net, choose_limit, first_alarm, predict, score

KEEP = int(os.environ.get("KEEP", 0))
CLASS = np.array([0 if s in NORMAL else ALL_FAULTS.index(s) for s in ALL_SITUATIONS])
NAMES = [ALL_SITUATIONS[i] for i in range(len(ALL_SITUATIONS))]


def load(name):
    d = dict(np.load(OUT / f"{name}.npz"))
    d["keep"] = np.flatnonzero(~(d["t_code"] < d["t_fault"]))        # stopped during start-up: nothing to diagnose
    d["truth"], d["all"] = CLASS[d["situation"]], np.load(OUT / f"{name}.npy", mmap_mode="r")
    return d


def test_set(name):
    d = load(name)
    k = d["keep"]
    return {"x": torch.tensor(np.asarray(d["all"][k]), device=DEV), **{n: d[n][k] for n in ("truth", "situation", "code", "t_code", "t_fault")}}


class Batches:
    """Random windows out of the blocks on disk. Half of them end within 40 ms after the event."""
    def __init__(self, per_situation, seed, batch=512):
        self.r, self.batch, self.blocks, rows = np.random.default_rng(seed), batch, [], []
        for b in range(-(-per_situation // BLOCK)):
            d, left = load(f"train{b}"), per_situation - b * BLOCK
            k = d["keep"][d["keep"] % BLOCK < left]                  # cases are ordered by situation
            self.blocks.append(d)
            rows.append(np.stack([np.full(len(k), b), k], 1))
        for b in range(KEEP):
            self.blocks.append(load(f"keep{b}"))
            k = self.blocks[-1]["keep"]
            rows.append(np.stack([np.full(len(k), len(self.blocks) - 1), k], 1))
        self.rows = np.concatenate(rows)
        self.last = self.blocks[0]["all"].shape[2]

    def __call__(self, _):
        x, y = np.empty((self.batch, 7, W), np.float16), np.empty(self.batch, np.int64)
        pick, near = self.r.integers(len(self.rows), size=self.batch), self.r.random(self.batch) < 0.5
        end, offset = self.r.integers(W, self.last + 1, self.batch), self.r.integers(0, 800, self.batch)
        for i, (b, k) in enumerate(self.rows[pick]):
            d = self.blocks[b]
            at = int(np.ceil((d["t_fault"][k] - T0) / DT))
            e = min(max(at + offset[i], W), self.last) if near[i] else end[i]
            x[i] = d["all"][k, :, e - W:e]
            y[i] = d["truth"][k] if e > at else 0
            if 0 < e - at < 40 and y[i]:
                y[i] = -100                                          # less than 2 ms of fault: too early to judge
        return torch.from_numpy(x), torch.from_numpy(y)


def fit(batches, width, seed, steps):
    torch.manual_seed(seed)
    net = Net(len(ALL_FAULTS), width).to(DEV)
    opt = torch.optim.AdamW(net.parameters(), 3e-3, weight_decay=1e-3)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, 6e-3, steps)
    with ThreadPoolExecutor(1) as ex:                                # one thread: keeps the random order repeatable
        queue = [ex.submit(batches, 0) for _ in range(8)]
        for _ in range(steps):
            queue.append(ex.submit(batches, 0))
            x, y = queue.pop(0).result()
            loss = nn.functional.cross_entropy(net(x.to(DEV).float()), y.to(DEV), ignore_index=-100)
            opt.zero_grad(); loss.backward(); opt.step(); sched.step()
        for q in queue:
            q.cancel()
    return net.eval()


if __name__ == "__main__":
    steps, val, tests = int(sys.argv[1]), test_set("val"), {k: test_set(k) for k in ("test", "far", "keep_test")[:3 if KEEP else 2]}
    for k, d in tests.items():
        found, false, named, _ = summarize([NAMES[i] for i in d["situation"]], d["code"])
        print(f"rules {k:10s} detected {found:.1%}  false alarms {false:.1%} of the healthy  named {named:.1%}  ({len(d['code'])} cases)")
    for job in sys.argv[2:]:
        size, width, seed = ([int(v) for v in job.split(":")] + [0])[:3]
        start = time.time()
        batches = Batches(size, seed)
        net = fit(batches, width, seed, steps)
        limit = choose_limit(net, val, 1.0)
        out = {"per_situation": size, "cases": len(batches.rows), "width": width, "seed": seed, "steps": steps, "limit": limit, "window": W, "keep": KEEP,
               "params": sum(p.numel() for p in net.parameters()), "seconds": round(time.time() - start)}
        for k, d in {"val": val, **tests}.items():
            code, t = first_alarm(*predict(net, d), limit)
            found, false, named = score(d, code, t)
            out[k] = {"detected": found, "false": false, "named": named,
                      "right": {s: float((code[d["situation"] == i] == CLASS[i]).mean()) for i, s in enumerate(NAMES)}}
        torch.save({"net": net.state_dict(), "limit": limit, "width": width}, OUT / f"net_{size}_{width}_{seed}_{steps}_{W}{f'_keep{KEEP}' if KEEP else ''}.pt")
        with open(OUT / "results.jsonl", "a") as f:
            f.write(json.dumps(out, default=float) + "\n")
        u, v = out["test"], out["far"]
        print(f"{len(batches.rows):7d} cases, {out['params']:7d} numbers, window {W}, seed {seed}, {out['seconds']} s, limit {limit}: named {u['named']:.1%} / {v['named']:.1%}"
              f"  false {u['false']:.1%} / {v['false']:.1%}  worst " + ", ".join(f"{s} {x:.0%}" for s, x in sorted(u["right"].items(), key=lambda a: a[1])[:6]), flush=True)
