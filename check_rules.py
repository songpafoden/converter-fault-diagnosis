"""Repeat the PSIM fault tests of the protection note. The expected codes come from that note."""
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from sim import build, run


def trip(d):
    """Fault code and the time it was set (NaN when nothing tripped)."""
    on = np.flatnonzero(d["code"])
    return (int(d["code"][on[0]]), float(d["t"][on[0]])) if len(on) else (0, float("nan"))


if __name__ == "__main__":
    exe = build()
    tests = [  # name, expected code, executable, settings
        ("No fault", 0, exe, {}),
        ("Over-voltage (target set to 800 V)", 2, build("overvolt", ("v_target = 700.0;", "v_target = 800.0;")), {}),
        ("Balancing sign reversed", 4, build("reversed", ("k_np = 5.0;", "k_np = -5.0;")), {}),
        ("Current sensor failure", 5, exe, {"fault": "ia_zero"}),
        ("Grid voltage sensor failure", 5, exe, {"fault": "vab_zero"}),
    ]
    with ThreadPoolExecutor(5) as ex:
        res = list(ex.map(lambda x: run(x[2], protection=1, t_end=1.0, rec_step=10, **x[3]), tests))
    ok = True
    for (name, want, *_), d in zip(tests, res):
        code, t = trip(d)
        ok &= code == want
        print(f"{'ok  ' if code == want else 'FAIL'} {name:36s} code {code}, expected {want}   at {t:.4f} s")
    raise SystemExit(not ok)
