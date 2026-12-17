import numpy as np

R_PER_M = 1e-3
L_PER_M = 1.5e-6
C_PER_M = 1.1e-9
CELL_LENGTH_M = 100.0
N_CELLS = 20
TRACK_LENGTH_M = CELL_LENGTH_M * N_CELLS
N_TAPS = N_CELLS + 1

R_WHEELSET = 0.05
L_WHEELSET = 1.59e-6

FREQ_OFFSET_HZ = 100.0
FREQ_VALUES = [float(f) for f in range(250, 10001, 250)]
V_TX_VALUES = [1.0, 10.0, 50.0]
N_AX_VALUES = [1, 16]
BENIGN_N_AX_VALUES = [1, 16]
SIGNAL_AF_N_AX_VALUES = [1, 16]

C_COMP_DETUNE_VALUES = [0.0, 0.5, 1.0, 1.5]
Z_TX_DETUNE_VALUES = [0.5, 1.0, 1.5]
Z_RX_DETUNE_VALUES = [0.5, 1.0, 1.5]

BENIGN_C_COMP_DETUNE_VALUES = [0.0, 0.5, 1.0, 1.5]
BENIGN_Z_DETUNE_VALUES = [0.5, 1.0, 1.5]

SIGNAL_C_COMP_DETUNE_VALUES = [0.0, 0.5, 1.0, 1.5]
SIGNAL_Z_DETUNE_VALUES = [0.5, 1.0, 1.5]
V_ADV_DETUNE_VALUES = [0.5, 1.0, 1.5, 3.0, 10.0]
Z_ADV_DETUNE_VALUES = [0.5, 1.0, 1.5]

R_INJ_VALUES = [0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 10.0, 50.0, 100.0]

Z_TX_DC_VALUES = sorted({float(v) for v in np.round(np.logspace(-2, 2, 100), 4)})
SIGNAL_Z_TX_DC_VALUES = [0.01, 1.0, 10.0]

BRIDGE_LENGTH_M = 2000.0
BRIDGE_R_PER_M_VALUES = [1e-5, 3e-5, 1e-4, 3e-4, 1e-3, 3e-3, 1e-2, 3e-2, 1e-1, 3e-1, 1.0]
BRIDGE_VELOCITY_FACTOR = 0.66
BRIDGE_Z0_FACTORS = [0.1, 0.25, 1.0, 4.0]

SWEEPS = [
    "benign_af",
    "benign_dc",
    "signal_af",
    "signal_dc",
    "impedance_af",
    "impedance_dc",
    "bridge_af",
    "bridge_dc",
]

NGSPICE_TIMEOUT_S = 600
RESULT_TIMEOUT_S = 1800
PROGRESS_INTERVAL_S = 10.0
