"""AllXY: the sheet (sheet_allxy), the analysis of the AllXY file (fit_allxy, plot_allxy), and the calibration of the
drive detuning of a pulse (fit_allxy_detuning, plot_allxy_detuning).

    # AllXY of the pulses of a shape, with the references g, e, f of cal_shape
    xilinx_1.register_sweep(sheet_allxy, **load_conf(params, pulse_shape='patch_m3', cal_shape='gaussian_drag',
                                                     allxy_pair='g', allxy_detuning_gate='', allxy_detuning_hz=0))
    sweep allxy_pair over REFERENCES + ALLXY; result = fit_allxy(path); plot_allxy(ax, result)

    # detuning of X_ge of test_shape: the other pulses and the references of cal_shape
    load_conf(params, cal_shape=cal_shape, test_shape='patch_m3', allxy_pair='g', allxy_detuning_gate='X_ge', ...)
    sweep allxy_detuning_hz and allxy_pair over DETUNING_PAIRS['X_ge']
    result = fit_allxy_detuning(path); plot_allxy_detuning(ax, result); result['detuning_hz']
"""
import numpy as np
import xarray as xr

from single_qubit_sheets import set_qubit_resonator, readout
from composer_v1 import sequence
from pulses import readout_pulse, rb_pulses, cal_pulse, ef_pulse
from iq_processing import three_state_populations

# the 21 pairs of gates, the first letter played first: X, Y: pi; x, y: pi/2; I: a wait as long as X. Ideal P(e): 0 for
# the first 5, 1/2 for the next 12, 1 for the last 4 (Reed, PhD thesis, Yale 2013)
ALLXY = ['II', 'XX', 'YY', 'XY', 'YX',
         'xI', 'yI', 'xy', 'yx', 'xY', 'yX', 'Xy', 'Yx', 'xX', 'Xx', 'yY', 'Yy',
         'XI', 'YI', 'xx', 'yy']
ALLXY_IDEAL = np.array([0] * 5 + [0.5] * 12 + [1] * 4)

# the reference states, prepared with the calibrated pulses of cal_shape: g (no pulse), e (X_ge), f (X_ge, X_ef)
REFERENCES = ['g', 'e', 'f']

# detuning calibration: the references g, e, and the zig-zag pair of the gate, whose difference crosses 0 at the
# detuning that cancels the phase error. Xy / Yx: the pi pulse under test (its tilted axis leaves the state off the
# pole), then the pi/2 pulse of cal_shape maps that to z; xy / yx: both pulses are the pi/2 pulse under test.
# Calibrate X_ge, then X_ge/2.
DETUNING_PAIRS = {'X_ge': ['g', 'e', 'Xy', 'Yx'],
                  'X_ge/2': ['g', 'e', 'xy', 'yx']}


def sheet_allxy(xilinx_1):
    """AllXY: allxy_pair, an element of ALLXY (e.g. 'xY': X/2 then Y; Y = X * 1j as in sheet_rb), readout; or a
    reference state of REFERENCES (prepared with the calibrated pulses of cal_shape, cal_cal; 'f' needs cal_cal X_ef).

    allxy_detuning_gate '' (AllXY): all gates of the pairs of the shape pulse_shape (pulse_cal), the gate set under
    test. The pattern of the deviations from ALLXY_IDEAL shows the error: amplitude (steps), drive detuning or phase
    errors during the pulses (zig-zag between the pairs xY / yX, Xy / Yx: mostly the pi pulses; xy / yx: the pi/2
    pulses).

    allxy_detuning_gate 'X_ge' or 'X_ge/2' (detuning calibration): that gate (and its Y) of test_shape (test_cal),
    played with the drive detuning allxy_detuning_hz instead of its detuning_hz; the other gates (X_ge/2 and Y_ge/2
    for 'X_ge', X_ge and Y_ge for 'X_ge/2', and I) of cal_shape, so that the crossing measures the gate under test
    only (see DETUNING_PAIRS).
    """
    set_qubit_resonator(xilinx_1)

    pulses = {'ro_a': readout_pulse(xilinx_1)}
    gate = xilinx_1.allxy_detuning_gate
    if gate == '':
        pulses.update(rb_pulses(xilinx_1, xilinx_1.pulse_shape, xilinx_1.pulse_cal))
        names = {'I': 'I', 'X': 'X_ge', 'Y': 'Y_ge', 'x': 'X_ge/2', 'y': 'Y_ge/2'}
    else:
        # the gate under test: test_shape, with the detuning replaced (copies: the yaml values stay as they are)
        test_cal = dict(xilinx_1.test_cal)
        test_cal[gate] = dict(test_cal[gate])
        test_cal[gate]['detuning_hz'] = xilinx_1.allxy_detuning_hz
        test = rb_pulses(xilinx_1, xilinx_1.test_shape, test_cal)
        cal = rb_pulses(xilinx_1, xilinx_1.cal_shape, xilinx_1.cal_cal)
        for name in test:
            pulses['test ' + name] = test[name]
        for name in cal:
            pulses['cal ' + name] = cal[name]
        if gate == 'X_ge':
            names = {'I': 'cal I', 'X': 'test X_ge', 'Y': 'test Y_ge', 'x': 'cal X_ge/2', 'y': 'cal Y_ge/2'}
        elif gate == 'X_ge/2':
            names = {'I': 'cal I', 'X': 'cal X_ge', 'Y': 'cal Y_ge', 'x': 'test X_ge/2', 'y': 'test Y_ge/2'}
        else:
            raise ValueError(f"allxy_detuning_gate must be '', 'X_ge' or 'X_ge/2', not {gate!r}")

    # references: the calibrated pulses of cal_shape
    pulses['ref X_ge'] = cal_pulse(xilinx_1, xilinx_1.cal_shape, xilinx_1.cal_cal['X_ge'])
    if xilinx_1.allxy_pair == 'f':
        x_ef = xilinx_1.cal_cal['X_ef']
        pulses['ref X_ef'] = ef_pulse(xilinx_1, x_ef['tau_us'], x_ef['gain'], xilinx_1.cal_shape)

    seq = sequence(soc=xilinx_1.soccfg, pulse_kit=pulses)
    seq.add_waveforms(xilinx_1.dr_ch_q, list(names.values()) + ['ref X_ge'])   # the pairs of a file: uploaded once
    pair = xilinx_1.allxy_pair
    if pair == 'e':
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'ref X_ge')
    elif pair == 'f':
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'ref X_ge')
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'ref X_ef')                       # its phase does not matter
    elif pair != 'g':
        for letter in pair:
            seq.add_pulse_after(xilinx_1.dr_ch_q, names[letter])
    readout(xilinx_1, seq, seq.end_us(xilinx_1.dr_ch_q))


# %% analysis
def _populations(iq_exp):
    """P(e) (and P(f) if the file has the reference 'f') of every point from the references of the file.

    The references do not depend on the other axes (e.g. the detuning of a calibration scan, prepared with cal_shape):
    their mean over them. With g and e only: projection on the g -> e axis.
    Returns a dict: p_e, sigma_e, p_f, sigma_f (None without 'f'), sin_angle (None without 'f').
    """
    iq_ave = iq_exp.mean(dim='rfsoc4x2_1_reps')
    z_g = iq_ave.sel(rfsoc4x2_1_allxy_pair='g').mean().item()
    z_e = iq_ave.sel(rfsoc4x2_1_allxy_pair='e').mean().item()
    pairs = iq_exp['rfsoc4x2_1_allxy_pair'].values
    if 'f' in pairs:
        z_f = iq_ave.sel(rfsoc4x2_1_allxy_pair='f').mean().item()
        return three_state_populations(iq_exp, z_g, z_e, z_f, dim='rfsoc4x2_1_reps')

    a = z_e - z_g
    p_e_shots = np.real((iq_exp - z_g) * np.conj(a)) / abs(a) ** 2
    n = iq_exp.sizes['rfsoc4x2_1_reps']
    return {'p_e': p_e_shots.mean(dim='rfsoc4x2_1_reps'),
            'sigma_e': p_e_shots.std(dim='rfsoc4x2_1_reps', ddof=1) / np.sqrt(n),
            'p_f': None, 'sigma_f': None, 'sin_angle': None}


def fit_allxy(path):
    """P(e) (and P(f), with the reference 'f') of the AllXY file path in the order of ALLXY (do_sweep sorts the
    coordinate), their standard errors, the rms deviation of P(e) from ALLXY_IDEAL and the zig-zag (P(xY) - P(yX),
    P(Xy) - P(Yx): mostly the pi pulses; P(xy) - P(yx): the pi/2 pulses). P(e) is on the scale of the references of
    cal_shape: II and XI show their own errors.

    Returns a dict: pulse_shape, p_e, sigma, p_f, sigma_f (None without 'f'), sin_angle, rms, zigzag {'xY-yX', 'Xy-Yx',
    'xy-yx'}.
    """
    with xr.open_zarr(path, consolidated=False) as f:
        iq_exp = f.load().squeeze()['rfsoc4x2_1_ch1_iq']
    pops = _populations(iq_exp)
    p_e = pops['p_e'].sel(rfsoc4x2_1_allxy_pair=ALLXY).values
    sigma = pops['sigma_e'].sel(rfsoc4x2_1_allxy_pair=ALLXY).values
    p_f, sigma_f = None, None
    if pops['p_f'] is not None:
        p_f = pops['p_f'].sel(rfsoc4x2_1_allxy_pair=ALLXY).values
        sigma_f = pops['sigma_f'].sel(rfsoc4x2_1_allxy_pair=ALLXY).values
    p = dict(zip(ALLXY, p_e))
    return {'pulse_shape': iq_exp.rfsoc4x2_1_pulse_shape.item(),
            'p_e': p_e, 'sigma': sigma, 'p_f': p_f, 'sigma_f': sigma_f, 'sin_angle': pops['sin_angle'],
            'rms': np.sqrt(np.mean((p_e - ALLXY_IDEAL) ** 2)),
            'zigzag': {'xY-yX': p['xY'] - p['yX'], 'Xy-Yx': p['Xy'] - p['Yx'], 'xy-yx': p['xy'] - p['yx']}}


def plot_allxy(ax, result):
    """P(e) of fit_allxy against the ideal steps on ax, and P(f) if measured."""
    k = np.arange(len(ALLXY))
    ax.step(k, ALLXY_IDEAL, where='mid', color='k', lw=0.8, label='ideal')
    ax.errorbar(k, result['p_e'], yerr=result['sigma'], fmt='o', label='P(e)')
    if result['p_f'] is not None:
        ax.errorbar(k, result['p_f'], yerr=result['sigma_f'], fmt='s', ms=4, label='P(f)')
    ax.set_xticks(k)
    ax.set_xticklabels(ALLXY)
    ax.set_ylabel('Population')
    z = result['zigzag']
    ax.set_title(f"{result['pulse_shape']}: AllXY, rms deviation from ideal = {result['rms']:.4f}, "
                 f"xY-yX = {z['xY-yX']:+.3f}, Xy-Yx = {z['Xy-Yx']:+.3f}, xy-yx = {z['xy-yx']:+.3f}")
    ax.legend(loc='upper left')


def fit_allxy_detuning(path):
    """Detuning calibration file path (allxy_detuning_hz x the pairs DETUNING_PAIRS[allxy_detuning_gate]): the difference
    of the two zig-zag pairs vs the detuning, and its zero crossing.

    The difference is linear in the detuning only near the crossing (further away it bends back, like a sine): a
    weighted cubic polynomial through all points; the crossing is its real root inside the scan with the smallest
    |detuning| (NaN if it has no root inside the scan). Standard error of the crossing: the error of the
    polynomial there over its slope (covariance scaled with the residuals).

    Returns a dict: pulse_shape (the shape under test, test_shape), gate, pairs, detuning (Hz), diff, err, poly
    (coefficients, x in MHz), detuning_hz (crossing), sigma_hz (its standard error).
    """
    with xr.open_zarr(path, consolidated=False) as f:
        iq_exp = f.load().squeeze()['rfsoc4x2_1_ch1_iq']
    gate = iq_exp.rfsoc4x2_1_allxy_detuning_gate.item()
    pairs = DETUNING_PAIRS[gate][2:]
    pops = _populations(iq_exp)
    p_e, sigma = pops['p_e'], pops['sigma_e']

    detuning = p_e['rfsoc4x2_1_allxy_detuning_hz'].values
    diff = (p_e.sel(rfsoc4x2_1_allxy_pair=pairs[0]) - p_e.sel(rfsoc4x2_1_allxy_pair=pairs[1])).values
    err = np.hypot(sigma.sel(rfsoc4x2_1_allxy_pair=pairs[0]), sigma.sel(rfsoc4x2_1_allxy_pair=pairs[1])).values

    x_mhz = detuning * 1e-6
    poly, cov = np.polyfit(x_mhz, diff, 3, w=1 / err, cov=True)
    roots = np.roots(poly)
    roots = roots[np.isreal(roots)].real
    roots = roots[(roots > x_mhz.min()) & (roots < x_mhz.max())]
    crossing, sigma_x = np.nan, np.nan
    if len(roots) > 0:
        crossing = roots[np.argmin(np.abs(roots))]                 # several: the smallest detuning
        powers = crossing ** np.arange(3, -1, -1)                  # d(poly(x)) / d(coefficients)
        sigma_x = np.sqrt(powers @ cov @ powers) / abs(np.polyval(np.polyder(poly), crossing))
    return {'pulse_shape': iq_exp.rfsoc4x2_1_test_shape.item(), 'gate': gate, 'pairs': pairs,
            'detuning': detuning, 'diff': diff, 'err': err, 'poly': poly,
            'detuning_hz': crossing * 1e6, 'sigma_hz': sigma_x * 1e6}


def plot_allxy_detuning(ax, result):
    """The zig-zag difference of fit_allxy_detuning vs the detuning, its cubic and crossing, on ax."""
    x_mhz = result['detuning'] * 1e-6
    x_sim = np.linspace(x_mhz[0], x_mhz[-1], 401)
    ax.errorbar(x_mhz, result['diff'], yerr=result['err'], fmt='o', label=f"P({result['pairs'][0]}) - P({result['pairs'][1]})")
    ax.plot(x_sim, np.polyval(result['poly'], x_sim), color='C0')
    ax.axhline(0, color='k', lw=0.8)
    ax.axvline(result['detuning_hz'] * 1e-6, color='k', ls='--', lw=0.8)
    ax.set_xlabel('Drive detuning (MHz)')
    ax.set_ylabel('Zig-zag difference')
    ax.set_title(f"{result['pulse_shape']} {result['gate']}: detuning = {result['detuning_hz'] * 1e-6:+.3f} "
                 f"± {result['sigma_hz'] * 1e-6:.3f} MHz")
    ax.legend()
