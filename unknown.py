"""Does the diagnosis admit that it does not know a fault? Tested with seven faults that were never trained.
The network always names one of its 16 faults. So a second look compares the waves with training cases of the named fault:
when even the closest ones look different, the answer is "unknown".
Usage: unknown.py [seed]     First run of a seed simulates 700 cases (about 40 s)"""
import os, sys
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import torch
from cases import make_new_cases
from dataset import DT, T0, simulate
from dataset_all import OUT
from repair import CHECKS, guide, opinion, order
from sim import ALL_FAULTS, NEW_FAULTS, build
from train import DEV, W, Net, predict, windows
from train_all import load, test_set

# Which check would show the new fault. None = no check of the list does
PART = {"ia_stuck": ["Current sensor A"], "ia_offset": ["Current sensor A"], "ia_loose": ["Current sensor A"], "up_leak": ["Capacitors"],
        "la_short": [], "fuse_c": [], "two_faults": ["Current sensor A", "Switch B"]}
KNOWN = 0.98            # share of the known validation faults that must stay "known"
AFTER = (0.0, 0.005)    # look until the converter stopped, and 5 ms longer. Later the waves are only a dying output


def new_cases(seed, n=100):
    file = OUT / f"new_{seed}.npz"
    if not file.exists():
        exe, cases = build("unknown"), make_new_cases(n, seed)
        with ThreadPoolExecutor(max(1, os.cpu_count() - 4)) as ex:
            x, code, t = zip(*ex.map(lambda c: simulate(exe, c), cases))
        np.savez(file, x=np.stack(x), code=code, t_code=t, t_fault=[c[1]["t_fault"] for c in cases],
                 situation=[NEW_FAULTS.index(c[0]) for c in cases])
    d = dict(np.load(file))
    keep = ~(d["t_code"] < d["t_fault"])
    return {k: torch.tensor(v[keep], device=DEV) if k == "x" else v[keep] for k, v in d.items()}


def broken(d):
    keep = d["truth"] > 0
    return {k: v[torch.tensor(keep, device=DEV)] if k == "x" else v[keep] for k, v in d.items() if k not in ("keep", "all")}


def last_window(d, after):
    """The 40 ms before the stop, or the end of the recording when nothing stopped it."""
    last = d["x"].shape[2]
    end = np.where(d["code"] > 0, np.nan_to_num((d["t_code"] + after - T0) / DT), last).astype(int).clip(W, last)
    return windows(d["x"], torch.arange(len(end), device=DEV), torch.tensor(end, device=DEV)).float()


def waves(x):
    """Plain numbers about the waves: size, share of time without current, power, steepness. The network may ignore these."""
    i, v = torch.stack([x[:, 2], x[:, 3], -x[:, 2] - x[:, 3]], 1), torch.stack([x[:, 0], x[:, 1]], 1)
    x, out = torch.cat([x, i[:, 2:], v.sum(1, keepdim=True)], 1), []
    for n in (100, 400, W):                                                       # last 5, 20 and 40 ms
        a, slope = x[:, :, -n:], x[:, :, -n:].diff(dim=2).abs()
        out += [a.mean(2), a.std(2), a.abs().amax(2), (i[:, :, -n:].abs() < 0.03).float().mean(2),
                (i[:, :, None, -n:] * v[:, None, :, -n:]).mean(3).flatten(1), slope.mean(2), slope.amax(2)]
    return torch.cat(out, 1)


def features(net, x):
    h = torch.cat([net.body(q) for q in x.split(2000)])
    return torch.cat([h.mean(2), h.amax(2)], 1)


class Memory:
    """Training cases of every fault. distance() = how far the third closest case of the named fault is away."""
    def __init__(self, x, fault):
        self.mean, self.std, self.fault = x.mean(0), x.std(0) + 1e-3, fault
        z = self.scale(x)
        inside = z - torch.stack([z[fault == f].mean(0) if (fault == f).any() else z[0] for f in range(len(ALL_FAULTS))])[fault]
        size, turn = torch.linalg.eigh(inside.T @ inside / len(z))
        self.turn = turn / torch.sqrt(size + 0.02)                                # directions that vary little inside a fault count more
        self.cases = z @ self.turn

    def scale(self, x):
        return ((x - self.mean) / self.std).clamp(-20, 20)

    def distance(self, x, named):
        d = torch.cdist(self.scale(x) @ self.turn, self.cases)
        d[named[:, None] != self.fault[None]] = 1e9
        return d.kthvalue(3, 1).values


@torch.no_grad()
def judge(net, sets, train):
    """For every set: chances from the network, and a strangeness where more than 1 means unknown."""
    p = {k: opinion(predict(net, d)[0], "surest") for k, d in sets.items()}
    named = {k: torch.tensor(q[:, 1:].argmax(1) + 1, device=DEV) for k, q in p.items()}
    fault, looks = torch.tensor(train["truth"], device=DEV), []
    for after in AFTER:
        for see in (waves, lambda x: features(net, x)):
            memory = Memory(see(last_window(train, after)), fault)
            d = {k: memory.distance(see(last_window(s, after)), named[k]) for k, s in sets.items()}
            limit = d["val"].quantile(KNOWN)
            looks.append({k: v / limit for k, v in d.items()})
    odd = {k: torch.stack([a[k] for a in looks]).amax(0) for k in sets}
    limit = odd["val"].quantile(KNOWN)
    return p, {k: (v / limit).cpu().numpy() for k, v in odd.items()}, [{k: v.cpu().numpy() for k, v in a.items()} for a in looks]


if __name__ == "__main__":
    # self-check: a case far away from all training cases of its fault is far, a copy of one is near
    m = Memory(torch.randn(200, 4, generator=torch.Generator().manual_seed(0)), torch.arange(200) % 2 + 1)
    near, far = m.distance(torch.stack([torch.zeros(4), torch.full((4,), 9.0)]), torch.tensor([1, 1]))
    assert far > 5 * near

    new = new_cases(int(sys.argv[1]) if len(sys.argv) > 1 else 9201)
    sets = {k: broken(test_set(k)) for k in ("val", "test", "far")} | {"new": new}
    d = load("train0")
    d["keep"] = d["keep"][d["truth"][d["keep"]] > 0]
    train = {"x": torch.tensor(np.asarray(d["all"][d["keep"]]), device=DEV), **{k: d[k][d["keep"]] for k in ("truth", "code", "t_code")}}
    rows, known, single = [], [], []
    for s in range(3):
        saved = torch.load(OUT / f"net_9600_1_{s}_20000_800.pt", map_location=DEV)
        net = Net(len(ALL_FAULTS), saved["width"]).to(DEV)
        net.load_state_dict(saved["net"])
        p, odd, looks = judge(net.eval(), sets, train)
        first = [CHECKS[k][0] for k in order(p["new"])[0][:, 0]]
        rows.append([[(odd["new"][w] > 1).mean(), np.mean([first[i] not in PART[f] for i in np.flatnonzero(w)]),
                      np.mean([first[i] not in PART[f] and odd["new"][i] <= 1 for i in np.flatnonzero(w)])]
                     for j, f in enumerate(NEW_FAULTS) for w in [new["situation"] == j]])
        known.append([(odd[k] > 1).mean() for k in ("test", "far")])
        single.append([[(a["new"][new["situation"] == j] > 1).mean() for j in range(len(NEW_FAULTS))] + [(a[k] > 1).mean() for k in ("test", "far")] for a in looks])
    print("never trained   says unknown   sent to a wrong part: before   now")
    for f, r in zip(NEW_FAULTS, np.mean(rows, 0)):
        print(f"{f:15s} {r[0]:12.0%} {r[1]:29.0%} {r[2]:5.0%}")
    print(f"{'average':15s} " + "{:12.0%} {:29.0%} {:5.0%}".format(*np.mean(rows, (0, 1))))
    print("known faults wrongly called unknown: {:.1%}, outside the training range {:.1%}".format(*np.mean(known, 0)))
    print("\neach look alone (waves, network, both 5 ms later): " + " ".join(f"{f[:9]:>9s}" for f in NEW_FAULTS) + "      test       far")
    for r in np.mean(single, 0):
        print(" " * 50 + " ".join(f"{v:9.0%}" for v in r))
    i = np.flatnonzero((new["situation"] == NEW_FAULTS.index("ia_loose")) & (odd["new"] > 1))[0]
    print("\nExample, bad contact at current sensor A:\n" + guide(p["new"][i], unknown=True))
