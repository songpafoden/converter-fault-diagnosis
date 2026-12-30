"""Build the simulator and run cases from Python."""
import subprocess, sys, tempfile
from pathlib import Path
import numpy as np

ROOT = Path(__file__).parent
SIGNALS = ["t", "m_vab", "m_vbc", "m_ia", "m_ib", "m_vdc", "m_vup",  # m_ = what the sensor reads
           "e_a", "ia", "ib", "ic", "v_up", "v_low", "theta", "code", "i_calc", "dead", "ib_calc"]  # what really happens
FAULTS = ["none", "ia_zero", "vab_zero", "vup_gain", "sa_open", "sa_short", "cup_loss"]  # same order as sim.c
# FAULTS is what the network on the demo page knows. ALL_FAULTS adds phases B and C, for train_all.py
ALL_FAULTS = FAULTS + ["ib_zero", "vbc_zero", "vdc_gain", "sb_open", "sc_open", "sb_short", "sc_short", "clow_loss", "ia_gain", "ib_gain"]
# Never trained: unknown.py tests whether the network admits that it does not know them
NEW_FAULTS = ["ia_stuck", "up_leak", "ia_offset", "ia_loose", "la_short", "fuse_c", "two_faults"]


def build(name="sim", replace=None):
    """Compile sim.c. `replace` = (old, new) text for a test build of the controller."""
    out = ROOT / "build"
    out.mkdir(exist_ok=True)
    code = (ROOT / "controller/vienna_rectifier.c").read_text(encoding="utf-8")
    if replace:
        assert code.count(replace[0]) == 1, replace
        code = code.replace(*replace)
    src = out / name
    src.mkdir(exist_ok=True)
    (src / "vienna_rectifier.c").write_text(code, encoding="utf-8")
    exe = out / f"{name}.exe"
    subprocess.run([sys.executable, "-m", "ziglang", "cc", "-O2", "-w", f"-I{src}", f"-I{ROOT / 'include'}", f"-I{ROOT}",
                    str(ROOT / "sim.c"), "-o", str(exe), "-lm"], check=True)
    return exe


def run(exe, fault="none", **params):
    """Run one case and return {signal name: array}."""
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "out.bin"
        args = [f"{k}={v}" for k, v in {"fault": (ALL_FAULTS + NEW_FAULTS).index(fault), **params}.items()]
        r = subprocess.run([str(exe), str(path), *args], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"{fault} {params}: {r.stderr.strip()}")
        data = np.fromfile(path, dtype=np.float32).reshape(-1, len(SIGNALS))
    return dict(zip(SIGNALS, data.T))
