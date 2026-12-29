"""How well do the six protection rules tell the faults apart?"""
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from cases import NORMAL, SITUATIONS, make_cases
from check_rules import trip
from sim import build, run

N = 100


def summarize(names, codes):
    """Return (detected share of faults, false alarm share, correctly named share of faults, code -> name)."""
    names, codes = np.array(names), np.array(codes)
    normal = np.isin(names, NORMAL)
    # Generous to the rules: each code is read as the fault that causes it most often in these same cases
    meaning = {int(c): str(Counter(names[(codes == c) & ~normal]).most_common(1)[0][0])
               for c in set(codes[~normal]) - {0}}
    named = np.array([meaning.get(c) == n for c, n in zip(codes, names)])
    return (codes[~normal] != 0).mean(), (codes[normal] != 0).mean(), named[~normal].mean(), meaning


if __name__ == "__main__":
    # self-check: two faults sharing one code can be named only half of the time
    assert summarize(["none", "a", "a", "b", "b"], [0, 5, 5, 5, 0])[:3] == (0.75, 0.0, 0.5)
    exe, cases = build(), make_cases(N, seed=2)
    job = lambda c: trip(run(exe, protection=1, t_end=0.7, t_rec=0.5, rec_step=10, **c[1]))
    with ThreadPoolExecutor(max(1, os.cpu_count() // 2)) as ex:
        res = list(ex.map(job, cases))
    names, codes = [c[0] for c in cases], [r[0] for r in res]
    early = sum(t < c[1]["t_fault"] for c, (_, t) in zip(cases, res))
    delay = np.array([(t - c[1]["t_fault"]) * 1000 for c, (_, t) in zip(cases, res)])
    print(f"{N} random cases per situation. Columns = fault code (0 = no alarm)\n")
    print(f"{'':11s}" + "".join(f"{c:6d}" for c in range(7)) + "   median delay (ms)")
    for k, s in enumerate(SITUATIONS):
        part = slice(k * N, (k + 1) * N)
        d = delay[part][~np.isnan(delay[part])]
        print(f"{s:11s}" + "".join(f"{codes[part].count(c):6d}" for c in range(7)) + (f"{np.median(d):12.1f}" if len(d) else "           -"))
    found, false, named, meaning = summarize(names, codes)
    print(f"\nFaults detected       {found:6.1%}\nFalse alarms          {false:6.1%}\nFaults named correctly{named:6.1%}   (best reading of the codes: {meaning})")
    print(f"Alarms before the event: {early}")
