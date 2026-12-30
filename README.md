# 🔧 Converter fault diagnosis

When a power converter fails, its protection stops it, but does not say what broke. If a current sensor dies, the screen may say "over-voltage", and the repair starts at the wrong part.

This project tells **which part** failed, from the waveforms the converter's own sensors see. The goal is a shorter search for the cause.

For one fault it already goes further: when the current sensor of phase A dies, the converter **keeps running** on a calculated current. For every fault it says **what to check first**, and it can say **"I do not know this fault"**.

![Demo page: current sensor A is broken, the rules report over-voltage, the network names the sensor and the first check](images/demo.png)

## 🎮 Try it

**[Open the demo](https://songpafoden.github.io/converter-fault-diagnosis/)**, click a part of the circuit to break it, and see who finds the cause. It knows all 16 faults, shows what to check first, and draws the waves of the healthy converter behind the broken one.

The page runs the real controller code and the network inside your browser. There is no server and nothing to install. To run it on your own PC:

```bash
python -m http.server --directory docs
```

Then open http://localhost:8000. Opening `index.html` by double click does not work, because browsers block loading files that way.

## 🔌 The circuit

A Vienna rectifier turns three-phase 380 V AC into 700 V DC. The orange boxes are the parts the simulator can break.

![Vienna rectifier with the parts that can break](docs/circuits/vienna-faults.svg)

## 📊 Result

| Test | Rules: right part | Network: right part | Rules: false alarms | Network: false alarms |
|---|---|---|---|---|
| Every converter identical, normal conditions | 48 % | **85 %** | 0 % | 0 % |
| Whole operating range, noise 2x | 51 % | **86 %** | 0 % | 0 % |
| Loads and grid voltages never trained | 49 % | **86 %** | 0 % | 0.4 % |
| Every converter different, noise 1x to 3x | 52 % | **86 %** | 0 % * | 0.2 % |
| 1.5x the difference used in training, noise 2x | 53 % | **85 %** | 0 % * | 0 % |

Network numbers are the average of three trainings. It has 13,575 parameters and sees only the six sensor values, sampled at 20 kHz.

\* Not counted here: the rules stopped 72 of 900 and 231 of 900 converters **during start-up**, almost always with code 4, before any fault. See below.

- The network names five of the six faults almost every time, after about 14 ms.
- It misses most worn capacitors (5 to 19 % found). A separate health check finds them.
- The rules often stop the converter in 1 to 4 ms. The network **explains** a fault and does not replace the protection.

### Health check for the capacitors

`capacitor.py` looks at the 180 Hz part of the total voltage. It cancels when both capacitors are equal, and a rest stays when one is worn. The result is compared with a first measurement when the converter was new.

| Averaged over | Typical error of the capacity | Worn capacitors found | False alarms |
|---|---|---|---|
| 2 s | 10.8 % | 14 of 40 | 0 of 40 |
| 5 s | 6.5 % | 36 of 40 | 1 of 40 |
| 10 s | 5.0 % | 37 of 40 | 1 of 40 |
| 20 s | 3.2 % | **39 of 40** | 1 of 40 |

Capacitors wear over years, so 20 seconds is no problem.

## 🏃 Keep running with a dead current sensor

The controller knows the voltages and its own switch commands, so it can calculate the current all the time. When the sensor of phase A reads 0 and disagrees with the calculation, the controller uses the calculated value instead (`tolerant.h`).

90 converters, each with different parts and sensors, that were not used to tune this:

| | Without | With |
|---|---|---|
| Kept running | 0 of 90 | **90 of 90** |
| Output voltage (target 700 V) | 466 to 941 V, then stopped | 693 to 707 V |
| Highest current | 151 A | 10.6 A |
| Current distortion (1.4 % when healthy) | - | 2.8 % |

- It switches over about 0.11 ms after the fault.
- The first version kept running too, but with 10.7 % distortion. The cause was the voltage sensors: they are up to 1 % wrong, and the calculation adds that error up. Now it learns the error while the current sensor still works.
- It never switched over by mistake in 364 cases without a sensor or switch fault (healthy, load step, grid dip, worn capacitor). With a wrong capacitor voltage sensor it did once in 93 cases, and with a switch that never turns on once in 93, for a short time.
- Not solved: a dead grid voltage sensor and a shorted switch still stop the converter. With a switch that never turns on, 76 of 93 keep running with or without this, but the voltage can fall to 461 V.

**Harder conditions** (dirty grid, load steps, voltage dips): 186 of 186 kept running, and 0 of 191 without it.

**The network must still find the dead sensor.** While the converter keeps running, the waves look different from every training case. A network that had never seen this found 0 to 6 % of the dead sensors. With 42,616 more training cases from converters that keep running, it finds **100 %**, after about 16 ms. The price: 88.6 % instead of 89.7 % right parts on converters without this function (averages of three trainings).

On the way I found a mistake of my own: the simulator first recorded the calculated current in the place of the dead sensor, so the fault seemed to vanish. The tables on this page are not affected, because this function was off there.

To see it, tick "Keep running on a calculated current" on the demo page. It is simulation only.

## 📈 More faults and more data

The table above has six faults. The next test has **16**: phases B and C, the total voltage sensor, the lower capacitor, and current sensors that read 5 to 40 % wrong. The conditions are harder too: a dirty grid (harmonics, unequal phases, changing frequency), and load steps or voltage dips close to the fault.

I simulated 182,400 cases to train on. 170,051 were usable, because the others stopped during start-up. Every network got the same number of training steps.

| Training cases | Network size | Right part | Outside the training range |
|---|---|---|---|
| 5,333 | 773,137 numbers | 86.7 % | 85.4 % |
| 21,248 | 773,137 | 87.8 % | 86.6 % |
| 85,093 | 773,137 | **89.7 %** | 88.9 % |
| 170,051 | 773,137 | 89.6 % | 88.9 % |
| 170,051 | **14,225** | 87.9 % | 87.0 % |
| *Six rules* | - | *21.0 %* | *21.7 %* |

Averages of three trainings with 20,000 steps. False alarms stayed below 0.1 %. The rules can name few of these 16 faults, because they were never made for that.

Then I trained four times longer (80,000 steps), and also with a longer look at the waves:

| Training cases | Network size | Looks at | Right part | Outside the training range |
|---|---|---|---|---|
| 85,093 | 773,137 numbers | 40 ms | 88.8 % | 88.4 % |
| 170,051 | 773,137 | 40 ms | 90.0 % | 89.4 % |
| 170,051 | 773,137 | 80 ms | **90.4 %** * | 89.8 % |
| 170,051 | **14,225** | 40 ms | 87.9 % | 86.9 % |
| 170,051 | **14,225** | 80 ms | 89.7 % | 88.7 % |

\* Two trainings, all others three. False alarms: 0.11 % at most.

- **More time alone does not help.** With 85,093 cases the large network got worse (89.7 to 88.8 %), a sign that it learned the cases by heart. With 170,051 cases it gained a little (89.6 to 90.0 %). The first three trainings with 40 ms ranged from 89.6 to 90.7 %, so differences of one point are partly luck.
- **A longer look helps the small network most.** With 80 ms it is within one point of a network 54 times its size, so it is the one to try on a chip.
- 12 of the 16 faults are named almost every time. Weak are current sensors that read wrong (84 to 88 % with 80 ms) and worn capacitors (29 to 38 %). The capacitors still need the health check above.

## 🧰 What to check first

A name alone does not repair anything. `repair.py` turns the network's answer into an order of checks: the best chance per minute goes first. For a dead current sensor it prints:

```text
1. Current sensor A (98%, 10 min). Compare the reading of phase A with a clamp meter.
```

1,635 converters that the protection had stopped, with the 16 faults and the hard conditions above:

| Order of the checks | Average time to the broken part | 9 of 10 found within | First check was right |
|---|---|---|---|
| Quickest check first | 47 min | 100 min | 12 % |
| By the fault code | 32 min | 70 min | 33 % |
| **By the network** | **12 min** | **20 min** | **100 %** |

- The fault code gets its best possible order here, from 1,200 training cases per situation.
- Including faults that did not stop the converter (2,971 cases), it is 42 min by the code and 15 min by the network.
- The minutes per check are my estimates: 5 for a voltage sensor, 10 for a current sensor, 20 for a switch, 25 for the capacitors. With each one changed to between half and double, the network still saved 51 to 61 % of the time.
- 100 % is too good for real life. It assumes that a check always shows the fault, and that the fault is one of the 16. The next part tests the second assumption.

## ❓ "I do not know this fault"

The network always picks one of its 16 faults, also when the real one is new. With a bad contact at current sensor A, it blamed a voltage sensor with 98 %. So `unknown.py` takes a second look: do the waves resemble the training cases of the named fault? If not, the answer is "unknown", and the guide starts with fuses, plugs and wires.

Seven faults that were never trained, 100 simulated cases each, average of three networks:

| New fault | Says "unknown" | Sent to a wrong part: before | Now |
|---|---|---|---|
| Current sensor: bad contact | 99 % | 79 % | 0 % |
| Current sensor: stuck at one value | 88 % | 26 % | 0 % |
| Current sensor: constant offset | 87 % | 50 % | 1 % |
| Dead sensor and broken switch together | 37 % | 1 % | 0 % |
| Upper capacitor leaks | 34 % | 51 % | 48 % |
| Blown fuse in phase C | 32 % | 100 % | 68 % |
| Shorted turns in an inductor | 0 % | 100 % | 100 % |
| **Average** | **54 %** | **58 %** | **31 %** |

- The price: 2.5 % of the known faults are called unknown.
- A blown fuse still looks like a broken switch of the same phase. I tried the rule "this phase carries no current". It does not work: the converter stops 3 to 10 ms after the fuse blows, and with a broken switch the phase is silent just as long. So the guide now says to test the fuse of that phase **before** the switch. The numbers in the table do not count this.
- Shorted turns hardly change what the sensors see, and the converter keeps running.
- What helped most was looking at the last 40 ms **before** the converter stopped. Later the waves only show an output that runs empty.
- I saw all seven faults while building this. The numbers are from new converters, but not from faults that were new to me.

## 🔍 What went wrong on the way

1. **False alarms outside the training range.** The first network scored 92 to 95 % on normal conditions, but raised false alarms in up to 23 % of the cases outside its range. Doubling only the noise gave 22 false alarms in 60 healthy runs. At 600 ohm it called 19 of 20 healthy runs "switch never turns on", because a light load also keeps the current near zero for longer. Training now covers 150 to 600 ohm and noise from 1x to 3x. On 279 healthy converters at noise 3x, false alarms went from 36 to 2.
2. **Every converter was identical.** Real parts differ. Now each case has its own inductors, capacitors (up to 10 % off) and sensors (up to 1 % off, plus an offset).
3. **More data did not help at first.** With the first six faults I trained with 100, 400 and 1,200 converters per situation. Five faults were already near 100 %, and the worn capacitor stayed at 4 to 16 %. The signal is hidden in the noise within 40 ms. Knowing the circuit helped where more data did not, and that became the health check. With 16 faults and harder conditions, more data did help (see above).
4. **Good converters that do not start.** When the two capacitors differ by more than about 12 %, they charge unevenly. The balancing control needs about 0.1 s to fix that, but rule 4 stops the converter first. In the first simulation 8 % of the good converters never started. Now `check_startup.py` lets rule 4 begin 0.1 s after power-on: under the harder conditions, 16 of 400 good converters did not start before, and 0 of 400 now. With 1.5x the spread it is 90 before and 27 now, stopped mostly by rule 5. No capacitor passed 406 V meanwhile (rule 3 stops at 420 V). The demo page uses this, the tables above do not.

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
| `dataset.py` | Simulates 20,700 cases and saves the sensor signals |
| `train.py` | Trains with little and much data, three times each, and compares with the rules |
| `check_noise.py` | Counts false alarms on 300 healthy converters at noise 3x |
| `tolerant.h` | Calculates the current and replaces a dead sensor |
| `check_tolerant.py` | Counts how many converters keep running, with and without it |
| `check_startup.py` | Tests a later start of rule 4, so that good converters are not stopped at power-on |
| `check_phases.py` | Checks that faults in phases B and C match those in phase A |
| `dataset_all.py` | Simulates the 16 faults under harder conditions (13 GB, continues after a stop) |
| `train_all.py` | Trains on different amounts of that data |
| `repair.py` | Order of the checks, and how much time it saves |
| `unknown.py` | Tests the answer "I do not know this fault" |
| `capacitor.py` | Health check for the capacitors |
| `export_web.py` | Compiles the simulator to WebAssembly and saves the network for the browser |
| `check_web.py` | Compares the browser version with Python on 76 cases (needs Node) |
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
.venv\Scripts\python check_noise.py
.venv\Scripts\python capacitor.py
```

Keep running, and the larger training:

```bash
.venv\Scripts\python check_phases.py
.venv\Scripts\python check_startup.py 4005
.venv\Scripts\python check_tolerant.py 7007
.venv\Scripts\python dataset_all.py 8
.venv\Scripts\python train_all.py 20000 300:8 1200:8 4800:8 9600:8 9600:1:0 9600:1:1 9600:1:2
.venv\Scripts\python train_all.py 80000 4800:8:0 4800:8:1 4800:8:2 9600:8:0 9600:8:1 9600:8:2 9600:1:0 9600:1:1 9600:1:2
.venv\Scripts\python repair.py
.venv\Scripts\python unknown.py 9301
```

`dataset_all.py 8` needs about 2 hours and 13 GB of disk. The first `train_all.py` line needs about 19 minutes, the longer trainings a few hours together.

The two networks with the 80 ms look, in PowerShell. The second one is on the demo page:

```powershell
$env:WINDOW = 1600
.venv\Scripts\python train_all.py 80000 9600:8:0 9600:8:1 9600:1:0 9600:1:1 9600:1:2
.venv\Scripts\python dataset_all.py 8 2
$env:KEEP = 2
.venv\Scripts\python train_all.py 80000 9600:1:0 9600:1:1 9600:1:2
```

`export_web.py` and `check_web.py` need these networks.

The first build takes about a minute. No PSIM and no separate C compiler are needed. On my 12-thread PC, `dataset.py` takes about 13 minutes, `capacitor.py` 3 minutes, and `train.py` about 4 minutes with an RTX 5060 Ti.

## 🗺️ Next circuits

Only the Vienna rectifier works today. These are plans, in this order:

| | Circuit | Why this one | What exists | What is missing |
|---|---|---|---|---|
| ✅ | [Vienna rectifier](docs/circuits/vienna-faults.svg) | Three levels, only three switches | Everything on this page | Keep running with a dead sensor in phase B |
| 1 | [Three-phase 2-level rectifier](docs/circuits/three-phase-2level.svg) | Same grid, load and inductors, but six switches: does the method carry over? | [Controller](https://github.com/songpafoden/power-electronics-study/blob/main/code/three_phase_2level.c) | Power circuit model, faults, training |
| 2 | [Single-phase boost PFC](docs/circuits/boost-pfc.svg) | One switch and three sensors: is that enough to find the part? | [Controller](https://github.com/songpafoden/power-electronics-study/blob/main/code/single_phase_boost_pfc.c) | Power circuit model, faults, training |
| 3 | [Buck converter](docs/circuits/buck.svg) | Small enough to build, so it could give the first **measured** data | [Controller](https://github.com/songpafoden/power-electronics-study/blob/main/code/converter_control.c) | Model, faults, training, a real board |
| 4 | Three-level NPC inverter | [Measured fault data](https://dx.doi.org/10.21227/fqd8-sn15) from a laboratory is published (login needed) | Nothing yet | Controller, model, faults, training |

## ⚠️ Limits

- Everything is simulation. Nothing here was measured on hardware.
- Diodes, switches and inductors are ideal, and the sensors have no delay. Real inductors saturate, so real fault currents would differ.
- The health check sees only a difference between the two capacitors. If both wear equally, it is blind. It was tested on 40 converters, with a steady load during each measurement.
- The network was trained and tested on the same simulator. A real converter would need new data.
- I tried one kind of network only, and did not compare it with simpler models.
- High grid voltage (above 1.08x) with a very light load is not tested, because the start-up charge already stops the converter there.
- The noise (0.05 A, 0.5 V) and the ranges and part differences in `cases.py` are my assumptions.
- The note does not say how rule 5 measures the current error. I used the length of the dq error.
- Only one fault happens at a time. The first table has sensor and switch faults only in phase A.
- The converter keeps running only when the current sensor of phase A reads 0, not when it reads a wrong value.
- The harder conditions (`make_hard_cases`) are my assumptions too.
- The circuit and numbers come from my public study notes only.
