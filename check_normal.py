"""Compare the healthy converter with the PSIM results in power-electronics-study."""
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from sim import build, run


def thd_pf(d, cycles=6, freq=60):
    # Average step: a single difference of two float32 times is too coarse
    step = (float(d["t"][-1]) - float(d["t"][0])) / (len(d["t"]) - 1)
    n = round(cycles / freq / step)
    i, e = d["ia"][-n:].astype(float), d["e_a"][-n:].astype(float)
    a = np.abs(np.fft.rfft(i - i.mean())) ** 2
    rms = np.sqrt((i ** 2).mean())
    return np.sqrt((a.sum() - a[cycles]) / a[cycles]) * 100, (i * e).mean() / rms / np.sqrt((e ** 2).mean())


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as ex:
        exes = [ex.submit(build), ex.submit(build, "nobalance", ("k_np = 5.0;", "k_np = 0.0;"))]
        exe, nobal = [e.result() for e in exes]
        start = ex.submit(run, exe, t_end=0.05)
        normal = ex.submit(run, exe, t_rec=0.69)
        fine = ex.submit(run, exe, t_rec=0.69, substeps=20)
        gap = ex.submit(run, nobal, t_end=8, t_rec=7.9, R_up=1000)
        bal = ex.submit(run, exe, t_end=2, t_rec=1.9, R_up=1000)
        start, normal, fine, gap, bal = [x.result() for x in (start, normal, fine, gap, bal)]
    thd, pf = thd_pf(normal)
    thd2, _ = thd_pf(fine)
    rows = [  # name, simulator, PSIM or note, allowed difference
        ("Output voltage (V)", (normal["v_up"] + normal["v_low"]).mean(), 700, 3),
        ("Current THD (%)", thd, 2.3, 0.5),
        ("Power factor", pf, 0.9997, 0.001),
        ("Start-up current peak (A)", max(np.abs(start[k]).max() for k in ("ia", "ib", "ic")), 148, 8),
        ("No balancing, upper cap (V)", gap["v_up"].mean(), 331, 4),
        ("No balancing, lower cap (V)", gap["v_low"].mean(), 369, 4),
        ("With balancing, gap (V, calculated in the note)", (bal["v_low"] - bal["v_up"]).mean(), 2.6, 0.5),
    ]
    ok = True
    for name, got, want, tol in rows:
        good = abs(got - want) <= tol
        ok &= good
        print(f"{'ok  ' if good else 'FAIL'} {name:50s} {got:9.4f}   expected {want} +- {tol}")
    print(f"     THD with half the time step: {thd2:.4f} (was {thd:.4f})")
    ok &= abs(thd - thd2) < 0.1
    raise SystemExit(not ok)
