"""Curve fits. The functions know only the mathematical model, not the experiment: the calling cell decides what a
parameter means (e.g. f0_hz of fit_rabi_vs_gain is freq_ge_hz for a ge map, freq_ef_hz for an ef map).

Every fit returns a FitResult:

    res = fit_exp_decay(t, y)
    res.params['tau'], res.errors['tau']    # value and standard error (from the covariance matrix)
    res.eval(t_sim)                         # fitted curve
    print(res)

1D fits (parameters in the units of x and y)
--------------------------------------------
fit_lorentzian      A / (1 + (2 (x - x0) / fwhm)^2) + C                     A, x0, fwhm, C
fit_exp_decay       A exp(-x / tau) + C                                     A, tau, C
fit_cosine          A cos(2 pi f x + phi) + C                               A, f, phi, C
fit_damped_cosine   A exp(-x / tau) cos(2 pi f x + phi) + C                 A, tau, f, phi, C

Calibration sequences
---------------------
fit_ramsey_xy       RamseyXY: x and y traces, A exp(-t / t2) (cos, sin)(2 pi f t + phi) + C   A, C, f, phi, t2
fit_fine_amplitude  error amplification: (1 - cos(pi/2 + eps + n (theta0 + d_theta))) / 2         eps, d_theta

2D maps of a two-level transition, sig[f_drive, x] (times in us, frequencies in Hz)
--------------------------------------------------------------------------------
fit_rabi_vs_gain    square pulse of length tau_us, gain swept               A, C, f0_hz, gain_pi
fit_rabi_vs_time    square pulse at fixed gain, length swept                A, C, f0_hz, tau_pi_us
fit_ramsey          pi/2 - delay - pi/2, delay swept                        A, C, f0_hz, t2_us, t0_us

sigma (e.g. the standard error of the averaged points) weights the points; the errors are scaled with the residuals.
x must be evenly spaced for the frequency guess of the cosine fits.
Data with NaN (points not measured yet) makes curve_fit raise ValueError.
"""
import numpy as np
from scipy.optimize import curve_fit


# %% result object
class FitResult:
    def __init__(self, model, names, popt, pcov):
        self.model = model
        self.popt = popt
        self.params = dict(zip(names, popt))
        self.errors = dict(zip(names, np.sqrt(np.diag(pcov))))

    def eval(self, x):
        return self.model(np.asarray(x, dtype=float), *self.popt)

    def __repr__(self):
        lines = []
        for name in self.params:
            lines.append(f"{name} = {self.params[name]:.6g} ± {self.errors[name]:.2g}")
        return "\n".join(lines)


def _arrays(x, y, sigma):
    """numpy float arrays (the inputs may be xarray)."""
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if sigma is not None:
        sigma = np.asarray(sigma, dtype=float)
    return x, y, sigma


def _fit(model, names, x, y, sigma, p0, bounds=(-np.inf, np.inf)):
    # method 'trf' with x_scale='jac': the parameters have very different sizes (e.g. Hz and amplitudes)
    popt, pcov = curve_fit(model, x, y, p0=p0, sigma=sigma, bounds=bounds, method='trf', x_scale='jac')
    return FitResult(model, names, popt, pcov)


def _freq_guess(x, y):
    """Dominant frequency of y(x) from the FFT. Zero padding (n = 8 len(x)) gives a finer frequency grid."""
    n = 8 * len(x)
    spectrum = np.abs(np.fft.rfft(y - np.mean(y), n))
    spectrum[0] = 0
    return np.fft.rfftfreq(n, x[1] - x[0])[np.argmax(spectrum)]


def _phase_guess(x, y, f):
    """Phase phi of y ~ cos(2 pi f x + phi), from the projections of y on cos and sin."""
    y = y - np.mean(y)
    return np.arctan2(-np.sum(y * np.sin(2 * np.pi * f * x)), np.sum(y * np.cos(2 * np.pi * f * x)))


# %% 1D fits
def lorentzian(x, A, x0, fwhm, C):
    return A / (1 + (2 * (x - x0) / fwhm) ** 2) + C


def fit_lorentzian(x, y, sigma=None):
    """Peak or dip (sign of A). Parameters: A, x0, fwhm, C."""
    x, y, sigma = _arrays(x, y, sigma)
    C = np.median(y)
    i = np.argmax(np.abs(y - C))
    A = y[i] - C
    above_half = np.abs(y - C) >= np.abs(A) / 2
    fwhm = max(np.ptp(x[above_half]), np.abs(x[1] - x[0]))     # at least one step
    bounds = ([-np.inf, -np.inf, 0, -np.inf], [np.inf, np.inf, np.inf, np.inf])
    return _fit(lorentzian, ['A', 'x0', 'fwhm', 'C'], x, y, sigma, [A, x[i], fwhm, C], bounds)


def exp_decay(x, A, tau, C):
    return A * np.exp(-x / tau) + C


def fit_exp_decay(x, y, sigma=None):
    """A * exp(-x / tau) + C. Parameters: A, tau, C."""
    x, y, sigma = _arrays(x, y, sigma)
    C = np.mean(y[-max(len(y) // 10, 1):])          # mean of the last 10 % of the points
    A = y[0] - C
    tau = np.ptp(x) / 3
    bounds = ([-np.inf, 0, -np.inf], [np.inf, np.inf, np.inf])
    return _fit(exp_decay, ['A', 'tau', 'C'], x, y, sigma, [A, tau, C], bounds)


def cosine(x, A, f, phi, C):
    return A * np.cos(2 * np.pi * f * x + phi) + C


def fit_cosine(x, y, sigma=None):
    """A * cos(2 pi f x + phi) + C. Parameters: A, f, phi, C."""
    x, y, sigma = _arrays(x, y, sigma)
    f = _freq_guess(x, y)
    p0 = [np.ptp(y) / 2, f, _phase_guess(x, y, f), np.mean(y)]
    bounds = ([0, 0, -2 * np.pi, -np.inf], [np.inf, np.inf, 2 * np.pi, np.inf])
    return _fit(cosine, ['A', 'f', 'phi', 'C'], x, y, sigma, p0, bounds)


def damped_cosine(x, A, tau, f, phi, C):
    return A * np.exp(-x / tau) * np.cos(2 * np.pi * f * x + phi) + C


def fit_damped_cosine(x, y, sigma=None):
    """A * exp(-x / tau) * cos(2 pi f x + phi) + C. Parameters: A, tau, f, phi, C."""
    x, y, sigma = _arrays(x, y, sigma)
    f = _freq_guess(x, y)
    p0 = [np.ptp(y) / 2, np.ptp(x) / 2, f, _phase_guess(x, y, f), np.mean(y)]
    bounds = ([0, 0, 0, -2 * np.pi, -np.inf], [np.inf, np.inf, np.inf, 2 * np.pi, np.inf])
    return _fit(damped_cosine, ['A', 'tau', 'f', 'phi', 'C'], x, y, sigma, p0, bounds)


# %% calibration sequences
def fit_ramsey_xy(tau_us, s_x, s_y, sigma_x=None, sigma_y=None):
    """RamseyXY (single_qubit_sheets.sheet_ramsey with ramsey_axis 'x' and 'y'): the two traces are the two components
    of the precessing Bloch vector, so the frequency f (MHz for tau in us) has a sign:

        s_x = C + A exp(-t / t2) cos(2 pi f t + phi),    s_y = C + A exp(-t / t2) sin(2 pi f t + phi)

    s_x and s_y must be projected with the same projection. Parameters: A, C, f, phi, t2.
    """
    t, s_x, sigma_x = _arrays(tau_us, s_x, sigma_x)
    _, s_y, sigma_y = _arrays(tau_us, s_y, sigma_y)

    def model(x, A, C, f, phi, t2):
        tt, is_y = x
        angle = 2 * np.pi * f * tt + phi
        return C + A * np.exp(-tt / t2) * np.where(is_y, np.sin(angle), np.cos(angle))

    # starting values from the Bloch vector z = s_x + i s_y around its centre: f from the slope of its phase (where it
    # is long enough for the phase to be defined), phi from the phase at t = 0
    C = np.mean(np.concatenate([s_x, s_y]))
    z = (s_x - C) + 1j * (s_y - C)
    long = np.abs(z) > 0.3 * np.max(np.abs(z))
    slope, phi = np.polyfit(t[long], np.unwrap(np.angle(z[long])), 1)
    p0 = [np.max(np.abs(z)), C, slope / (2 * np.pi), phi, np.ptp(t)]

    x = (np.concatenate([t, t]), np.concatenate([np.zeros(len(t), bool), np.ones(len(t), bool)]))
    y = np.concatenate([s_x, s_y])
    sigma = None
    if sigma_x is not None:
        sigma = np.concatenate([sigma_x, sigma_y])
    bounds = ([0, -np.inf, -np.inf, -np.inf, 0], [np.inf, np.inf, np.inf, np.inf, np.inf])
    return _fit(model, ['A', 'C', 'f', 'phi', 't2'], x, y, sigma, p0, bounds)


def fit_fine_amplitude(n, p_e, theta0, sigma=None):
    """Error amplification (single_qubit_sheets.sheet_fine_amplitude): X/2, then n gates of the nominal angle theta0
    (pi for X, pi/2 for X/2) and the error d_theta (rad per gate):

        p_e = (1 - cos(pi/2 + eps + n (theta0 + d_theta))) / 2

    eps: angle error of the first X/2. p_e must be normalised with the readout of g and e (iq_projection 'reference'):
    near the equator the contrast cannot be told from the angle, so it is not a parameter. n should keep
    pi/2 + n theta0 on the equator (theta0 = pi: any n; theta0 = pi/2: n multiple of 4), where p_e is linear in the error.
    Parameters: eps, d_theta.

    Ambiguities, removed by the bounds: (eps, d_theta) and (pi - eps, -d_theta) give the same p_e, so eps (a small error
    of the first X/2) is kept in (-pi/2, pi/2); d_theta and d_theta + 2 pi / 4 give the same p_e for X/2 (n multiple of
    4), so d_theta is kept in (-theta0 / 2, theta0 / 2).
    """
    n, p_e, sigma = _arrays(n, p_e, sigma)

    def model(nn, eps, d_theta):
        return (1 - np.cos(np.pi / 2 + eps + nn * (theta0 + d_theta))) / 2

    # starting values: the best of a grid over the whole allowed range (the cost oscillates in d_theta with the
    # period 2 pi / max(n), the grid is much finer)
    eps_list = np.linspace(-1.5, 1.5, 31)
    d_list = np.linspace(-0.49, 0.49, 401) * theta0
    cost = np.zeros((len(eps_list), len(d_list)))
    for i in range(len(eps_list)):
        for j in range(len(d_list)):
            cost[i, j] = np.sum((p_e - model(n, eps_list[i], d_list[j])) ** 2)
    i_eps, i_d = np.unravel_index(np.argmin(cost), cost.shape)
    p0 = [eps_list[i_eps], d_list[i_d]]
    bounds = ([-np.pi / 2, -theta0 / 2], [np.pi / 2, theta0 / 2])
    return _fit(model, ['eps', 'd_theta'], n, p_e, sigma, p0, bounds)


# %% 2D maps of a two-level transition: sig[f_drive, x]
def rabi_population(omega_mhz, delta_mhz, tau_us):
    """Excited population after a square pulse on the ground state: Rabi frequency omega and detuning delta (MHz),
    pulse length tau_us (us).

        P = omega^2 / (omega^2 + delta^2) * sin^2(pi sqrt(omega^2 + delta^2) tau)
    """
    omega_r = np.sqrt(omega_mhz ** 2 + delta_mhz ** 2)       # generalised Rabi frequency
    return (omega_mhz / omega_r) ** 2 * np.sin(np.pi * omega_r * tau_us) ** 2


def _map(x, f_drive, sig, sigma):
    """Axes and data of a 2D map [f_drive, x] as flat arrays for curve_fit."""
    X, F = np.meshgrid(x, f_drive)
    sig = np.asarray(sig, dtype=float).ravel()
    if sigma is not None:
        sigma = np.asarray(sigma, dtype=float).ravel()
    return (X.ravel(), F.ravel()), sig, sigma


def fit_rabi_vs_gain(gain, f_drive, sig, tau_us, sigma=None):
    """Rabi map of a square pulse of fixed length tau_us:  sig = C + A * P(gain, f_drive).

    The Rabi frequency is proportional to the gain; gain_pi is the gain of a pi pulse on resonance:
    omega = gain / (2 gain_pi tau_us).
    gain, f_drive (Hz): 1D axes; sig, sigma: 2D arrays [f_drive, gain]. Parameters: A, C, f0_hz, gain_pi.
    """
    def model(x, A, C, f0_hz, gain_pi):
        g, f = x
        return C + A * rabi_population(g / (2 * gain_pi * tau_us), (f - f0_hz) / 1e6, tau_us)

    # starting values from the row with the strongest oscillation (closest to resonance):
    # there sig = C + A (1 - cos(2 pi f g)) / 2, f = 1 / (2 gain_pi)
    sig_2d = np.asarray(sig, dtype=float)
    i = np.argmax(np.std(sig_2d, axis=1))
    sigma_row = None
    if sigma is not None:
        sigma_row = sigma[i]
    row = fit_cosine(gain, sig_2d[i], sigma=sigma_row)
    A1, f, phi, C1 = row.params['A'], row.params['f'], row.params['phi'], row.params['C']
    p0 = [-2 * A1 * np.cos(phi), C1 + A1 * np.cos(phi), f_drive[i], 1 / (2 * f)]

    x, y, s = _map(gain, f_drive, sig, sigma)
    bounds = ([-np.inf, -np.inf, -np.inf, 0], [np.inf, np.inf, np.inf, np.inf])
    return _fit(model, ['A', 'C', 'f0_hz', 'gain_pi'], x, y, s, p0, bounds)


def fit_rabi_vs_time(tau_us, f_drive, sig, sigma=None):
    """Rabi map of a square pulse of fixed gain, length tau_us swept:  sig = C + A * P(tau, f_drive).

    tau_pi_us is the length of a pi pulse on resonance: omega = 1 / (2 tau_pi_us).
    tau_us, f_drive (Hz): 1D axes; sig, sigma: 2D arrays [f_drive, tau]. Parameters: A, C, f0_hz, tau_pi_us.
    """
    def model(x, A, C, f0_hz, tau_pi_us):
        t, f = x
        return C + A * rabi_population(1 / (2 * tau_pi_us), (f - f0_hz) / 1e6, t)

    # starting values from the row with the strongest oscillation:
    # there sig = C + A (1 - cos(2 pi f t)) / 2, f = 1 / (2 tau_pi)
    sig_2d = np.asarray(sig, dtype=float)
    i = np.argmax(np.std(sig_2d, axis=1))
    sigma_row = None
    if sigma is not None:
        sigma_row = sigma[i]
    row = fit_damped_cosine(tau_us, sig_2d[i], sigma=sigma_row)
    A1, f, phi, C1 = row.params['A'], row.params['f'], row.params['phi'], row.params['C']
    p0 = [-2 * A1 * np.cos(phi), C1 + A1 * np.cos(phi), f_drive[i], 1 / (2 * f)]

    x, y, s = _map(tau_us, f_drive, sig, sigma)
    bounds = ([-np.inf, -np.inf, -np.inf, 0], [np.inf, np.inf, np.inf, np.inf])
    return _fit(model, ['A', 'C', 'f0_hz', 'tau_pi_us'], x, y, s, p0, bounds)


def fit_ramsey(tau_us, f_drive, sig, sigma=None):
    """Ramsey map (pi/2 - delay tau - pi/2 for each drive frequency):

        sig = C + A * (1 + exp(-tau / t2) cos(2 pi delta (tau + t0))) / 2,   delta = f_drive - f0_hz (MHz)

    t0_us: the detuning also acts during the pi/2 pulses, so the phase grows as if the free evolution were longer by
    t0 (of the order of the pulse length). The fringe frequency |delta| is smallest at f_drive = f0_hz.
    tau_us, f_drive (Hz): 1D axes; sig, sigma: 2D arrays [f_drive, tau]. Parameters: A, C, f0_hz, t2_us, t0_us.
    """
    def model(x, A, C, f0_hz, t2_us, t0_us):
        t, f = x
        delta = (f - f0_hz) / 1e6
        return C + A * (1 + np.exp(-t / t2_us) * np.cos(2 * np.pi * delta * (t + t0_us))) / 2

    # starting values:
    # f0_hz: centre of the V that the fringe frequencies make, |delta| = |f_drive - f0| (all rows together: the rows
    #        near resonance have less than one fringe, their own frequency is not reliable)
    # A, C:  the range of the data; sign of A: the trace closest to resonance starts at C + A (P = 1). (Off resonance
    #        the traces do not start there: t0 and the detuned pi/2 pulses shift their phase.)
    # t0 = 0
    sig_2d = np.asarray(sig, dtype=float)
    fringe_mhz = np.zeros(len(sig_2d))
    for i in range(len(sig_2d)):
        fringe_mhz[i] = _freq_guess(tau_us, sig_2d[i])
    f0_list = np.linspace(f_drive[0], f_drive[-1], 8 * len(f_drive))
    cost = np.zeros(len(f0_list))
    for k in range(len(f0_list)):
        cost[k] = np.sum(np.abs(fringe_mhz - np.abs(f_drive - f0_list[k]) / 1e6))
    f0_hz = f0_list[np.argmin(cost)]
    i0 = np.argmin(np.abs(f_drive - f0_hz))
    if sig_2d[i0, 0] > np.mean(sig_2d):
        A0, C0 = np.ptp(sig_2d), np.min(sig_2d)
    else:
        A0, C0 = -np.ptp(sig_2d), np.max(sig_2d)
    p0 = [A0, C0, f0_hz, np.ptp(tau_us) / 2, 0]

    x, y, s = _map(tau_us, f_drive, sig, sigma)
    bounds = ([-np.inf, -np.inf, -np.inf, 0, -np.inf], [np.inf, np.inf, np.inf, np.inf, np.inf])
    return _fit(model, ['A', 'C', 'f0_hz', 't2_us', 't0_us'], x, y, s, p0, bounds)

