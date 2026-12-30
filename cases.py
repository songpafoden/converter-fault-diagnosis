"""Random operating conditions, shared by the rules and (later) the AI, so both face the same cases."""
import numpy as np
from sim import ALL_FAULTS, FAULTS, NEW_FAULTS

# Not faults, but the converter must live with them: an alarm here is a false alarm
NORMAL = ["none", "load_step", "grid_dip"]
SITUATIONS = NORMAL + FAULTS[1:]
ALL_SITUATIONS = NORMAL + ALL_FAULTS[1:]
# My assumptions, not measurements: about 0.3 % of a 15 A and 0.07 % of a 700 V reading
NOISE = {"noise_i": 0.05, "noise_v": 0.5}


# How much one converter may differ from the next. My assumptions, typical for datasheet tolerances.
SPREAD = {"k_La": 0.10, "k_Lb": 0.10, "k_Lc": 0.10, "k_up": 0.10, "k_low": 0.10,     # parts: +-10 %
          "g0": 0.01, "g1": 0.01, "g2": 0.01, "g3": 0.01, "g4": 0.005, "g5": 0.005,  # sensor gain
          "o0": 1.0, "o1": 1.0, "o2": 0.05, "o3": 0.05, "o4": 1.0, "o5": 0.5}        # sensor offset, V and A

# load (ohm), grid voltage (share of 380 V), smallest grid dip, noise factor (or its range), share of SPREAD
RANGES = {
    "normal": ([(180, 400)], [(0.95, 1.05)], 0.87, 1, 0),
    "wide": ([(150, 600)], [(0.92, 1.08)], 0.90, 1, 0),                               # first training
    "wide_noisy": ([(150, 600)], [(0.92, 1.08)], 0.90, 2, 0),
    # Never trained. No high grid voltage: with a light load the start-up charge passes 780 V,
    # so rule 2 stops the converter before it ever runs.
    "outside": ([(140, 150), (600, 800)], [(0.90, 0.92)], 0.90, 2, 0),
    "units": ([(150, 600)], [(0.92, 1.08)], 0.90, (1, 3), 1),                         # second training
    "units_far": ([(150, 600)], [(0.92, 1.08)], 0.90, 2, 1.5),                        # never trained: 1.5x the spread
}


def make_cases(per_situation, seed, conditions="normal", situations=SITUATIONS):
    """Return [(situation, simulator settings)]. A dip never goes below 80 %, the limit of rule 6."""
    loads, lines, dip, factor, spread = RANGES[conditions]

    def pick(parts):
        return r.uniform(*(parts[0] if len(parts) == 1 else parts[r.integers(len(parts))]))

    r = np.random.default_rng(seed)
    cases = []
    for s in situations:
        for _ in range(per_situation):
            p = {"R": pick(loads), "v_line": 380 * pick(lines),
                 "t_fault": 0.5 + r.uniform(0, 1 / 60),       # any point of the grid cycle
                 "seed": int(r.integers(1, 2**31))}
            if s == "load_step":
                p["R_new"] = pick(loads)
            elif s == "grid_dip":
                p["v_new"] = r.uniform(dip, 0.95)
            elif s in ("vup_gain", "vdc_gain"):
                p["severity"] = r.choice([r.uniform(0.85, 0.97), r.uniform(1.03, 1.15)])
            elif s in ("cup_loss", "clow_loss"):
                p["severity"] = r.uniform(0.4, 0.8)
            level = r.uniform(*factor) if isinstance(factor, tuple) else factor
            p |= {k: v * level for k, v in NOISE.items()}
            if spread:
                p |= {k: (0 if k[0] == "o" else 1) + v * spread * r.uniform(-1, 1) for k, v in SPREAD.items()}
            cases.append((s, {"fault": s if s in ALL_FAULTS else "none", **p}))
    return cases


def make_hard_cases(per_situation, seed, far=False):
    """Closer to a real site: a dirty grid, load steps and dips that also happen around a fault, and small sensor errors.
    My assumptions: harmonics up to 4 %, phases up to 2 % unequal, 60 +- 0.3 Hz. `far` = half as much again, never trained."""
    k, r, cases = 1.5 if far else 1.0, np.random.default_rng(seed), []
    for s in ALL_SITUATIONS:
        for _ in range(per_situation):
            noise = r.uniform(1, 4)
            p = {"R": r.uniform(150, 600), "v_line": 380 * r.uniform(0.93, 1.07), "freq": 60 + k * r.uniform(-0.3, 0.3),
                 "t_fault": r.uniform(0.5, 0.6), "seed": int(r.integers(1, 2**31)),
                 "h5": k * r.uniform(0, 0.04), "h7": k * r.uniform(0, 0.03), "p5": r.uniform(0, 6.283), "p7": r.uniform(0, 6.283),
                 "k_eb": 1 + k * r.uniform(-0.02, 0.02), "k_ec": 1 + k * r.uniform(-0.02, 0.02),
                 **{n: v * noise for n, v in NOISE.items()},
                 **{n: (0 if n[0] == "o" else 1) + v * k * r.uniform(-1, 1) for n, v in SPREAD.items()}}
            p["t_event"] = p["t_fault"] if s in NORMAL else r.uniform(0.46, 0.66)
            if s == "load_step" or s not in NORMAL and r.random() < 0.5:
                p["R_new"] = r.uniform(150, 600)
            if s == "grid_dip" or s not in NORMAL and r.random() < 0.25:
                p["v_new"] = r.uniform(0.90, 0.97)
            if s in ("vup_gain", "vdc_gain"):
                p["severity"] = 1 + r.choice([-1, 1]) * r.uniform(0.02, 0.15)
            elif s in ("ia_gain", "ib_gain"):
                p["severity"] = 1 + r.choice([-1, 1]) * r.uniform(0.05, 0.40)
            elif s in ("cup_loss", "clow_loss"):
                p["severity"] = r.uniform(0.3, 0.8)
            cases.append((s, {"fault": s if s in ALL_FAULTS else "none", **p}))
    return cases


# What the severity means for the faults that are never trained, see sim.c. My assumptions
NEW_RANGE = {"up_leak": (400, 1500), "ia_offset": (1, 4), "la_short": (0.1, 0.5)}


def make_new_cases(per_situation, seed):
    """Faults of NEW_FAULTS under the same conditions as make_hard_cases."""
    r, cases = np.random.default_rng(seed), []
    for j, s in enumerate(NEW_FAULTS):
        for _, p in [c for c in make_hard_cases(per_situation, seed + j) if c[0] == "ia_zero"]:
            cases.append((s, {**p, "fault": s, "severity": r.uniform(*NEW_RANGE.get(s, (1, 1)))}))
    return cases
