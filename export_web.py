"""Build the two files the demo page needs: docs/sim.wasm and docs/model.json."""
import base64, json, os, subprocess, sys
os.environ["WINDOW"] = "1600"                      # this network looks at 80 ms. Must be set before train.py is imported
import numpy as np
import torch
from cases import SPREAD
from dataset import DT, T0
from dataset_all import OUT
from repair import CHECKS, DOUBT
from sim import ALL_FAULTS, ROOT, SIGNALS
from train import AGREE, STRIDE, W, Net

FILE = OUT / "net_9600_1_2_80000_1600_keep2.pt"    # of the three trained with KEEP=2: the best one on the validation cases


def b64(a):
    return base64.b64encode(np.asarray(a, dtype="<f4").tobytes()).decode()


if __name__ == "__main__":
    subprocess.run([sys.executable, "-m", "ziglang", "cc", "-target", "wasm32-wasi", "-mexec-model=reactor", "-O2", "-w", "-s", "-DWEB",
                    f"-I{ROOT / 'controller'}", f"-I{ROOT / 'include'}", str(ROOT / "sim.c"), "-o", str(ROOT / "docs/sim.wasm")], check=True)
    saved = torch.load(FILE, map_location="cpu")
    net = Net(len(ALL_FAULTS), saved["width"])
    net.load_state_dict(saved["net"])
    net.eval()
    layers = []
    for k in range(0, len(net.body), 3):       # fold each batch norm into the convolution before it
        conv, bn = net.body[k], net.body[k + 1]
        g = (bn.weight / (bn.running_var + bn.eps).sqrt()).detach()
        layers.append({"inputs": conv.in_channels, "outputs": conv.out_channels, "size": conv.kernel_size[0], "stride": conv.stride[0],
                       "w": b64(conv.weight.detach() * g[:, None, None]), "b": b64((conv.bias.detach() - bn.running_mean) * g + bn.bias.detach())})
    model = {"faults": ALL_FAULTS, "checks": CHECKS, "doubt": DOUBT, "signals": SIGNALS, "window": W, "stride": STRIDE, "agree": AGREE, "limit": saved["limit"], "t0": T0, "dt": DT, "spread": SPREAD,
             "layers": layers, "head": {"w": b64(net.head.weight.detach()), "b": b64(net.head.bias.detach())}}
    (ROOT / "docs/model.json").write_text(json.dumps(model), encoding="utf-8")
    for f in ("sim.wasm", "model.json"):
        print(f, (ROOT / "docs" / f).stat().st_size, "bytes")
