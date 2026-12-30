"""Good converters that do not start: does it help when rule 4 (capacitor imbalance) starts later? Usage: check_startup.py [seed]"""
import os, sys
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from cases import make_hard_cases
from sim import build, run

N, STARTS = 200, (0.0, 0.10)


def job(exe, p, start):
    d = run(exe, protection=1, t_rule4=start, t_end=0.4, rec_step=50, **p)
    stop = d["t"][np.argmax(d["code"] > 0)] if d["code"].any() else np.nan
    live = d["t"] >= 0.05
    gap = np.abs(d["v_up"] - d["v_low"])
    late = d["t"][gap > 40]                                                       # when the balancing control has finished
    return d["code"].max(), stop, max(d["v_up"][live].max(), d["v_low"][live].max()), late.max() if len(late) else 0


if __name__ == "__main__":
    exe, seed = build("startup"), int(sys.argv[1]) if len(sys.argv) > 1 else 4004
    print("converters        rule 4 from   do not start   by code (1-6)         highest capacitor V (limit 420)   last imbalance over 40 V")
    for name, far in (("normal spread", False), ("1.5x spread", True)):
        cases = [{**p, "t_fault": 9, "t_event": 9} for s, p in make_hard_cases(N, seed, far) if s == "none"]
        for start in STARTS:
            with ThreadPoolExecutor(max(1, os.cpu_count() - 2)) as ex:
                code, stop, high, late = np.array(list(ex.map(lambda p: job(exe, p, start), cases))).T
            ok = code == 0
            print(f"{name:15s} {start * 1000:8.0f} ms {(~ok).sum():9d}/{N}   {str(np.bincount(code.astype(int), minlength=7)[1:]):20s} {high[ok].max():12.0f} {late[ok].max() * 1000:32.0f} ms", flush=True)
