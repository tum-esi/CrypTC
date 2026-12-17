import cmath
import math

from . import config as C

SPEED_OF_LIGHT_M_S = 299792458.0


def compensation_capacitance(freq_hz):
    omega = 2.0 * math.pi * freq_hz
    c = 1.0 / (omega * omega * C.L_PER_M * C.CELL_LENGTH_M) - C.C_PER_M * C.CELL_LENGTH_M
    if c < 0.0:
        raise ValueError(f"{freq_hz} Hz cannot be compensated with {C.CELL_LENGTH_M} m cells")
    return c


def rail_characteristic_impedance(freq_hz):
    omega = 2.0 * math.pi * freq_hz
    return cmath.sqrt((C.R_PER_M + 1j * omega * C.L_PER_M) / (1j * omega * C.C_PER_M))


def compensated_cell_impedance(freq_hz, c_comp):
    omega = 2.0 * math.pi * freq_hz
    r = C.R_PER_M * C.CELL_LENGTH_M
    l = C.L_PER_M * C.CELL_LENGTH_M
    c = C.C_PER_M * C.CELL_LENGTH_M + c_comp
    return cmath.sqrt((r + 1j * omega * l) / (1j * omega * c))


def matched_terminations(freq_hz):
    c_comp = compensation_capacitance(freq_hz)
    z0 = compensated_cell_impedance(freq_hz, c_comp)
    z_tx = z0.conjugate()
    z_rx = z0
    return c_comp, (z_tx.real, z_tx.imag), (z_rx.real, z_rx.imag)


def series_rlc(freq_hz, r, x):
    omega = 2.0 * math.pi * freq_hz
    if x > 0.0:
        x_l, x_c = 2.0 * x, x
    elif x < 0.0:
        x_l, x_c = -x, -2.0 * x
    else:
        x_l, x_c = 1.0, 1.0
    return r, x_l / omega, 1.0 / (omega * x_c)


def dc_terminations(z_tx):
    return z_tx, z_tx + C.R_PER_M * C.TRACK_LENGTH_M


def bridge_cable(freq_hz, r_per_m, z0_factor):
    if freq_hz > 0.0:
        z0_target = abs(rail_characteristic_impedance(freq_hz)) * z0_factor
    else:
        z0_target = abs(rail_characteristic_impedance(C.FREQ_VALUES[0])) * z0_factor
    tau = 1.0 / (C.BRIDGE_VELOCITY_FACTOR * SPEED_OF_LIGHT_M_S)
    l_per_m = z0_target * tau
    c_per_m = tau / z0_target
    return r_per_m, l_per_m, c_per_m, z0_target
