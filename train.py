"""Train a small network on the sensor signals and compare it with the six rules on the same cases."""
import time
import numpy as np
import torch
from torch import nn
from cases import NOISE, NORMAL, SITUATIONS
from dataset import DT, T0
from score_rules import summarize
from sim import FAULTS, ROOT

W = 800          # window: 40 ms, a bit more than two grid cycles
STRIDE = 100     # a new decision every 5 ms
AGREE = 3        # alarm only when three decisions in a row name the same fault
MAX_NOISE = 3.0  # training sees every noise level from 1x to 3x
DEV = "cuda" if torch.cuda.is_available() else "cpu"
CLASS = torch.tensor([0 if s in NORMAL else FAULTS.index(s) for s in SITUATIONS])


class Net(nn.Module):
    def __init__(self):
        super().__init__()
        def block(a, b, k, s): return [nn.Conv1d(a, b, k, s, k // 2), nn.BatchNorm1d(b), nn.ReLU()]
        self.body = nn.Sequential(*block(7, 16, 9, 4), *block(16, 32, 7, 4), *block(32, 32, 5, 2), *block(32, 32, 3, 1))
        self.head = nn.Linear(64, len(FAULTS))

    def forward(self, x):
        h = self.body(x)
        return self.head(torch.cat([h.mean(2), h.amax(2)], 1))


def load(name):
    with np.load(ROOT / f"build/{name}.npz") as f:
        d = {k: f[k] for k in f.files}
    d["x"] = torch.tensor(d["x"], device=DEV)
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


def fit(d, seed, steps=3000, batch=512):
    torch.manual_seed(seed)
    net = Net().to(DEV)
    opt = torch.optim.AdamW(net.parameters(), 3e-3, weight_decay=1e-3)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, 6e-3, steps)
    label = CLASS[torch.tensor(d["situation"])].to(DEV)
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
        x = add_noise(windows(d["x"], case, end), 1 + (MAX_NOISE - 1) * torch.rand(batch, device=DEV))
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
    truth, early = CLASS.numpy()[d["situation"]], t < d["t_fault"]
    fault = truth > 0
    return ((code > 0) & ~early)[fault].mean(), ((code > 0) & (~fault | early)).mean(), ((code == truth) & ~early)[fault].mean()


def choose_limit(net, d):
    """Lowest certainty that gives no false alarm on the validation cases, at normal and at the highest noise."""
    runs = [predict(net, d, k) for k in (1.0, MAX_NOISE)]
    for limit in (0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.98, 0.99, 0.995, 0.999):
        if all(score(d, *first_alarm(*r, limit))[1] == 0 for r in runs):
            break
    return limit


if __name__ == "__main__":
    # self-check of the alarm logic: two in a row is not enough, three is
    q = np.eye(3)[[[0, 1, 1, 0, 2, 2, 2]]]
    assert first_alarm(q, np.arange(7), 0.5) == (2, 6)

    sets = {k: load(k) for k in ("train", "val", "test", "noisy", "outside")}
    tests = ("test", "noisy", "outside")
    line = "{:8s} {:8s} detected {:6.1%}  false alarms {:5.1%}  named {:6.1%}"
    print(f"{sum(p.numel() for p in Net().parameters())} parameters, {DEV}")
    for k in tests:
        d = sets[k]
        assert not (d["t_code"] < d["t_fault"]).any()      # the rules never tripped too early
        print(line.format(k, "rules", *summarize([SITUATIONS[i] for i in d["situation"]], d["code"])[:3]))
    for seed in range(3):
        start = time.time()
        net = fit(sets["train"], seed)
        limit = choose_limit(net, sets["val"])
        print(f"-- seed {seed}: {time.time() - start:.0f} s, certainty limit {limit}")
        for k in tests:
            d = sets[k]
            code, t = first_alarm(*predict(net, d), limit)
            print(line.format(k, "network", *score(d, code, t)))
            if seed == 0:
                delay = (t - d["t_fault"]) * 1000
                print(f"{'':11s}" + "".join(f"{f[:9]:>10s}" for f in FAULTS) + "  median ms")
                for i, s in enumerate(SITUATIONS):
                    m = d["situation"] == i
                    dl = delay[m & (code > 0)]
                    print(f"{s:11s}" + "".join(f"{(code[m] == c).sum():10d}" for c in range(7)) + (f"{np.median(dl):11.1f}" if len(dl) else ""))
        if seed == 0:
            torch.save({"net": net.state_dict(), "limit": limit}, ROOT / "build/net.pt")
