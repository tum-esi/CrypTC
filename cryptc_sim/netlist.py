from . import config as C

RX_TAP = C.N_TAPS - 1
RX_NODE = f"TAP_{RX_TAP}"
TX_NODE = "TAP_0"


def fmt(v):
    return f"{float(v):.12g}"


def build_netlist(spec):
    lines = [f"* CrypTC {spec['sweep']} {spec['case']}", ".options rshunt=1e12"]
    lines.append(
        f".model TLRAIL LTRA(R={fmt(C.R_PER_M)} L={fmt(C.L_PER_M)} C={fmt(C.C_PER_M)} Len={fmt(C.CELL_LENGTH_M)})"
    )
    for k in range(C.N_CELLS):
        lines.append(f"OTL{k} TAP_{k} 0 TAP_{k + 1} 0 TLRAIL")
        if k + 1 < C.N_CELLS and spec["c_comp_f"] > 0.0:
            lines.append(f"CCOMP{k + 1} TAP_{k + 1} 0 {fmt(spec['c_comp_f'])}")

    if spec["axle_tap"] is not None:
        lines.append(f"RAX NAX 0 {fmt(C.R_WHEELSET / spec['n_ax'])}")
        lines.append(f"LAX TAP_{spec['axle_tap']} NAX {fmt(C.L_WHEELSET / spec['n_ax'])}")

    if spec["source_tap"] is not None:
        kind = "AC" if spec["domain"] == "af" else "DC"
        lines.append(f"VADV NADV 0 {kind} {fmt(spec['v_adv'])}")
        lines.append(f"RADV NADV TAP_{spec['source_tap']} {fmt(spec['r_adv'])}")

    if spec["inj_tap"] is not None:
        lines.append(f"RINJ TAP_{spec['inj_tap']} 0 {fmt(spec['r_inj'])}")

    if spec["bridge_r_per_m"] is not None:
        lines.append(
            f".model TLBRIDGE LTRA(R={fmt(spec['bridge_r_per_m'])} L={fmt(spec['bridge_l_per_m'])} "
            f"C={fmt(spec['bridge_c_per_m'])} Len={fmt(C.BRIDGE_LENGTH_M)})"
        )
        lines.append(f"OBRIDGE TAP_0 0 {RX_NODE} 0 TLBRIDGE")

    if spec["domain"] == "af":
        lines.append(f"VSRC NSRC 0 AC {fmt(spec['v_tx'])}")
        lines.append(f"RTX NSRC NTX1 {fmt(spec['r_tx'])}")
        lines.append(f"LTX NTX1 NTX2 {fmt(spec['l_tx'])}")
        lines.append(f"CTX NTX2 TAP_0 {fmt(spec['c_tx'])}")
        lines.append(f"CRX {RX_NODE} NRX1 {fmt(spec['c_rx'])}")
        lines.append(f"LRX NRX1 NRX2 {fmt(spec['l_rx'])}")
        lines.append(f"RRX NRX2 0 {fmt(spec['r_rx'])}")
        f_lo = spec["freq_hz"] - C.FREQ_OFFSET_HZ
        f_hi = spec["freq_hz"] + C.FREQ_OFFSET_HZ
        lines.append(f".ac lin 3 {fmt(f_lo)} {fmt(f_hi)}")
    else:
        lines.append(f"VSRC NSRC 0 DC {fmt(spec['v_tx'])}")
        lines.append(f"RTX NSRC TAP_0 {fmt(spec['r_tx'])}")
        lines.append(f"RRX {RX_NODE} 0 {fmt(spec['r_rx'])}")
        lines.append(f".dc VSRC {fmt(spec['v_tx'])} {fmt(spec['v_tx'])} 1")

    lines.append(f".save v({RX_NODE}) v({TX_NODE}) i(vsrc)")
    lines.append(".end")
    return "\n".join(lines) + "\n"
