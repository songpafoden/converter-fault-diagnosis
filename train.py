"""Train a small network on the sensor signals and compare it with the six rules on the same cases."""
import os, sys, time
import numpy as np
import torch
from torch import nn
from cases import NOISE, NORMAL, SITUATIONS
from dataset import DT, T0
from score_rules import summarize
from sim import FAULTS, ROOT

W = int(os.environ.get("WINDOW", 800))   # 800 = 40 ms, a bit more than two grid cycles. Other sizes: train_all.py only
STRIDE = 100     # a new decision every 5 ms
AGREE = 3        # alarm only when three decisions in a row name the same fault
# name: (training set, cases per situation, validation set, noise added on top up to this factor)
RECIPES = {
    "first": ("train", 400, "val", 3.0),            # every converter identical, noise added afterwards
    "units_100": ("train_units", 100, "val_units", 1.0),
    "units_400": ("train_units", 400, "val_units", 1.0),
    "units_1200": ("train_units", 1200, "val_units", 1.0),
}
FINAL = "units_1200"                                # seed 0 of this one goes into the demo page
TESTS = ("test", "noisy", "outside", "units", "units_far")
DEV = "cuda" if torch.cuda.is_available() else "cpu"
CLASS = torch.tensor([0 if s in NORMAL else FAULTS.index(s) for s in SITUATIONS])


class Net(nn.Module):
    def __init__(self, classes=len(FAULTS), width=1):
        super().__init__()
        def block(a, b, k, s): return [nn.Conv1d(a, b, k, s, k // 2), nn.BatchNorm1d(b), nn.ReLU()]
        self.body = nn.Sequential(*block(7, 16 * width, 9, 4), *block(16 * width, 32 * width, 7, 4),
                                  *block(32 * width, 32 * width, 5, 2), *block(32 * width, 32 * width, 3, 1))
        self.head = nn.Linear(64 * width, classes)

    def forward(self, x):
        h = self.body(x)
        return self.head(torch.cat([h.mean(2), h.amax(2)], 1))


def load(name, per_situation=None):
    with np.load(ROOT / f"build/{name}.npz") as f:
        d = {k: f[k] for k in f.files}
    keep = ~(d["t_code"] < d["t_fault"])                # stopped during start-up: nothing to diagnose, see README
    print(f"{name}: {(~keep).sum()} of {len(keep)} converters stopped during start-up")
    size = len(keep) // len(SITUATIONS)
    keep &= np.arange(len(keep)) % size < (per_situation or size)
    d = {k: v[keep] for k, v in d.items()}
    d["x"] = torch.tensor(d["x"], device=DEV)
    d["truth"] = CLASS.numpy()[d["situation"]]
    return d


def windows(x, case, end):
    """x: cases, channels, samples. Return the W samples before each `end`: batch, channels, W."""
    idx = end[:, None] + torch.arange(-W, 0, device=DEV)
    return x[case[:, None], :, idx].transpose(1, 2).float()


def add_noise(x, factor):
    """Raise the sensor noise of a batch from 1x to `factor`x (one value per window)."""
    k = (factor ** 2 - 1).clamp(min=0).sqrt()[:, None]
    n = torch.randn(len(x), 6, x.shape[2], device=x.device) * k[:, None]
    i, v = NOISE["noise_i"], NOISE["noise_v"]
    gap = (2 * n[:, 5] - n[:, 4]) * v
    extra = torch.stack([n[:, 0] * v / 540, n[:, 1] * v / 540, n[:, 2] * i / 10, n[:, 3] * i / 10,
                         n[:, 4] * v / 20, gap / 50, gap / 2], 1)      # same scaling as dataset.channels
    return (x + extra).clamp(-8, 8)


def fit(d, seed, max_noise, steps=3000, batch=512):
    torch.manual_seed(seed)
    net = Net().to(DEV)
    opt = torch.optim.AdamW(net.parameters(), 3e-3, weight_decay=1e-3)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, 6e-3, steps)
    label = torch.tensor(d["truth"], device=DEV)
    fault_at = torch.tensor(np.ceil((d["t_fault"] - T0) / DT), device=DEV).long()
    last = d["x"].shape[2]
    for _ in range(steps):
        case = torch.randint(len(label), (batch,), device=DEV)
        end = torch.randint(W, last + 1, (batch,), device=DEV)
        near = fault_at[case] + torch.randint(0, W, (batch,), device=DEV)
        end = torch.where(torch.rand(batch, device=DEV) < 0.5, near.clamp(W, last), end)
        after = end - fault_at[case]                       # samples since the event
        y = torch.where(after > 0, label[case], 0)
        y[(after > 0) & (after < 40) & (y > 0)] = -100     # less than 2 ms of fault: too early to judge
        x = add_noise(windows(d["x"], case, end), 1 + (max_noise - 1) * torch.rand(batch, device=DEV))
        loss = nn.functional.cross_entropy(net(x), y, ignore_index=-100)
        opt.zero_grad(); loss.backward(); opt.step(); sched.step()
    return net.eval()


@torch.no_grad()
def predict(net, d, noise=1.0):
    """Probabilities for every decision time: cases, times, classes."""
    n, last = d["x"].shape[0], d["x"].shape[2]
    ends = torch.arange(W, last + 1, STRIDE, device=DEV)
    every, k = torch.arange(n, device=DEV), torch.full((n,), noise, device=DEV)
    p = [net(add_noise(windows(d["x"], every, e.expand(n)), k)).softmax(1).cpu() for e in ends]
    return torch.stack(p, 1).numpy(), (T0 + (ends.cpu().numpy() - 1) * DT)


def first_alarm(p, times, limit):
    """First fault named by AGREE decisions in a row, each at least `limit` sure. 0 = no alarm."""
    best = np.where(p.max(2) >= limit, p.argmax(2), 0)
    same = np.stack([best[:, i:best.shape[1] - AGREE + 1 + i] for i in range(AGREE)])
    hit = (same == same[0]).all(0) & (same[0] > 0)
    k = hit.argmax(1)
    row = np.arange(len(p))
    return np.where(hit.any(1), same[0][row, k], 0), np.where(hit.any(1), times[k + AGREE - 1], np.nan)


def score(d, code, t):
    """Shares of faults detected, false alarms, and faults named correctly. An early alarm is a false alarm.
    False alarms are a share of all cases, the other two are shares of the faults."""
    truth, early = d["truth"], t < d["t_fault"]
    fault = truth > 0
    return ((code > 0) & ~early)[fault].mean(), ((code > 0) & (~fault | early)).mean(), ((code == truth) & ~early)[fault].mean()


def choose_limit(net, d, max_noise):
    """Lowest certainty that gives no false alarm on the validation cases, at normal and at the highest noise."""
    runs = [predict(net, d, k) for k in {1.0, max_noise}]
    for limit in (0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.98, 0.99, 0.995, 0.999):
        if all(score(d, *first_alarm(*r, limit))[1] == 0 for r in runs):
            break
    return limit


if __name__ == "__main__":
    # self-check of the alarm logic: two in a row is not enough, three is
    q = np.eye(3)[[[0, 1, 1, 0, 2, 2, 2]]]
    assert first_alarm(q, np.arange(7), 0.5) == (2, 6)

    names = sys.argv[1:] or list(RECIPES)
    tests = {k: load(k) for k in TESTS}
    line = "{:11s} {:10s} detected {:6.1%}  false alarms {:5.1%}  named {:6.1%}"
    for k, d in tests.items():
        found, _, named, _ = summarize([SITUATIONS[i] for i in d["situation"]], d["code"])
        false = ((d["code"] > 0) & (CLASS.numpy()[d["situation"]] == 0)).mean()
        print(line.format("rules", k, found, false, named), f" ({len(d['code'])} cases)")
    for name in names:
        source, size, check, max_noise = RECIPES[name]
        train, val, start = load(source, size), load(check), time.time()
        nets = [fit(train, seed, max_noise) for seed in range(3)]
        limits = [choose_limit(net, val, max_noise) for net in nets]
        print(f"\n== {name}: {len(train['code'])} cases, three trainings in {time.time() - start:.0f} s, limits {limits}")
        for k, d in tests.items():
            results = [first_alarm(*predict(net, d), limit) for net, limit in zip(nets, limits)]
            scores = np.array([score(d, *x) for x in results])
            print(line.format(name, k, *scores.mean(0)), " named, each:", " ".join(f"{x:.1%}" for x in scores[:, 2]),
                  " false, each:", " ".join(f"{x:.1%}" for x in scores[:, 1]))
            by = [np.mean([(c[d["situation"] == i] == CLASS[i].item()).mean() for c, _ in results]) for i in range(len(SITUATIONS))]
            print(" " * 11, "right answer:", "  ".join(f"{s} {x:.0%}" for s, x in zip(SITUATIONS, by)))
        if name == FINAL:
            torch.save({"net": nets[0].state_dict(), "limit": limits[0]}, ROOT / "build/net.pt")
