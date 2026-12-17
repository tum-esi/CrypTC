from itertools import product

from . import config as C
from . import track

PARAM_COLUMNS = [
    "sim_index",
    "sweep",
    "case",
    "freq_hz",
    "v_tx",
    "n_ax",
    "axle_tap",
    "c_comp_detune",
    "z_tx_detune",
    "z_rx_detune",
    "c_comp_f",
    "z_tx_dc",
    "r_tx",
    "x_tx",
    "l_tx",
    "c_tx",
    "r_rx",
    "x_rx",
    "l_rx",
    "c_rx",
    "source_tap",
    "v_adv_detune",
    "z_adv_detune",
    "v_adv",
    "r_adv",
    "inj_tap",
    "r_inj",
    "bridge_z0_factor",
    "bridge_r_per_m",
    "bridge_l_per_m",
    "bridge_c_per_m",
    "bridge_z0_target",
]

TAPS = list(range(C.N_TAPS))


def _base_spec(sweep, domain):
    spec = {k: None for k in PARAM_COLUMNS}
    spec["sweep"] = sweep
    spec["domain"] = domain
    return spec


def _af_installations(sweep, c_detunes, ztx_detunes, zrx_detunes):
    for freq, v_tx, dc, dtx, drx in product(C.FREQ_VALUES, C.V_TX_VALUES, c_detunes, ztx_detunes, zrx_detunes):
        c_comp, (r_tx, x_tx), (r_rx, x_rx) = track.matched_terminations(freq)
        r_tx, x_tx = r_tx * dtx, x_tx * dtx
        r_rx, x_rx = r_rx * drx, x_rx * drx
        _, l_tx, c_tx = track.series_rlc(freq, r_tx, x_tx)
        _, l_rx, c_rx = track.series_rlc(freq, r_rx, x_rx)
        spec = _base_spec(sweep, "af")
        spec.update(
            freq_hz=freq,
            v_tx=v_tx,
            c_comp_detune=dc,
            z_tx_detune=dtx,
            z_rx_detune=drx,
            c_comp_f=c_comp * dc,
            r_tx=r_tx,
            x_tx=x_tx,
            l_tx=l_tx,
            c_tx=c_tx,
            r_rx=r_rx,
            x_rx=x_rx,
            l_rx=l_rx,
            c_rx=c_rx,
        )
        yield spec


def _dc_installations(sweep, z_tx_values, ztx_detunes, zrx_detunes):
    for z_tx, v_tx, dtx, drx in product(z_tx_values, C.V_TX_VALUES, ztx_detunes, zrx_detunes):
        r_tx, r_rx = track.dc_terminations(z_tx)
        spec = _base_spec(sweep, "dc")
        spec.update(
            freq_hz=0.0,
            v_tx=v_tx,
            z_tx_dc=z_tx,
            z_tx_detune=dtx,
            z_rx_detune=drx,
            c_comp_f=0.0,
            r_tx=r_tx * dtx,
            x_tx=0.0,
            r_rx=r_rx * drx,
            x_rx=0.0,
        )
        yield spec


def _with(spec, **kw):
    out = dict(spec)
    out.update(kw)
    return out


def _benign_cases(inst, n_ax_values):
    yield _with(inst, case="free", n_ax=None, axle_tap=None)
    for n_ax in n_ax_values:
        for tap in TAPS:
            yield _with(inst, case="occupied", n_ax=n_ax, axle_tap=tap)


def _signal_n_ax(inst):
    return C.SIGNAL_AF_N_AX_VALUES if inst["domain"] == "af" else C.N_AX_VALUES


def _signal_cases(inst):
    for dv, dz in product(C.V_ADV_DETUNE_VALUES, C.Z_ADV_DETUNE_VALUES):
        adv = _with(inst, v_adv_detune=dv, z_adv_detune=dz, v_adv=inst["v_tx"] * dv, r_adv=inst["r_tx"] * dz)
        for src_tap in TAPS:
            yield _with(adv, case="signal_free", n_ax=None, axle_tap=None, source_tap=src_tap)
        for n_ax in _signal_n_ax(inst):
            for src_tap, ax_tap in product(TAPS, TAPS):
                yield _with(adv, case="signal", n_ax=n_ax, axle_tap=ax_tap, source_tap=src_tap)


def _impedance_cases(inst):
    for r_inj, tap in product(C.R_INJ_VALUES, TAPS):
        yield _with(inst, case="impedance", n_ax=None, axle_tap=None, inj_tap=tap, r_inj=r_inj)


def _bridge_cases(inst):
    if inst["domain"] == "af":
        variants = product(C.BRIDGE_R_PER_M_VALUES, C.BRIDGE_Z0_FACTORS)
    else:
        variants = product(C.BRIDGE_R_PER_M_VALUES, [C.BRIDGE_Z0_FACTORS[0]])
    for r_per_m, factor in variants:
        r_b, l_b, c_b, z0 = track.bridge_cable(inst["freq_hz"], r_per_m, factor)
        bridged = _with(
            inst,
            bridge_z0_factor=factor,
            bridge_r_per_m=r_b,
            bridge_l_per_m=l_b,
            bridge_c_per_m=c_b,
            bridge_z0_target=z0,
        )
        yield _with(bridged, case="bridge_free", n_ax=None, axle_tap=None)
        for n_ax in C.N_AX_VALUES:
            for tap in TAPS:
                yield _with(bridged, case="bridge_occupied", n_ax=n_ax, axle_tap=tap)


def _installations(sweep):
    kind, domain = sweep.split("_")
    if domain == "af":
        if kind == "benign":
            return _af_installations(sweep, C.BENIGN_C_COMP_DETUNE_VALUES, C.BENIGN_Z_DETUNE_VALUES, C.BENIGN_Z_DETUNE_VALUES)
        if kind == "signal":
            return _af_installations(sweep, C.SIGNAL_C_COMP_DETUNE_VALUES, C.SIGNAL_Z_DETUNE_VALUES, C.SIGNAL_Z_DETUNE_VALUES)
        return _af_installations(sweep, C.C_COMP_DETUNE_VALUES, C.Z_TX_DETUNE_VALUES, C.Z_RX_DETUNE_VALUES)
    if kind == "benign":
        return _dc_installations(sweep, C.Z_TX_DC_VALUES, C.BENIGN_Z_DETUNE_VALUES, C.BENIGN_Z_DETUNE_VALUES)
    if kind == "signal":
        return _dc_installations(sweep, C.SIGNAL_Z_TX_DC_VALUES, C.SIGNAL_Z_DETUNE_VALUES, C.SIGNAL_Z_DETUNE_VALUES)
    return _dc_installations(sweep, C.Z_TX_DC_VALUES, C.Z_TX_DETUNE_VALUES, C.Z_RX_DETUNE_VALUES)


def _cases(sweep, inst):
    kind = sweep.split("_")[0]
    if kind == "benign":
        yield from _benign_cases(inst, C.BENIGN_N_AX_VALUES)
        return
    yield from _benign_cases(inst, _signal_n_ax(inst) if kind == "signal" else C.N_AX_VALUES)
    if kind == "signal":
        yield from _signal_cases(inst)
    elif kind == "impedance":
        yield from _impedance_cases(inst)
    elif kind == "bridge":
        yield from _bridge_cases(inst)


def tasks(sweep):
    index = 0
    for inst in _installations(sweep):
        for spec in _cases(sweep, inst):
            index += 1
            spec["sim_index"] = index
            yield spec


def _installation_count(sweep):
    kind, domain = sweep.split("_")
    if domain == "af":
        if kind == "benign":
            grids = (C.BENIGN_C_COMP_DETUNE_VALUES, C.BENIGN_Z_DETUNE_VALUES, C.BENIGN_Z_DETUNE_VALUES)
        elif kind == "signal":
            grids = (C.SIGNAL_C_COMP_DETUNE_VALUES, C.SIGNAL_Z_DETUNE_VALUES, C.SIGNAL_Z_DETUNE_VALUES)
        else:
            grids = (C.C_COMP_DETUNE_VALUES, C.Z_TX_DETUNE_VALUES, C.Z_RX_DETUNE_VALUES)
        n = len(C.FREQ_VALUES) * len(C.V_TX_VALUES)
    else:
        if kind == "benign":
            grids = (C.Z_TX_DC_VALUES, C.BENIGN_Z_DETUNE_VALUES, C.BENIGN_Z_DETUNE_VALUES)
        elif kind == "signal":
            grids = (C.SIGNAL_Z_TX_DC_VALUES, C.SIGNAL_Z_DETUNE_VALUES, C.SIGNAL_Z_DETUNE_VALUES)
        else:
            grids = (C.Z_TX_DC_VALUES, C.Z_TX_DETUNE_VALUES, C.Z_RX_DETUNE_VALUES)
        n = len(C.V_TX_VALUES)
    for g in grids:
        n *= len(g)
    return n


def task_count(sweep):
    kind, domain = sweep.split("_")
    n_taps = len(TAPS)
    if kind == "benign":
        per = 1 + n_taps * len(C.BENIGN_N_AX_VALUES)
    elif kind == "signal":
        n_ax = len(C.SIGNAL_AF_N_AX_VALUES) if domain == "af" else len(C.N_AX_VALUES)
        n_adv = len(C.V_ADV_DETUNE_VALUES) * len(C.Z_ADV_DETUNE_VALUES)
        per = 1 + n_taps * n_ax + n_adv * (n_taps + n_ax * n_taps * n_taps)
    elif kind == "impedance":
        per = 1 + n_taps * len(C.N_AX_VALUES) + len(C.R_INJ_VALUES) * n_taps
    else:
        n_factors = len(C.BRIDGE_Z0_FACTORS) if domain == "af" else 1
        per = (1 + n_taps * len(C.N_AX_VALUES)) * (1 + len(C.BRIDGE_R_PER_M_VALUES) * n_factors)
    return _installation_count(sweep) * per
