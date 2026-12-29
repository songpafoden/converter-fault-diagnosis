"""False alarms of the network on 300 healthy converters with the highest noise. Optional argument: another net.pt."""
import os, sys
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import torch
from cases import NOISE, make_cases
from dataset import simulate
from sim import ROOT, build
from train import DEV, Net, first_alarm, predict

if __name__ == "__main__":
    exe = build()
    cases = [(s, {**p, **{k: 3 * v for k, v in NOISE.items()}}) for s, p in make_cases(300, 727, "units") if s == "none"]
    with ThreadPoolExecutor(os.cpu_count() - 2) as ex:
        x, code, t = zip(*ex.map(lambda c: simulate(exe, c), cases))
    ran = ~(np.array(t) < [p["t_fault"] for _, p in cases])        # leave out start-up trips
    x = {"x": torch.tensor(np.stack(x)[ran], device=DEV)}
    print(f"noise 3x, {ran.sum()} healthy converters: rules {(np.array(code)[ran] > 0).sum()} false alarms")
    for path in sys.argv[1:] or ["build/net.pt"]:
        saved = torch.load(ROOT / path)
        net = Net().to(DEV)
        net.load_state_dict(saved["net"])
        print(f"{path}: {(first_alarm(*predict(net.eval(), x), saved['limit'])[0] > 0).sum()} false alarms")
