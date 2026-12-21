"""Envelopes of pulses: {'t_data': times in us, 's_data': complex envelope}, as used in a pulse_kit."""
import numpy as np
# from scipy.optimize import least_squares       # only for the previous version of patch (commented out below)


def rectangular(tau_us, amp=1, ramp_us=0.001):
    """Rectangular pulse with linear ramps: {'t_data', 's_data'} as used in a pulse_kit."""
    return {'t_data': np.array([0., ramp_us, tau_us - ramp_us, tau_us]),
            's_data': amp * np.array([0, 1, 1, 0])}


def gaussian(tau_us, amp=1, sigma_ratio=0.25, beta=0, alpha_hz=None):
    """Gaussian pulse of length tau_us, sigma = sigma_ratio * tau_us, lifted so that it starts and ends at 0;
    peak amp. Sampled every 0.1 ns (the composer interpolates linearly onto the DAC samples).

    DRAG (beta; alpha_hz: the anharmonicity f_ef - f_ge, chi_qq_hz of the yaml):
        s(t) = amp (g(t) + i beta g'(t) / (2 pi alpha))
    beta as in Motzoi et al., PRL 103, 110501 (2009) and in the paper: Omega_y = -beta dOmega_x/dt / eta, for the
    drive H = s a + s^* a^dag of the RFSoC (the envelope s exp(i 2 pi f t) is a tone at f_ge + f, Y = X * 1j is a
    rotation about -y). beta = 1: the first-order value against the transition to f; beta = 0.5: against the phase
    error; beta = 0: the plain gaussian. (The patch pulses have beta = 12 / sqrt(21) - 2 = 0.62 in this convention.)
    The drive detuning of a calibrated pulse (any shape): pulses.cal_pulse.
    """
    t = np.linspace(0, tau_us, int(np.ceil(tau_us / 0.0001)) + 1)
    sigma_us = tau_us * sigma_ratio
    g = np.exp(-(t - tau_us / 2) ** 2 / (2 * sigma_us ** 2))
    g0 = np.exp(-(tau_us / 2) ** 2 / (2 * sigma_us ** 2))
    s = amp * (g - g0) / (1 - g0)
    if beta != 0:
        ds = -amp * (t - tau_us / 2) / sigma_us ** 2 * g / (1 - g0)            # derivative of s, 1 / us
        s = s + 1j * beta * ds / (2 * np.pi * alpha_hz * 1e-6)
    return {'t_data': t, 's_data': s}


def arbitrary(pulse_file, pulse_name, amp=1):
    """Pulse pulse_name from pulse_file (np.save of {name: {'t_data', 's_data'}}), normalised to peak amp."""
    pulse = np.load(pulse_file, allow_pickle=True).item()[pulse_name]
    s_data = np.asarray(pulse['s_data'])
    return {'t_data': np.asarray(pulse['t_data']), 's_data': amp * s_data / np.max(np.abs(s_data))}


def patch(chi_qq_hz, m, r2=1 / 2 - np.sqrt(21) / 6, r3=-1 / 2):
    """ge pi pulse without leakage to f: three tones, at f_ge and f_ge +- chi_qq / 2, of length T = 2 m / |chi_qq|
    (m periods of the side tones), normalised to peak 1. Saved in pulse_file, it is played with arbitrary().

        s(t) = O1 + O2 exp(+i pi chi t) + O3 exp(-i pi chi t),   O2 = r2 O1, O3 = r3 O1

    Default r2, r3: the analytical solution of the paper, O2 / O1 = 1/2 - sqrt(21)/6, O3 / O1 = -1/2 (other values: to
    scan around it). O1 real (rotation about x). |O1| = pi / (2 T) gives the pi rotation; it drops out here, since the
    pulse is normalised and the gain sets the amplitude: the same O1 for other r2, r3 needs the gain times the ratio of
    the peaks max|1 + r2 exp(...) + r3 exp(-...)|. Sampled every 0.1 ns.
    """
    T_us = 2 * m / abs(chi_qq_hz * 1e-6)
    O1 = 1
    O2 = r2
    O3 = r3

    t = np.linspace(0, T_us, int(np.ceil(T_us / 0.0001)) + 1)
    w = 2 * np.pi * chi_qq_hz / 2 * t * 1e-6
    s = O1 + O2 * np.exp(1j * w) + O3 * np.exp(-1j * w)
    return {'t_data': t, 's_data': s / np.max(np.abs(s))}


# previous version: numerical solution of the conditions (one point of a family of solutions, close to the paper's)
# def patch(chi_qq_hz, m):
#     T_us = 2 * m / abs(chi_qq_hz * 1e-6)
#
#     def residuals(x):
#         O1, O2, O3 = x[0] + 1j * x[1], x[2] + 1j * x[3], x[4] + 1j * x[5]
#         r12 = abs(O1) - np.pi / (2 * T_us)
#         r13 = O1 ** 2 - 2 * O2 ** 2 + 2 * O1 * O2 + 2 * O1 * O3 / 3
#         r14 = abs(O1) ** 2 + 4 * abs(O2) ** 2 - 4 / 3 * abs(O3) ** 2 - 4 * np.real(O1 * np.conj(O2 - O3))
#         return [r12, r13.real, r13.imag, r14]
#
#     x = least_squares(residuals, np.random.default_rng(0).random(6)).x     # fixed start: always the same solution
#     O1, O2, O3 = x[0] + 1j * x[1], x[2] + 1j * x[3], x[4] + 1j * x[5]
#
#     t = np.linspace(0, T_us, int(np.ceil(T_us / 0.0001)) + 1)
#     w = 2 * np.pi * chi_qq_hz / 2 * t * 1e-6
#     s = (O1 + O2 * np.exp(1j * w) + O3 * np.exp(-1j * w)) * np.conj(O1) / abs(O1)
#     return {'t_data': t, 's_data': s / np.max(np.abs(s))}


# envelopes of the ge pulses, selected with the parameter pulse_shape (chosen in load_conf)
# any other pulse_shape is the name of a pulse in pulse_file (arbitrary)
# gaussian_drag: the calibrated pulses (pulses.cal_pulse) get beta of pulse_gaussian_drag; the pulses without a
# calibration (Rabi, e-f pulses) are plain gaussians
PULSE_SHAPES = {'rectangular': rectangular, 'gaussian': gaussian, 'gaussian_drag': gaussian}
