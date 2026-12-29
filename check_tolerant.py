"""Does the converter keep running when a current sensor dies? And does this stay quiet in every other situation?"""
import os, sys
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from cases import SITUATIONS, make_cases
from sim import build, run

N, END = 100, 0.9


def job(exe, situation, p, tolerant):
    d = run(exe, protection=1, tolerant=tolerant, t_rec=0.45, t_end=END, rec_step=10, **p)
    t, after = d["t"], d["t"] >= p["t_fault"]
    first = lambda x: t[np.argmax(x > 0)] if (x > 0).any() else np.nan
    late = t > END - 0.1
    ia = d["ia"][late].astype(float)
    spec = np.abs(np.fft.rfft(ia[-10000:]))                          # six grid cycles
    return {"stop": first(d["code"]), "code": d["code"].max(), "switch": first(d["dead"]), "end": d["dead"][-1], "t_fault": p["t_fault"],
            "low": d["m_vdc"][after].min(), "high": d["m_vdc"][after].max(),
            "peak": max(np.abs(d[k][after]).max() for k in ("ia", "ib", "ic")),
            "error": np.sqrt(np.mean((d["i_calc"][late] - ia) ** 2)),
            "thd": np.sqrt((spec[12:300:6] ** 2).sum()) / spec[6]}


if __name__ == "__main__":
    exe = build()
    cases = make_cases(N, int(sys.argv[1]) if len(sys.argv) > 1 else 1001, "units")
    jobs = [(s, p, 1) for s, p in cases] + [(s, p, 0) for s, p in cases if s in ("ia_zero", "none", "sa_open")]
    with ThreadPoolExecutor(os.cpu_count() - 2) as ex:
        res = list(ex.map(lambda j: job(exe, *j), jobs))
    print("situation      calculation  started  kept running  switched over  still at end  after ms   lowest-highest V   peak A   THD    current error A")
    for tolerant, names in ((0, ("none", "ia_zero", "sa_open")), (1, SITUATIONS)):
        for s in names:
            r = [x for x, j in zip(res, jobs) if j[0] == s and j[2] == tolerant and not x["stop"] < x["t_fault"]]
            g = lambda k: np.array([x[k] for x in r])
            wait = (g("switch") - g("t_fault")) * 1000
            print(f"{s:14s} {'on' if tolerant else 'off':11s} {len(r):7d} {np.isnan(g('stop')).sum():13d} {(~np.isnan(wait)).sum():14d} {int(g('end').sum()):13d}"
                  f" {np.nanmedian(wait) if (~np.isnan(wait)).any() else np.nan:9.2f}   {g('low').min():6.0f}-{g('high').max():4.0f} {g('peak').max():12.1f}"
                  f" {np.median(g('thd')):7.1%} {np.median(g('error')) if tolerant else np.nan:10.2f}")
