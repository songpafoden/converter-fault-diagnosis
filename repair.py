"""Which part to check first? Turns the network's answer into a repair order, and measures how much time that saves.
Usage: repair.py [network file ...]     Needs the data of dataset_all.py and the networks of train_all.py"""
import sys
import numpy as np
import torch
from dataset_all import OUT
from sim import ALL_FAULTS
from train import DEV, Net, predict
from train_all import load, test_set

# Minutes: my estimate from repair work. Assumption: a check always shows the fault. (name, minutes, faults it shows, what to do)
OFF = "Power off, wait until both capacitors are discharged. "
CHECKS = [
    ("Current sensor A", 10, ("ia_zero", "ia_gain"), "Compare the reading of phase A with a clamp meter."),
    ("Current sensor B", 10, ("ib_zero", "ib_gain"), "Compare the reading of phase B with a clamp meter."),
    ("Grid voltage sensor AB", 5, ("vab_zero",), "Compare the reading with a multimeter between phases A and B."),
    ("Grid voltage sensor BC", 5, ("vbc_zero",), "Compare the reading with a multimeter between phases B and C."),
    ("Total voltage sensor", 5, ("vdc_gain",), "Compare the reading with a multimeter across the output."),
    ("Upper capacitor sensor", 5, ("vup_gain",), "Compare the reading with a multimeter across the upper capacitor."),
    ("Switch A", 20, ("sa_open", "sa_short"), OFF + "Test the fuse of phase A first, then the switch, then its gate signal."),
    ("Switch B", 20, ("sb_open", "sb_short"), OFF + "Test the fuse of phase B first, then the switch, then its gate signal."),
    ("Switch C", 20, ("sc_open", "sc_short"), OFF + "Test the fuse of phase C first, then the switch, then its gate signal."),
    ("Capacitors", 25, ("cup_loss", "clow_loss"), OFF + "Measure the capacity of both and compare."),
]
MINUTES = np.array([c[1] for c in CHECKS])
SHOWS = np.array([[f in c[2] for f in ALL_FAULTS] for c in CHECKS], float)        # checks x faults
DOUBT = 0.02            # share spread over all faults, because a network can be too sure of itself


def order(p, minutes=MINUTES):
    """Checks in the order with the lowest expected time. With one broken part, that is: chance per minute, highest first."""
    p = np.array(p, float)
    p[..., 0] = 0                                                                 # somebody called for a repair: something is broken
    p = p / np.maximum(p.sum(-1, keepdims=True), 1e-12) * (1 - DOUBT) + DOUBT / (len(ALL_FAULTS) - 1)
    chance = p @ SHOWS.T
    return np.argsort(-chance / minutes, axis=-1, kind="stable"), chance / chance.sum(-1, keepdims=True)


def effort(steps, truth, minutes=MINUTES):
    """Minutes and number of checks until the broken part is found."""
    right = np.take_along_axis(SHOWS[:, truth].T, steps, 1).argmax(1)             # position of the check that shows the fault
    total = np.cumsum(minutes[steps], 1)
    return total[np.arange(len(truth)), right], right + 1


def opinion(p, how):
    """One set of chances per case, out of all decisions during the recording."""
    if how == "last":
        return p[:, -1]
    if how == "surest":                                                           # the one moment that points most clearly at a fault
        return p[np.arange(len(p)), p[:, :, 1:].max(2).argmax(1)]
    if how == "end":                                                              # last 50 ms together
        return np.exp(np.log(p[:, -10:] + 1e-6).mean(1))
    return p.max(1)                                                               # "peak": the surest moment of each fault


def chances_by_code():
    """What the fault code alone says: how often each fault gave this code in the training data."""
    d = load("train0")
    count = np.zeros((7, len(ALL_FAULTS)))
    np.add.at(count, (d["code"][d["keep"]].astype(int), d["truth"][d["keep"]]), 1)
    return count


def guide(p, unknown=False):
    """Text for the person with the screwdriver. unknown: see unknown.py"""
    steps, chance = order(p)
    if unknown:                                                                   # the chances mean nothing here, so do not show them
        return "\n".join(["  I do not know this fault. Look at fuses, plugs and wires first. Then, closest to what I know:"]
                         + [f"  {n}. {CHECKS[k][0]} ({MINUTES[k]} min). {CHECKS[k][3]}" for n, k in enumerate(steps[:3], 1)])
    lines, total = [], 0
    for n, k in enumerate(steps, 1):
        total += MINUTES[k]
        lines.append(f"  {n}. {CHECKS[k][0]} ({chance[k]:.0%}, {MINUTES[k]} min). {CHECKS[k][3]}")
        if chance[steps[:n]].sum() > 0.95:
            break
    return "\n".join(lines + [f"  Found with 95 % chance within {total} min."])


if __name__ == "__main__":
    # self-check: a cheap check goes before a slightly more likely, expensive one
    q = np.zeros(len(ALL_FAULTS)); q[ALL_FAULTS.index("cup_loss")], q[ALL_FAULTS.index("vab_zero")] = 0.6, 0.4
    assert [CHECKS[k][0] for k in order(q)[0][:2]] == ["Grid voltage sensor AB", "Capacitors"]
    assert (SHOWS[:, 1:].sum(0) == 1).all(), "every fault needs exactly one check"

    files = sys.argv[1:] or [f"net_9600_1_{s}_20000_800.pt" for s in range(3)]
    sets = {k: test_set(k) for k in ("val", "test", "far")}
    for d in sets.values():                                                       # only broken converters are repaired
        d["broken"] = d["truth"] > 0
    prob = {k: [] for k in sets}
    for f in files:
        saved = torch.load(OUT / f, map_location=DEV)
        net = Net(len(ALL_FAULTS), saved["width"]).to(DEV)
        net.load_state_dict(saved["net"])
        net.eval()
        for k, d in sets.items():
            prob[k].append(predict(net, d)[0][d["broken"]])
    v = sets["val"]["truth"][sets["val"]["broken"]]
    cost = {h: np.mean([effort(order(opinion(p, h))[0], v)[0].mean() for p in prob["val"]]) for h in ("last", "end", "peak", "surest")}
    how = min(cost, key=cost.get)
    print("validation, minutes:", {h: round(float(c), 1) for h, c in cost.items()}, "->", how)

    code = chances_by_code()
    for k, stopped in (("test", True), ("test", False), ("far", True), ("far", False)):
        d = sets[k]
        truth, c = d["truth"][d["broken"]], d["code"][d["broken"]].astype(int)
        use = (c > 0) | (not stopped)                                             # a converter that still runs may not be noticed
        truth, c = truth[use], c[use]
        ways = {"cheapest check first": [np.ones((len(truth), len(ALL_FAULTS)))], "fault code": [code[c]],
                "network": [opinion(p[use], how) for p in prob[k]], "knowing the answer": [np.eye(len(ALL_FAULTS))[truth]]}
        print(f"\n{k}, {len(truth):4d} {'stopped by the rules' if stopped else 'all, also unnoticed '}  minutes   9 of 10 within   checks   first check right")
        for name, ps in ways.items():
            m, n = map(np.array, zip(*(effort(order(p)[0], truth) for p in ps)))
            print(f"{name:35s} {m.mean():11.1f} {np.percentile(m, 90):16.0f} {n.mean():8.2f} {(n == 1).mean():19.1%}")
        r = np.random.default_rng(0)                                              # are my minutes the reason? Each one 0.5x to 2x
        saved = []
        for _ in range(200):
            m = MINUTES * 2 ** r.uniform(-1, 1, len(MINUTES))
            a, b = (np.mean([effort(order(p, m)[0], truth, m)[0].mean() for p in ways[w]]) for w in ("fault code", "network"))
            saved.append(1 - b / a)
        print(f"time saved against the fault code, with other minutes per check: {min(saved):.0%} to {max(saved):.0%}")
        if k == "test" and not stopped:
            m = {name: np.mean([effort(order(p)[0], truth)[0] for p in ps], 0) for name, ps in ways.items()}
            print("\nminutes for each fault  " + "".join(f"{n[:16]:>20s}" for n in m))
            for f in range(1, len(ALL_FAULTS)):
                print(f"{ALL_FAULTS[f]:24s}" + "".join(f"{x[truth == f].mean():20.1f}" for x in m.values()))
    best = np.concatenate([opinion(p, how) for p in prob["test"]])                # when it says 90 %, is it right 90 % of the time?
    truth = np.tile(sets["test"]["truth"][sets["test"]["broken"]], len(files))
    steps, chance = order(best)
    first = np.take_along_axis(chance, steps, 1)[:, 0]
    right = effort(steps, truth)[1] == 1
    print("\nchance shown for the first check, and how often it was right")
    for a, b in ((0, .5), (.5, .7), (.7, .9), (.9, 1.01)):
        w = (first >= a) & (first < b)
        if w.any():
            print(f"{a:4.0%} to {min(b, 1):4.0%}: {w.sum():5d} times, shown {first[w].mean():.0%}, right {right[w].mean():.0%}")
    d = sets["test"]
    truth, best = d["truth"][d["broken"]], opinion(prob["test"][0], how)
    for f in ("ia_zero", "ia_gain", "cup_loss"):
        i = np.flatnonzero(truth == ALL_FAULTS.index(f))[0]
        print(f"\nExample, broken part: {f}\n{guide(best[i])}")
