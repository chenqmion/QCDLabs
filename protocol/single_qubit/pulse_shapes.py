"""Envelopes of pulses: {'t_data': times in us, 's_data': complex envelope}, as used in a pulse_kit."""
import numpy as np
from scipy.optimize import least_squares


def rectangular(tau_us, amp=1, ramp_us=0.001):
    """Rectangular pulse with linear ramps: {'t_data', 's_data'} as used in a pulse_kit."""
    return {'t_data': np.array([0., ramp_us, tau_us - ramp_us, tau_us]),
            's_data': amp * np.array([0, 1, 1, 0])}


def gaussian(tau_us, amp=1, sigma_ratio=0.25, beta=0, detuning_hz=0, alpha_hz=None):
    """Gaussian pulse of length tau_us, sigma = sigma_ratio * tau_us, lifted so that it starts and ends at 0;
    peak amp. Sampled about every 1 ns (the composer interpolates linearly onto the DAC samples).

    DRAG (beta, detuning_hz; alpha_hz: the anharmonicity f_ef - f_ge, chi_qq_hz of the yaml):
        s(t) = amp (g(t) - i beta g'(t) / (2 pi alpha)) exp(i 2 pi detuning (t - tau / 2))
    The quadrature beta g' / (2 pi alpha) cancels to first order the transition to f (beta = 1: the first-order value,
    for the sign convention Y = X * 1j); the detuning, of the same sign as the df_mhz of the composer, compensates the AC
    Stark shift during the pulse. Its phase is 0 at the middle of the pulse, so that it adds no z rotation. beta = 0,
    detuning_hz = 0: the plain gaussian.
    """
    t = np.linspace(0, tau_us, int(np.ceil(tau_us / 0.001)) + 1)
    sigma_us = tau_us * sigma_ratio
    g = np.exp(-(t - tau_us / 2) ** 2 / (2 * sigma_us ** 2))
    g0 = np.exp(-(tau_us / 2) ** 2 / (2 * sigma_us ** 2))
    s = amp * (g - g0) / (1 - g0)
    if beta != 0:
        ds = -amp * (t - tau_us / 2) / sigma_us ** 2 * g / (1 - g0)            # derivative of s, 1 / us
        s = s - 1j * beta * ds / (2 * np.pi * alpha_hz * 1e-6)
    if detuning_hz != 0:
        s = s * np.exp(1j * 2 * np.pi * detuning_hz * 1e-6 * (t - tau_us / 2))
    return {'t_data': t, 's_data': s}


def arbitrary(pulse_file, pulse_name, amp=1):
    """Pulse pulse_name from pulse_file (np.save of {name: {'t_data', 's_data'}}), normalised to peak amp."""
    pulse = np.load(pulse_file, allow_pickle=True).item()[pulse_name]
    s_data = np.asarray(pulse['s_data'])
    return {'t_data': np.asarray(pulse['t_data']), 's_data': amp * s_data / np.max(np.abs(s_data))}


def patch(chi_qq_hz, m):
    """ge pi pulse without leakage to f: three tones, at f_ge and f_ge +- chi_qq / 2, of length T = 2 m / |chi_qq|
    (m periods of the side tones), normalised to peak 1. Saved in pulse_file, it is played with arbitrary().

        s(t) = O1 + O2 exp(+i pi chi t) + O3 exp(-i pi chi t)

    |O1| = pi / (2 T) gives the pi rotation; the two other (homogeneous, second order) conditions remove the transitions
    to f. They do not fix the global phase, and the rotation axis follows the phase of O1: O1 is made real, so that the
    pulse rotates about x as the other shapes. Sampled about every 1 ns.
    """
    T_us = 2 * m / abs(chi_qq_hz * 1e-6)

    def residuals(x):
        O1, O2, O3 = x[0] + 1j * x[1], x[2] + 1j * x[3], x[4] + 1j * x[5]
        r12 = abs(O1) - np.pi / (2 * T_us)
        r13 = O1 ** 2 - 2 * O2 ** 2 + 2 * O1 * O2 + 2 * O1 * O3 / 3
        r14 = abs(O1) ** 2 + 4 * abs(O2) ** 2 - 4 / 3 * abs(O3) ** 2 - 4 * np.real(O1 * np.conj(O2 - O3))
        return [r12, r13.real, r13.imag, r14]

    x = least_squares(residuals, np.random.default_rng(0).random(6)).x     # fixed start: always the same solution
    O1, O2, O3 = x[0] + 1j * x[1], x[2] + 1j * x[3], x[4] + 1j * x[5]

    t = np.linspace(0, T_us, int(np.ceil(T_us / 0.001)) + 1)
    w = 2 * np.pi * chi_qq_hz / 2 * t * 1e-6
    s = (O1 + O2 * np.exp(1j * w) + O3 * np.exp(-1j * w)) * np.conj(O1) / abs(O1)
    return {'t_data': t, 's_data': s / np.max(np.abs(s))}


# envelopes of the ge pulses, selected with the parameter pulse_shape (chosen in load_conf)
# any other pulse_shape is the name of a pulse in pulse_file (arbitrary)
# gaussian_drag: the calibrated pulses (pulses.cal_pulse) get beta and detuning_hz of pulse_gaussian_drag; the pulses
# without a calibration (Rabi, e-f pulses) are plain gaussians
PULSE_SHAPES = {'rectangular': rectangular, 'gaussian': gaussian, 'gaussian_drag': gaussian}
