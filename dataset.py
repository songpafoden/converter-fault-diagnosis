"""Simulate the random cases once and save what the DSP would see, sampled once per PWM period."""
import os, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from cases import SITUATIONS, make_cases
from check_rules import trip
from sim import ROOT, build, run

SETS = {  # name: (cases per situation, seed, conditions). "test" = the 900 cases of score_rules.py
    "train": (400, 101, "wide"), "val": (100, 202, "wide"),
    "train_units": (1200, 111, "units"), "val_units": (100, 212, "units"),
    "units": (100, 707, "units"), "units_far": (100, 808, "units_far"),
    "test": (100, 2, "normal"), "noisy": (100, 505, "wide_noisy"), "outside": (100, 606, "outside")}
T0, DT = 0.45, 50e-6            # first sample, sampling period (20 kHz)


def channels(d):
    """Six sensor values -> network inputs. The last two show the capacitor imbalance at two zoom levels."""
    gap = 2 * d["m_vup"] - d["m_vdc"]
    x = [d["m_vab"] / 540, d["m_vbc"] / 540, d["m_ia"] / 10, d["m_ib"] / 10, (d["m_vdc"] - 700) / 20, gap / 50, gap / 2]
    return np.clip(x, -8, 8).astype(np.float16)


def simulate(exe, case):
    d = run(exe, protection=1, t_rec=T0, t_end=0.7, rec_step=50, **case[1])
    code, t = trip(d)
    return channels(d), code, t


if __name__ == "__main__":
    exe = build()
    for name in sys.argv[1:] or SETS:
        n, seed, conditions = SETS[name]
        start, cases = time.time(), make_cases(n, seed, conditions)
        with ThreadPoolExecutor(max(1, os.cpu_count() - 2)) as ex:
            x, code, t = zip(*ex.map(lambda c: simulate(exe, c), cases))
        np.savez(ROOT / f"build/{name}.npz", x=np.stack(x), code=code, t_code=t,
                 situation=[SITUATIONS.index(c[0]) for c in cases], t_fault=[c[1]["t_fault"] for c in cases])
        print(f"{name}: {len(cases)} cases in {time.time() - start:.0f} s", flush=True)
