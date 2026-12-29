"""Random operating conditions, shared by the rules and (later) the AI, so both face the same cases."""
import numpy as np
from sim import FAULTS

# Not faults, but the converter must live with them: an alarm here is a false alarm
NORMAL = ["none", "load_step", "grid_dip"]
SITUATIONS = NORMAL + FAULTS[1:]
# My assumptions, not measurements: about 0.3 % of a 15 A and 0.07 % of a 700 V reading
NOISE = {"noise_i": 0.05, "noise_v": 0.5}


# load (ohm), grid voltage (share of 380 V), smallest grid dip, noise factor
RANGES = {
    "normal": ([(180, 400)], [(0.95, 1.05)], 0.87, 1),
    "wide": ([(150, 600)], [(0.92, 1.08)], 0.90, 1),                                  # training
    "wide_noisy": ([(150, 600)], [(0.92, 1.08)], 0.90, 2),
    # Never trained. No high grid voltage: with a light load the start-up charge passes 780 V,
    # so rule 2 stops the converter before it ever runs.
    "outside": ([(140, 150), (600, 800)], [(0.90, 0.92)], 0.90, 2),
}


def make_cases(per_situation, seed, conditions="normal"):
    """Return [(situation, simulator settings)]. A dip never goes below 80 %, the limit of rule 6."""
    loads, lines, dip, factor = RANGES[conditions]

    def pick(parts):
        return r.uniform(*(parts[0] if len(parts) == 1 else parts[r.integers(len(parts))]))

    noise = {k: v * factor for k, v in NOISE.items()}
    r = np.random.default_rng(seed)
    cases = []
    for s in SITUATIONS:
        for _ in range(per_situation):
            p = {"R": pick(loads), "v_line": 380 * pick(lines),
                 "t_fault": 0.5 + r.uniform(0, 1 / 60),       # any point of the grid cycle
                 "seed": int(r.integers(1, 2**31)), **noise}
            if s == "load_step":
                p["R_new"] = pick(loads)
            elif s == "grid_dip":
                p["v_new"] = r.uniform(dip, 0.95)
            elif s == "vup_gain":
                p["severity"] = r.choice([r.uniform(0.85, 0.97), r.uniform(1.03, 1.15)])
            elif s == "cup_loss":
                p["severity"] = r.uniform(0.4, 0.8)
            cases.append((s, {"fault": s if s in FAULTS else "none", **p}))
    return cases
