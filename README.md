# 🔧 Converter fault diagnosis

Goal: tell **which part** of a power converter failed, from the waveforms its own sensors see.

![Demo page: one sensor fails, the rules report over-voltage, the network names the sensor](images/demo.png)

## 🎮 Try it

**[Open the demo](https://songpafoden.github.io/converter-fault-diagnosis/)**, pick a fault, and see who finds the cause.

The page runs the real controller code and the network inside your browser. There is no server and nothing to install. To run it on your own PC:

```bash
python -m http.server --directory docs
```

Then open http://localhost:8000. Opening `index.html` by double click does not work, because browsers block loading files that way.

## 📊 Result

| Test (900 cases each) | Rules: right part | Network: right part | Rules: false alarms | Network: false alarms |
|---|---|---|---|---|
| Normal conditions | 48 % | **88 %** | 0 % | 0 % |
| Whole operating range, noise x2 | 51 % | **89 %** | 0 % | 0.2 % |
| Loads and grid voltages never trained | 49 % | **88 %** | 0 % | 0.6 % |

Network numbers are the average of three trainings (86 to 90 %). It has 13,575 parameters and sees only the six sensor values, sampled at 20 kHz.

- It names five of the six faults almost every time.
- The sixth, a worn capacitor, is found in only about a third of the cases (32 of 100 in the first training). The signal is close to the noise.
- It needs about 14 ms. The rules often stop the converter in 1 to 4 ms, so the network **explains** a fault and does not replace the protection.

## 🔍 What went wrong first

The first network scored 92 to 95 % on normal conditions, but raised false alarms in **up to 23 %** of the cases outside its training range.

1. **Noise.** Doubling only the noise gave 22 false alarms in 60 healthy runs. Training now mixes noise from 1x to 3x.
2. **Light load.** One of three networks still failed. At 600 ohm it called 19 of 20 healthy runs "switch never turns on", because a light load also keeps the current near zero for longer. Training now covers 150 to 600 ohm, not only 180 to 400.

The price is a lower score on worn capacitors. After each change I scored on new random cases, not on the ones that showed the problem.

## ⚡ What each fault looks like

![Currents and capacitor voltages for each fault](faults.png)

## 🛡️ The baseline: six protection rules

The rules come from my [protection note](https://github.com/songpafoden/power-electronics-study/blob/main/04-protection.md). 100 random cases per row, with sensor noise and changing load and grid voltage. Each cell counts the fault code that came first:

| Situation | 0 none | 1 over-current | 2 over-voltage | 3 capacitor | 4 imbalance | 5 sensor | 6 grid |
|---|---|---|---|---|---|---|---|
| Nothing wrong | 100 | | | | | | |
| Load changes | 100 | | | | | | |
| Grid voltage drops 5 to 13 % | 100 | | | | | | |
| Current sensor reads 0 | | 40 | 28 | | 2 | 30 | |
| Grid voltage sensor reads 0 | | | | | | 63 | 37 |
| Upper capacitor sensor off by 3 to 15 % | **32** | 6 | | | 62 | | |
| Switch never turns on | **78** | | | | | 22 | |
| Switch never turns off | | 98 | | | | 2 | |
| Upper capacitor down to 40 to 80 % | **100** | | | | | | |

- Faults detected: **65 %**
- False alarms: **0 %**
- Right part named: **48 %**, even when each code is read in the way that suits it best

The rules were made to stop the converter, not to find the broken part. That is the gap this project works on.

## 📁 What is here

| File | What it does |
|---|---|
| `controller/vienna_rectifier.c` | Controller from [power-electronics-study](https://github.com/songpafoden/power-electronics-study), unchanged |
| `sim.c` | Power circuit around that controller, and the faults |
| `sim.py` | Builds and runs the simulator from Python |
| `check_normal.py` | Compares the healthy converter with the PSIM results |
| `check_faults.py` | Injects each fault and draws `faults.png` |
| `check_rules.py` | Repeats the PSIM fault tests of the note |
| `cases.py` | Random operating conditions, shared by the rules and the AI |
| `score_rules.py` | Measures the rule table above |
| `dataset.py` | Simulates 7,200 cases and saves the sensor signals |
| `train.py` | Trains the network three times and compares it with the rules |
| `export_web.py` | Compiles the simulator to WebAssembly and saves the network for the browser |
| `check_web.py` | Compares the browser version with Python on 72 cases (needs Node) |
| `docs/` | The demo page |

## ▶️ Run it (Windows)

```bash
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python check_normal.py
.venv\Scripts\python check_faults.py
.venv\Scripts\python check_rules.py
.venv\Scripts\python score_rules.py
.venv\Scripts\python dataset.py
.venv\Scripts\python train.py
.venv\Scripts\python export_web.py
.venv\Scripts\python check_web.py
```

The first build takes about a minute. No PSIM and no separate C compiler are needed. On my 12-thread PC, `dataset.py` takes about 4.5 minutes, and `train.py` about 30 seconds with an RTX 5060 Ti.

## ⚠️ Limits

- Everything is simulation. Nothing here was measured on hardware.
- Diodes, switches and inductors are ideal, and the sensors have no delay. Real inductors saturate, so real fault currents would differ.
- With noise 3x my assumption, the network raised a false alarm in 12 of 150 healthy runs (8 %). At 2x it was 1 of 150. The demo stops at 2x.
- The network was trained and tested on the same simulator. A real converter would need new data.
- I tried one kind of network only, and did not compare it with simpler models.
- High grid voltage (above 1.08x) with a very light load is not tested, because the start-up charge already stops the converter there.
- The noise (0.05 A, 0.5 V) and the ranges in `cases.py` are my assumptions.
- The note does not say how rule 5 measures the current error. I used the length of the dq error.
- Sensor and switch faults are only in phase A, and only one fault happens at a time.
- The circuit and numbers come from my public study notes only.
