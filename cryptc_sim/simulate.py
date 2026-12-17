import math
import os
import shutil
import subprocess
import tempfile

import numpy as np

from . import config as C
from .netlist import RX_NODE, TX_NODE, build_netlist
from .rawfile import read_raw

OUTPUT_COLUMNS_AF = []
for _p in ("low", "mid", "high"):
    OUTPUT_COLUMNS_AF += [
        f"freq_{_p}_hz",
        f"v_rx_re_{_p}",
        f"v_rx_im_{_p}",
        f"v_rx_mag_{_p}",
        f"i_tx_re_{_p}",
        f"i_tx_im_{_p}",
        f"i_tx_mag_{_p}",
        f"z_in_mag_{_p}",
        f"p_rx_w_{_p}",
        f"s_rx_va_{_p}",
    ]
for _p in ("low", "mid", "high"):
    OUTPUT_COLUMNS_AF += [f"v_tx_rail_re_{_p}", f"v_tx_rail_im_{_p}", f"z_track_ohm_{_p}"]
OUTPUT_COLUMNS_DC = ["v_rx", "i_tx", "z_in_mag", "p_rx_w", "v_tx_rail", "z_track_ohm"]


def output_columns(domain):
    return OUTPUT_COLUMNS_AF if domain == "af" else OUTPUT_COLUMNS_DC


def _trace(raw, name):
    key = name.lower()
    if key not in raw:
        raise KeyError(f"trace {name} not in {sorted(raw)}")
    return raw[key]


def _af_outputs(spec, raw):
    freq = np.real(_trace(raw, "frequency")).astype(float)
    v_rx = _trace(raw, f"v({RX_NODE})")
    i_tx = _trace(raw, "i(vsrc)")
    v_tx_rail = _trace(raw, f"v({TX_NODE})")
    order = np.argsort(freq)
    freq, v_rx, i_tx, v_tx_rail = freq[order], v_rx[order], i_tx[order], v_tx_rail[order]
    omega = 2.0 * np.pi * freq
    x_rx = omega * spec["l_rx"] - 1.0 / (omega * spec["c_rx"])
    z_rx_abs = np.sqrt(spec["r_rx"] ** 2 + x_rx ** 2)
    v_mag = np.abs(v_rx)
    i_mag = np.abs(i_tx)
    out = []
    for k in range(3):
        out += [
            freq[k],
            float(np.real(v_rx[k])),
            float(np.imag(v_rx[k])),
            float(v_mag[k]),
            float(np.real(i_tx[k])),
            float(np.imag(i_tx[k])),
            float(i_mag[k]),
            float(spec["v_tx"] / i_mag[k]) if i_mag[k] > 0.0 else math.nan,
            float(v_mag[k] ** 2 * spec["r_rx"] / z_rx_abs[k] ** 2),
            float(v_mag[k] ** 2 / z_rx_abs[k]),
        ]
    for k in range(3):
        out += [
            float(np.real(v_tx_rail[k])),
            float(np.imag(v_tx_rail[k])),
            float(abs(v_tx_rail[k]) / i_mag[k]) if i_mag[k] > 0.0 else math.nan,
        ]
    return out


def _dc_outputs(spec, raw):
    v_rx = float(np.real(_trace(raw, f"v({RX_NODE})")[0]))
    i_tx = float(np.real(_trace(raw, "i(vsrc)")[0]))
    v_tx_rail = float(np.real(_trace(raw, f"v({TX_NODE})")[0]))
    z_in = abs(spec["v_tx"] / i_tx) if i_tx != 0.0 else math.nan
    z_track = abs(v_tx_rail / i_tx) if i_tx != 0.0 else math.nan
    return [v_rx, i_tx, z_in, v_rx * v_rx / spec["r_rx"], v_tx_rail, z_track]


def run_task(spec):
    workdir = tempfile.mkdtemp(prefix="cryptc_")
    try:
        with open(os.path.join(workdir, "circuit.cir"), "w") as f:
            f.write(build_netlist(spec))
        proc = subprocess.run(
            ["ngspice", "-b", "-r", "out.raw", "-o", "ngspice.log", "circuit.cir"],
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=C.NGSPICE_TIMEOUT_S,
        )
        raw_path = os.path.join(workdir, "out.raw")
        if proc.returncode != 0 or not os.path.exists(raw_path):
            log = ""
            log_path = os.path.join(workdir, "ngspice.log")
            if os.path.exists(log_path):
                with open(log_path) as f:
                    log = f.read()[-2000:]
            return spec["sim_index"], None, (proc.stderr[-2000:] + log).strip()
        raw = read_raw(raw_path)
        if spec["domain"] == "af":
            values = _af_outputs(spec, raw)
        else:
            values = _dc_outputs(spec, raw)
        return spec["sim_index"], values, None
    except Exception as ex:
        return spec["sim_index"], None, repr(ex)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
