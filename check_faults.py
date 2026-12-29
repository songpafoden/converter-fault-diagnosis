"""Inject every fault at 0.5 s, check that it acts only after that, and draw the waveforms."""
from concurrent.futures import ThreadPoolExecutor
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from sim import FAULTS, build, run

TITLE = {"none": "No fault", "ia_zero": "Current sensor A reads 0", "vab_zero": "Grid voltage sensor AB reads 0",
         "vup_gain": "Upper capacitor sensor reads 90 %", "sa_open": "Switch A never turns on",
         "sa_short": "Switch A never turns off", "cup_loss": "Upper capacitor at 50 %"}
SEVERITY = {"vup_gain": 0.9, "cup_loss": 0.5}

if __name__ == "__main__":
    exe = build()
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda f: run(exe, f, t_rec=0.45, t_end=0.7, severity=SEVERITY.get(f, 1)), FAULTS))
    healthy = res[0]
    before = healthy["t"] < 0.4999
    fig, ax = plt.subplots(len(FAULTS), 3, figsize=(15, 2.1 * len(FAULTS)), sharex=True, layout="constrained")
    print(f"{'fault':10s} {'peak A in 3 ms':>15s} {'peak A later':>13s} {'Vdc':>7s} {'Vup-Vlow':>9s} {'gap ripple':>11s}")
    for row, (f, d) in enumerate(zip(FAULTS, res)):
        i = np.abs([d["ia"], d["ib"], d["ic"]]).max(0)
        gap = d["v_up"] - d["v_low"]
        first, late = (d["t"] >= 0.5) & (d["t"] < 0.503), d["t"] > 0.65
        print(f"{f:10s} {i[first].max():15.1f} {i[late].max():13.1f} {(d['v_up'] + d['v_low'])[late].mean():7.1f} "
              f"{gap[late].mean():9.2f} {np.ptp(gap[late]):11.2f}")
        for k in healthy:
            assert np.array_equal(d[k][before], healthy[k][before]), f"{f} changed {k} before the fault"
        if row:
            assert any(np.abs(d[k] - healthy[k]).max() > 0.1 for k in healthy if k != "t"), f"{f} had no effect"
        s = slice(None, None, 20)
        t = (d["t"][s] - 0.5) * 1000
        for k, c in zip(("ia", "ib", "ic"), ("#257de0", "#f47230", "#00b894")):
            ax[row, 0].plot(t, d[k][s], c, lw=0.8, label=k)
        ax[row, 1].plot(t, d["m_ia"][s], "#257de0", lw=0.8)
        ax[row, 2].plot(t, d["v_up"][s], "#257de0", lw=1, label="upper")
        ax[row, 2].plot(t, d["v_low"][s], "#f47230", lw=1, label="lower")
        ax[row, 0].set_ylabel(TITLE[f].replace(" reads", "\nreads").replace(" never", "\nnever"), fontsize=9)
        for a in ax[row]:
            a.axvline(0, color="#191919", ls=":", lw=0.8)
            a.set_xlim(-30, 100)
    for a, title in zip(ax[0], ("Real phase currents (A)", "What current sensor A reports (A)", "Real capacitor voltages (V)")):
        a.set_title(title, fontsize=11)
    ax[0, 0].legend(ncol=3, fontsize=8, loc="lower left")
    ax[0, 2].legend(ncol=2, fontsize=8, loc="lower left")
    for a in ax[-1]:
        a.set_xlabel("ms after the fault")
    fig.savefig("faults.png", dpi=90)
    print("ok   faults act only after 0.5 s; picture saved as faults.png")
