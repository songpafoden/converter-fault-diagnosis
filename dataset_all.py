"""Data for train_all.py: every fault, realistic conditions (make_hard_cases). Saved in blocks, so a stopped run continues where it was.
About 11 minutes and 1.6 GB per training block. Usage: dataset_all.py [number of training blocks] [blocks with a controller that replaces a dead sensor]"""
import os, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from cases import ALL_SITUATIONS, make_hard_cases
from dataset import simulate
from sim import ROOT, build

OUT, BLOCK = ROOT / "build/hard", 1200
SETS = {"val": (100, 9103, False), "test": (200, 9101, False), "far": (200, 9102, True)}   # cases, seed, outside the training range
KEEP_SETS = {"keep_val": (100, 9203, False), "keep_test": (200, 9201, False)}                 # with tolerant.h switched on


def make(exe, name, n, seed, far, tolerant=0):
    if (OUT / f"{name}.npz").exists():
        return print(f"{name}: already there")
    start, cases = time.time(), [(s, {**p, "tolerant": tolerant}) for s, p in make_hard_cases(n, seed, far)]
    x, code, t = None, np.zeros(len(cases)), np.zeros(len(cases))
    with ThreadPoolExecutor(max(1, os.cpu_count() - 2)) as ex:
        for k, (a, c, s) in enumerate(ex.map(lambda c: simulate(exe, c), cases)):
            if x is None:
                x = np.lib.format.open_memmap(OUT / f"{name}.npy", "w+", np.float16, (len(cases), *a.shape))
            x[k], code[k], t[k] = a, c, s
    x.flush()
    # written last: the block counts only when this file exists
    np.savez(OUT / f"{name}.npz", code=code, t_code=t, t_fault=[c[1]["t_fault"] for c in cases],
             situation=[ALL_SITUATIONS.index(c[0]) for c in cases])
    print(f"{name}: {len(cases)} cases in {time.time() - start:.0f} s", flush=True)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    exe = build("dataset_all")                          # own name: other checks may rebuild sim.exe meanwhile
    for name, setting in SETS.items():
        make(exe, name, *setting)
    for b in range(int(sys.argv[1]) if len(sys.argv) > 1 else 8):
        make(exe, f"train{b}", BLOCK, 20_000 + b, False)
    if len(sys.argv) > 2:
        for name, setting in KEEP_SETS.items():
            make(exe, name, *setting, tolerant=1)
        for b in range(int(sys.argv[2])):
            make(exe, f"keep{b}", BLOCK, 30_000 + b, False, tolerant=1)
