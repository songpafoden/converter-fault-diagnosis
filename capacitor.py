"""How much capacity does the upper capacitor have left? A slow health check, separate from the network.

Both capacitors carry the same 180 Hz current, in opposite directions. If they are equal, the 180 Hz parts cancel
in the total voltage. If one is worn, a rest stays. The rest divided by the 180 Hz part of the gap is
    a = (C_low - C_up) / (C_low + C_up),    so    C_up / C_low = (1 - a) / (1 + a).
New parts are not equal either, so the result is compared with a first measurement when the converter was new.
"""
import os, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from cases import RANGES, make_cases
from sim import build, run

SECONDS = (2, 5, 10, 20)
START = 0.3                     # the start-up is over
UNITS, CALIBRATE = 60, 20       # the first 20 converters set the alarm level, the other 40 are the test


def ratio(d, seconds):
    """C_up / C_low from the sensor values. The angle comes from the controller, so the grid frequency may drift."""
    n = round(seconds * 20000)
    vdc, vup, w = d["m_vdc"][-n:].astype(float), d["m_vup"][-n:].astype(float), np.hanning(n)
    turn = w * np.exp(-3j * d["theta"][-n:].astype(float))
    part = lambda x: ((x - np.average(x, weights=w)) * turn).sum()
    a = (part(vdc) / part(2 * vup - vdc)).real
    return (1 - a) / (1 + a)


def measure(exe, p):
    d = run(exe, t_rec=START, t_end=START + max(SECONDS), rec_step=50, **p)
    return [ratio(d, s) for s in SECONDS]


if __name__ == "__main__":
    # self-check of the formula: C_up at 80 % of C_low, no noise
    angle = 2 * np.pi * 60 * np.arange(40000) / 20000
    up, low = 0.1 / 0.8 * np.cos(3 * angle), -0.1 * np.cos(3 * angle)
    assert abs(ratio({"m_vdc": 700 + up + low, "m_vup": 350 + up, "theta": angle}, 2) - 0.8) < 1e-6

    exe, start, r = build(), time.time(), np.random.default_rng(31)
    units = [c[1] for c in make_cases(UNITS, 919, "units") if c[0] == "none"]
    left = r.uniform(0.4, 0.8, UNITS)
    jobs = []
    for u, s in zip(units, left):
        for wear in (1.0, 1.0, s):                          # when new, later and still good, later and worn
            jobs.append({**u, "k_up": u["k_up"] * wear, "R": r.uniform(*RANGES["units"][0][0]), "seed": int(r.integers(1, 2**31))})
    with ThreadPoolExecutor(os.cpu_count() - 2) as ex:
        m = np.array(list(ex.map(lambda p: measure(exe, p), jobs))).reshape(UNITS, 3, len(SECONDS))
    good, worn = m[:, 1] / m[:, 0], m[:, 2] / m[:, 0]       # estimated capacity left
    test = np.arange(UNITS) >= CALIBRATE
    print(f"{UNITS} converters, 3 measurements each, {time.time() - start:.0f} s. Noise 1x to 3x, load 150 to 600 ohm\n")
    print("averaged over   typical error   alarm below   false alarms   worn found   40-60 % left   60-80 % left")
    for k, s in enumerate(SECONDS):
        level = good[~test, k].min() - 0.01
        hit = worn[:, k] < level
        err = np.abs(np.concatenate([good[test, k] - 1, worn[test, k] - left[test]]))
        very = test & (left < 0.6)
        print(f"{s:8d} s {np.median(err):15.1%} {level:13.0%} {(good[test, k] < level).sum():10d}/{test.sum()} {hit[test].sum():9d}/{test.sum()}"
              f" {hit[very].sum():12d}/{very.sum()} {hit[test & ~very].sum():12d}/{(test & ~very).sum()}")
    np.savez(exe.parent / "capacitor.npz", good=good, worn=worn, left=left, noise=[u["noise_v"] for u in units])
