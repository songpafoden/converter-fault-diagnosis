"""The three phases are equal, so the same fault one third of a grid cycle later in phase B must look the same as in A."""
import numpy as np
from sim import build, run

exe, third, step = build(), 1 / 180, 1e-5
cases = {"open": ("sa_open", "sb_open", "sc_open"), "short": ("sa_short", "sb_short", "sc_short")}
for kind, names in cases.items():
    wave = []
    for k, name in enumerate(names):
        d = run(exe, name, t_fault=0.5 + k * third, t_rec=0.49, t_end=0.55, rec_step=10)
        t = np.arange(0.5, 0.525, step) + k * third
        wave.append(np.interp(t, d["t"], d[("ia", "ib", "ic")[k]]))
    size = np.abs(wave[0]).max()
    for name, w in zip(names[1:], wave[1:]):
        error = np.sqrt(np.mean((w - wave[0]) ** 2)) / size
        assert error < 0.05, (name, error)
        print(f"ok   {name} is {names[0]} shifted, difference {error:.1%} of the peak")
# mirrored capacitors: losing the lower one must open the same gap ripple as losing the upper one
ripple = []
for name in ("cup_loss", "clow_loss"):
    d = run(exe, name, t_rec=0.6, t_end=0.7, rec_step=10)
    ripple.append(np.ptp(d["v_up"] - d["v_low"]))
assert abs(ripple[0] / ripple[1] - 1) < 0.1, ripple
print(f"ok   cup_loss and clow_loss, gap ripple {ripple[0]:.2f} V and {ripple[1]:.2f} V")
healthy = run(exe, t_rec=0.5, t_end=0.6, rec_step=10)
for name in ("ib_zero", "vbc_zero", "vdc_gain"):
    d = run(exe, name, severity=0.9, t_rec=0.5, t_end=0.6, rec_step=10)
    assert np.abs(d["ib"] - healthy["ib"]).max() > 0.5, name
    print(f"ok   {name} changes the currents")
