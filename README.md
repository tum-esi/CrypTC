# CrypTC artifacts

This package reproduces every quantitative result of the paper
*CrypTC: Defending Railway Track Circuits Against Safety-Critical Electrical
Injection Attacks*: the ngspice simulation campaign behind Fig. 5, the
channel-monitoring evaluation behind Fig. 7 and Section VI-B, and the Tamarin
models behind Sections V-E and VI-A.

Everything runs inside one Docker image. No local Python, ngspice or SPICE
knowledge is required.

## Contents

```
CrypTC-Date/
├── Dockerfile              image: python:3.12-slim + ngspice + numpy/matplotlib
├── requirements.txt        pinned numpy and matplotlib versions
├── cryptc_sim/             simulation driver (netlists, sweeps, ngspice, progress)
│   ├── config.py           all parameter grids
│   ├── track.py            track, termination and cable models
│   ├── netlist.py          netlist generation
│   ├── sweeps.py           enumeration of every simulation
│   ├── simulate.py         one ngspice run and its output columns
│   ├── rawfile.py          ngspice raw-file reader
│   ├── progress.py         status.json and ETA reporting
│   └── __main__.py         commands: run, count, smoke, evaluate
├── evaluation/
│   └── evaluate.py         CSV -> figures, tables and headline numbers
└── tamarin/
    ├── insecure.spthy      conventional track circuit (attacks found)
    └── defense.spthy       CrypTC (attacks excluded)
```

## 1. Prerequisites

* Docker (tested with Docker 27, rootless and system daemon).
* For the full campaign: about 50 GB of free disk for `results/`, and as
  many CPU cores as available. The campaign has 71,483,688 ngspice
  simulations. At about 2,400 simulations per second (40 worker processes
  on a 24-core server) it takes about 8.5 h.
* For the Tamarin proofs: tamarin-prover 1.8 or later (not part of the image).

## 2. Get the package

```
tar -xzf CrypTC-Date.tar.gz
cd CrypTC-Date
```

## 3. Build the image

```
docker build -t cryptc-date .
```

## 4. Check the setup (one minute)

Print the number of simulations per sweep:

```
docker run --rm cryptc-date count
```

Expected total: 71,483,688. Run one simulation of every sweep and print
its netlist and outputs:

```
docker run --rm cryptc-date smoke --netlist
```

Every sweep must report `OK`.

## 5. Run the simulation campaign

```
mkdir -p results
chmod 777 results
docker run --rm -v $PWD/results:/results cryptc-date 2>&1 | tee results/run.log
```

`chmod 777 results` makes the mount writable regardless of whether the
daemon maps the container user to your uid (rootless) or to root.

The run prints a progress line every 10 s with done/total, rate, failures,
elapsed time, ETA for the current sweep, ETA for everything still queued and
the estimated UTC finish time. The same information is in
`results/status.json`. Use `screen` or `tmux` for the full campaign.

The eight sweeps run in this order: `benign_af`, `benign_dc`, `signal_af`,
`signal_dc`, `impedance_af`, `impedance_dc`, `bridge_af`, `bridge_dc`.

Useful options (CLI flag or environment variable):

| Flag | Variable | Default | Meaning |
|---|---|---|---|
| `--sweeps` | `CRYPTC_SWEEPS` | all eight | comma-separated subset of the sweeps |
| `--workers` | `CRYPTC_WORKERS` | all CPUs | parallel ngspice processes |
| `--limit` | `CRYPTC_LIMIT` | 0 (off) | stop each sweep after N simulations |
| `--results` | `CRYPTC_RESULTS` | `/results` | output directory inside the container |
| `--result-timeout` | `CRYPTC_RESULT_TIMEOUT_S` | 1800 | stop if a batch of simulations has not returned after this many seconds |

Examples:

```
docker run --rm -v $PWD/results:/results cryptc-date run --sweeps impedance_af,impedance_dc
docker run --rm -v $PWD/results:/results -e CRYPTC_WORKERS=16 cryptc-date
docker run --rm -v $PWD/results:/results cryptc-date run --limit 2000
```

### Interrupting and resuming

Runs are resumable. Start the same command again and every sweep continues
after the last complete row of its CSV. Delete `results/<sweep>/` to
recompute a sweep from scratch. A result file whose columns differ from
those of this code (written by another version) is refused: use a fresh
`results/` directory.

If a worker process is killed, its simulations never return. The run then
stops with a message once a batch has not finished for `--result-timeout`
seconds. All rows written up to then are complete: start the same command
again.

### Checking a finished run

```
grep finished results/run.log
wc -l results/*/failures.log
```

Every sweep must be listed as `finished` with the row count printed by
`count`, and every `failures.log` must be empty. A simulation that ngspice
cannot solve is logged there and leaves empty output cells in its CSV row.

## 6. Evaluate

```
docker run --rm -v $PWD/results:/results cryptc-date evaluate 2>&1 | tee results/evaluate.log
```

This streams the eight CSVs once (about 30 minutes for the full campaign)
and writes `results/evaluation/`. The log ends with one `done` line per
sweep and the content of `summary.json`.

### Detection logic

For every installation (one sensing frequency, transmitter voltage and
tuning state) the free-block and occupied-block reference rows of the same
sweep calibrate the detector of Eq. 4 of the paper. An installation is
calibrated when its lowest free-block amplitude exceeds its highest
occupied-block amplitude. The detection threshold is the middle of that gap:
halfway between the highest occupied-block and the lowest free-block received
amplitude. Without an attack, every train position therefore reads occupied
and the free block reads free. Only calibrated installations enter the attack
statistics. An attack succeeds when the received amplitude ends up on the
wrong side of the threshold.

### Where the paper's numbers and figures come from

| Paper | File in `results/evaluation/` |
|---|---|
| Section IV, installations and separation margins | `summary.json` (`benign_*`), `calibration_*.csv` |
| Fig. 5(a), signal injection | `figures/signal_asr_stack_all.png` (bare panel), `figures/signal_asr_stack_all_labelled.png`, `signal_asr_by_adversary_all.csv` |
| Section V-B numbers | `summary.json` (`signal_*`), `signal_asr_by_frequency_af.csv` (source between train and receiver, behind the train, or at the train), `signal_asr_by_adversary_*.csv` |
| Fig. 5(b), impedance injection | `figures/impedance_asr_all.png`, `impedance_asr_all.csv` |
| Section V-C numbers | `summary.json` (`impedance_*`, the two values at marker 4 from `impedance_all`) |
| Fig. 5(c), channel injection | `figures/bridge_asr_all.png`, `bridge_asr_by_resistance_all.csv` |
| Section V-D numbers | `summary.json` (`bridge_*`), `bridge_asr_by_frequency_af.csv`, `bridge_asr_by_compensation_af.csv`, `bridge_r_max_af.csv` |
| Fig. 7 and Section VI-B | `detection_curves.dat` (plotted directly by the paper), `detection_table.csv`, `detection_deltas.npz`, `summary.json` (`detection`) |

Every table and figure exists per system type (`*_af`, `*_dc`). The three
panels of Fig. 5 additionally exist over both system types together
(`*_all`): the AF and DC scenarios of a cell are added up, so every simulated
scenario counts once. These `*_all` panels are the ones shown in the paper.

Figures without axes (`*.png`) are the bare panels. `*_numbered.png` and
`*_labelled.png` carry axes and colour bars for inspection. `paper/*.dat`
are plain-text versions of the AF panel data.

## 7. Tamarin proofs

```
tamarin-prover --prove tamarin/insecure.spthy
tamarin-prover --prove tamarin/defense.spthy
```

* `insecure.spthy`, conventional track circuit (unauthenticated sensing
  messages): the lemmas `maliciousAccept_no_attacker_generated_shk` and
  `maliciousAccept_no_reveal` are both falsified and Tamarin prints attack
  traces. The lemma `forged_message_accepted` is verified: TC_Rx accepts a
  sensing message that TC_Tx never sent, without any key being revealed.
  The lemma `authentication` (every accepted message was sent by TC_Tx,
  unless a key was revealed before) is falsified here; `defense.spthy`
  proves the lemma of the same name for CrypTC.
* `defense.spthy`, CrypTC: one key per TC_Tx–TC_Rx pair, generated at
  installation; `RevealKey` models a key compromise. A frame is
  ⟨m, nonce, counter, MAC(K, ⟨m, nonce, counter⟩)⟩; the counter is the
  current time slot and TC_Tx sends at most one frame per slot. TC_Rx
  accepts a frame only if the MAC verifies, its counter equals the current
  time slot of TC_Rx, and no other frame of that slot was accepted. All
  lemmas are verified (about 1 s with tamarin-prover 1.12):
  * `executable`: an honest frame can be sent and accepted;
  * `key_secrecy`: the adversary knows a key only after it was revealed;
  * `authentication`: every accepted frame, including its content, was sent
    by TC_Tx of the same pair, unless the key was revealed before;
  * `injective_agreement`: in addition, no frame is accepted twice (no
    replay);
  * `timeliness`: every accepted frame is accepted in the time slot in which
    it was sent, so a frame that is held back and delivered later is
    rejected (no stale frames);
  * `clock_never_returns`: helper lemma for `timeliness` (a slot never comes
    back once it has ended).

## Model summary

* Track: 20 cells of 100 m (2000 m block), each a lossy transmission line
  with R' = 1 mΩ/m, L' = 1.5 µH/m, C' = 1.1 nF/m.
* Compensation: one capacitor between the rails at every interior tap
  (TAP_1 to TAP_19), C = 1/(ω²L'd) − C'd for the sensing frequency, scaled by
  `C_COMP_DETUNE` (0 = uncompensated).
* AF transmitter and receiver: series RLC matched to the compensated cell
  impedance (Tx = conj(Z0), Rx = Z0), scaled by `Z_TX_DETUNE` and
  `Z_RX_DETUNE`. Measurement: AC analysis at f0 − 100 Hz, f0 and f0 + 100 Hz.
* DC transmitter and receiver: R_TX = Z_TX (swept), R_RX = Z_TX + R'·2000 m.
* Axle: 50 mΩ + 1.59 µH per axle, `N_AX` axles in parallel, at any tap.
* Signal injection: source with V_ADV = V_TX·`V_ADV_DETUNE` (0.5 to 10) and
  R_ADV = R_TX·`Z_ADV_DETUNE` (0.5 to 1.5) at any tap, with a train at any
  tap (`signal`) and on a free block (`signal_free`, recorded only).
* Impedance injection: shunt `R_INJ` (10 mΩ to 100 Ω) at any tap on a free
  block.
* Channel injection: 2000 m cable from TAP_0 to TAP_20 as a lossy
  transmission line with series resistance 10 µΩ/m to 1 Ω/m
  (`BRIDGE_R_PER_M_VALUES`), velocity factor 0.66, and |Z0| equal to 0.1,
  0.25, 1 or 4 times the rail's characteristic impedance
  (`BRIDGE_Z0_FACTORS`), with a train at any tap.

Every sweep carries its own benign reference rows (`free`, `occupied`) for
its installation grid. All grids are defined in `cryptc_sim/config.py`.

Installation grid, the same for the benign, signal, impedance and channel
sweeps:

* AF: 40 sensing frequencies (250 Hz to 10 kHz in 250 Hz steps) × 3
  transmitter amplitudes (1, 10, 50 V) × 4 compensation states
  (uncompensated, 50 %, 100 %, 150 % of the resonant capacitor) × 3
  transmitter tunings × 3 receiver tunings (50 %, 100 %, 150 % of the
  matched impedance): 4,320 installations.
* DC: 100 transmitter resistances (10 mΩ to 100 Ω, logarithmic) × 3
  amplitudes × 3 transmitter tunings × 3 receiver tunings: 2,700
  installations. The DC signal sweep uses the transmitter resistances
  10 mΩ, 1 Ω and 10 Ω: 81 installations.
* Train: 1 or 16 axles at any of the 21 taps.

## Output format

`results/<sweep>/simulation_results.csv` holds one row per simulation in
`sim_index` order. Cases: `free`, `occupied`, `signal_free`, `signal`,
`impedance`, `bridge_free`, `bridge_occupied`. Parameter columns are the
same in every sweep; empty cells mean "not applicable". AF rows carry the
receiver voltage, transmitter current, input impedance magnitude, receiver
power and apparent power at the three frequency points; DC rows carry the
same quantities once.

The last columns hold the rail voltage at the transmitter feed point
(`v_tx_rail_*`, node `TAP_0`) and the channel impedance measured there,
`z_track_ohm` = |V(TAP_0)| / |I_Tx|. The impedance deviation δZ of Fig. 7 is
computed from `z_track_ohm`. `z_in_mag` = V_Tx / |I_Tx| also contains the
transmitter's own impedance and is kept for reference only.
