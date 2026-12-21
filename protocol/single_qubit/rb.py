"""Randomized benchmarking: the sheet (sheet_rb) and the analysis of its file (fit_rb, plot_rb; leakage: fit_lrb,
plot_lrb).

    xilinx_1.register_sweep(sheet_rb, **load_conf(params, pulse_shape='patch_m3', cal_shape=cal_shape, rb_seed=0,
                                                  rb_length=1, rb_final='g', rb_interleave=''))
    result = fit_rb(data_dir / file_name, data_dir / single_shot_file_name)
    plot_rb(ax, result)
    print(result['summary'])
"""
import numpy as np
import xarray as xr
from scipy.optimize import curve_fit

from single_qubit_sheets import set_qubit_resonator, readout
from composer_v1 import sequence
from pulses import readout_pulse, rb_pulses, ef_pulse, cal_pulse
from clifford import CLIFFORDS, recovery
from iq_processing import iq_projection

# mean number of pulses per Clifford: 44 / 24 = 1.83
_n_pulses = 0
for _clifford in CLIFFORDS:
    _n_pulses += len(_clifford)
PULSES_PER_CLIFFORD = _n_pulses / len(CLIFFORDS)


def decay(m, A, p):
    """Standard RB, difference method: the signal decays to 0."""
    return A * p ** m


def decay_to_half(m, A, p):
    """Standard RB, P(g) from the g / e references: it decays to 1/2."""
    return A * p ** m + 0.5


def curve_name(gate, shape, test):
    """Label of the curve of rb_interleave gate: standard RB (''), a wait ('I'), or an interleaved gate."""
    if gate == '':
        return f'{shape} standard'
    if gate == 'I':
        return f'idle (X_ge of {test})'
    return f'{test} {gate}'


def sheet_rb(xilinx_1):
    """Randomized benchmarking: rb_length random Cliffords (random generator seeded with rb_seed), the Clifford that
    undoes them, then rb_final, readout. rb_final: the ideal final state,
        'g': nothing after the recovery Clifford;
        'e': X_ge after it;
        'f': X_ge, then X_ef after it.
    The final X_ge and X_ef are the calibrated pulses of cal_shape (load_conf: cal_shape, cal_cal), independent of the
    pulses under test: with 'f' as well, rb_length = 0 gives the g / e / f references in the same file, from which
    fit_lrb finds the population of f after the sequence (leakage RB). 'g' and 'e': the difference of the two signals
    has no offset and needs no g / e references (fit_rb). cal_shape None: the final X_ge of pulse_shape, no X_ef
    (rb_final 'g' and 'e' only).

    Interleaved RB: rb_interleave = name of a pulse (e.g. 'X_ge', 'X_ge/2', 'I'), of the shape test_shape (calibration
    test_cal), played after each random Clifford; the recovery Clifford includes it. rb_interleave = '': standard RB.
    Gate error r = (1 - p_interleaved / p_standard) / 2. 'I': a wait as long as X_ge of test_shape (load_conf: by
    default test_shape = pulse_shape).

    The Cliffords are made of the pulses of pulses.rb_pulses of the shape pulse_shape (calibration pulse_cal).
    """
    set_qubit_resonator(xilinx_1)

    pulses = {'ro_a': readout_pulse(xilinx_1)}
    pulses.update(rb_pulses(xilinx_1, xilinx_1.pulse_shape, xilinx_1.pulse_cal))
    test_pulses = rb_pulses(xilinx_1, xilinx_1.test_shape, xilinx_1.test_cal)
    for name in test_pulses:
        pulses['test_' + name] = test_pulses[name]
    # the final pulses (rb_final 'e', 'f'): calibrated pulses of cal_shape, so that the g / e / f references at
    # rb_length 0 do not depend on the pulses under test. X_ef: its phase does not matter (only the population of f)
    if xilinx_1.cal_shape is not None:
        pulses['final X_ge'] = cal_pulse(xilinx_1, xilinx_1.cal_shape, xilinx_1.cal_cal['X_ge'])
        x_ef = xilinx_1.cal_cal['X_ef']
        pulses['final X_ef'] = ef_pulse(xilinx_1, x_ef['tau_us'], x_ef['gain'], xilinx_1.cal_shape)
        final_x = 'final X_ge'
    else:
        final_x = 'X_ge'

    rng = np.random.default_rng(xilinx_1.rb_seed)
    names = []                                       # ideal gates, for the recovery Clifford
    played = []                                      # pulses played: the interleaved one is the test pulse
    for c in rng.integers(len(CLIFFORDS), size=xilinx_1.rb_length):
        names += CLIFFORDS[c]
        played += CLIFFORDS[c]
        if xilinx_1.rb_interleave:
            names.append(xilinx_1.rb_interleave)
            played.append('test_' + xilinx_1.rb_interleave)
    played += CLIFFORDS[recovery(names)]
    if xilinx_1.rb_final == 'e':
        played.append(final_x)                       # ideally ends in e
    elif xilinx_1.rb_final == 'f':
        played.append(final_x)                       # ideally ends in f
        played.append('final X_ef')
    elif xilinx_1.rb_final != 'g':
        raise ValueError(f"rb_final must be 'g', 'e' or 'f', not {xilinx_1.rb_final!r}")

    seq = sequence(soc=xilinx_1.soccfg, pulse_kit=pulses)
    qubit_pulses = list(pulses)
    qubit_pulses.remove('ro_a')
    seq.add_waveforms(xilinx_1.dr_ch_q, qubit_pulses)                # the same for all sequences: uploaded once
    for name in played:
        seq.add_pulse_after(xilinx_1.dr_ch_q, name)
    readout(xilinx_1, seq, seq.end_us(xilinx_1.dr_ch_q))


# %% analysis
def fit_rb(path, single_shot_path=None):
    """Fit of the RB file path: for each rb_interleave A p^m (+ 1/2), and the fidelities.

    With rb_final 'g' and 'e' in the file ('difference'): S_g - S_e projected on its direction at the shortest length,
    no references needed ('f', if measured, is not used here: fit_lrb). Otherwise ('reference'): P(g) from the g / e
    references (fine_reference 'g', 'e') of the single-shot file single_shot_path.
    Files before 2026-12-10 have rb_final 0 and 1: read as 'g' and 'e'.

    Returns a dict: method, pulse_shape, test_shape, m (numbers of Cliffords), curves {rb_interleave: {mean, err, A, p,
    dp}}, model, the fidelities (f_pulse: per pulse of standard RB; f_gate {rb_interleave: (F, dF)} relative to it;
    f_ctrl: X_ge relative to I), lines (one line per result) and summary (one line).
    """
    with xr.open_zarr(path, consolidated=False) as f:
        iq_exp = f.load().squeeze()['rfsoc4x2_1_ch1_iq']    # reps x rb_seed x rb_length (x rb_interleave) (x rb_final)
    iq_ave = iq_exp.mean(dim='rfsoc4x2_1_reps')

    if 'rfsoc4x2_1_rb_interleave' not in iq_ave.dims:      # one rb_interleave only: its scalar coordinate -> a dim
        iq_ave = iq_ave.expand_dims('rfsoc4x2_1_rb_interleave')
    m = iq_ave['rfsoc4x2_1_rb_length'].values

    if 'rfsoc4x2_1_rb_final' in iq_ave.dims:
        method = 'difference'
        finals = iq_ave['rfsoc4x2_1_rb_final'].values
        if finals.dtype.kind in 'iuf':                     # files before 2026-12-10: rb_final 0 (g) and 1 (e)
            names = []
            for value in finals:
                names.append({0: 'g', 1: 'e'}[int(value)])
            iq_ave = iq_ave.assign_coords(rfsoc4x2_1_rb_final=names)
        diff = iq_ave.sel(rfsoc4x2_1_rb_final='g') - iq_ave.sel(rfsoc4x2_1_rb_final='e')
        axis = diff.isel(rfsoc4x2_1_rb_length=0).mean().item()   # direction of the difference at the shortest length
        sig_all = np.real(diff * np.conj(axis / abs(axis)))       # projection on it (|diff| would be biased up by the noise)
        model = decay
    else:
        method = 'reference'
        with xr.open_zarr(single_shot_path, consolidated=False) as f:
            ref = f.load().squeeze()['rfsoc4x2_1_ch1_iq'].mean(dim='rfsoc4x2_1_reps')
        z_g = ref.sel(rfsoc4x2_1_fine_reference='g').item()         # prepared g
        z_e = ref.sel(rfsoc4x2_1_fine_reference='e').item()         # prepared e
        p_e, _ = iq_projection(iq_ave, method='reference', g=z_g, e=z_e)
        sig_all = 1 - p_e                                          # P(g)
        model = decay_to_half

    curves = {}
    for gate in iq_ave['rfsoc4x2_1_rb_interleave'].values:
        sig = sig_all.sel(rfsoc4x2_1_rb_interleave=gate).transpose('rfsoc4x2_1_rb_seed', 'rfsoc4x2_1_rb_length').values
        mean = sig.mean(axis=0)
        err = sig.std(axis=0, ddof=1) / np.sqrt(sig.shape[0])          # spread of the random sequences
        popt, pcov = curve_fit(model, m, mean, p0=[mean[0], 0.99], sigma=err)
        A, p = popt
        curves[str(gate)] = {'mean': mean, 'err': err, 'A': A, 'p': p, 'dp': np.sqrt(pcov[1, 1])}

    shape = iq_exp.rfsoc4x2_1_pulse_shape.item()
    test = iq_exp.rfsoc4x2_1_test_shape.item()
    result = {'method': method, 'pulse_shape': shape, 'test_shape': test, 'm': m, 'curves': curves, 'model': model,
              'f_gate': {}, 'lines': []}
    if '' in curves:                                   # standard RB: per pulse, and each gate relative to it
        p0, dp0 = curves['']['p'], curves['']['dp']
        result['f_pulse'] = (1 - (1 - p0) / 2 / PULSES_PER_CLIFFORD, dp0 / 2 / PULSES_PER_CLIFFORD)
        result['lines'].append(f"{shape}: F_pulse = {result['f_pulse'][0]:.5f} ± {result['f_pulse'][1]:.5f}")
        for gate, c in curves.items():
            if gate == '':
                continue
            p, dp = c['p'], c['dp']
            result['f_gate'][gate] = (1 - (1 - p / p0) / 2, p / p0 * np.hypot(dp / p, dp0 / p0) / 2)
            f, df = result['f_gate'][gate]
            result['lines'].append(f"{curve_name(gate, shape, test)}: F = {f:.5f} ± {df:.5f}")
    if 'I' in curves and 'X_ge' in curves:             # X_ge relative to a wait as long: the error of the control alone
        pX, dpX = curves['X_ge']['p'], curves['X_ge']['dp']
        pI, dpI = curves['I']['p'], curves['I']['dp']
        result['f_ctrl'] = (1 - (1 - pX / pI) / 2, pX / pI * np.hypot(dpX / pX, dpI / pI) / 2)
        result['lines'].append(f"{test} X_ge / I: F = {result['f_ctrl'][0]:.5f} ± {result['f_ctrl'][1]:.5f}")
    result['summary'] = method + ', ' + ', '.join(result['lines'])
    return result


def plot_rb(ax, result, gates=None):
    """The points and the fits of fit_rb on ax, one curve per rb_interleave in gates (None: all of the file): standard
    RB labelled with pulse_shape (the pulses of the Cliffords), an interleaved gate with test_shape."""
    if gates is None:
        gates = list(result['curves'])
    m_sim = np.linspace(0, result['m'][-1], 401)
    for gate in gates:
        c = result['curves'][gate]
        name = curve_name(gate, result['pulse_shape'], result['test_shape'])
        eb = ax.errorbar(result['m'], c['mean'], yerr=c['err'], fmt='o', label=f"{name}: p = {c['p']:.5f}")
        ax.plot(m_sim, result['model'](m_sim, c['A'], c['p']), color=eb[0].get_color())
    ax.set_xlabel('Number of Cliffords')
    if result['method'] == 'difference':
        ax.set_ylabel('S_g - S_e (projection)')
    else:
        ax.set_ylabel('P(g)')


# %% leakage RB
def lrb_model(m, A, lam):
    """Leakage RB: population of the computational subspace after m Cliffords, A + (1 - A) lam^m (Wood and Gambetta,
    PRA 97, 032306; B = 1 - A since the sequence starts in the computational subspace)."""
    return A + (1 - A) * lam ** m


def fit_lrb(path):
    """Leakage RB from the RB file path measured with rb_final 'g', 'e' and 'f' and with rb_length 0.

    References: the averaged IQ at rb_length = 0 for rb_final 'g', 'e', 'f' (no random Clifford: the prepared g, e, f),
    over all seeds. For rb_length > 0, z - z_g = P_e (z_e - z_g) + P_f (z_f - z_g) gives P_f of each sequence ending in
    'g' and in 'e' (the final X_ge does not touch f, so both give the leaked population); their mean is used.
    P_comp = 1 - P_f, averaged over the seeds, is fitted with A + (1 - A) lam^m (lrb_model):
        leakage per Clifford L1 = (1 - A)(1 - lam), seepage L2 = A (1 - lam); per pulse: / PULSES_PER_CLIFFORD.
    While P_f still grows linearly (small leakage, short sequences) only the slope, L1, is determined; L2 then has a
    large error.

    Returns a dict: pulse_shape, test_shape, m, sin_angle (of z_f - z_g to z_e - z_g: near 0, f is not separable),
    curves {rb_interleave: {mean (P_f), err, A, lam, L1, dL1, L2, dL2}} (fit entries missing if the fit failed),
    lines and summary.
    """
    with xr.open_zarr(path, consolidated=False) as f:
        iq_exp = f.load().squeeze()['rfsoc4x2_1_ch1_iq']
    iq_ave = iq_exp.mean(dim='rfsoc4x2_1_reps')
    if 'rfsoc4x2_1_rb_interleave' not in iq_ave.dims:
        iq_ave = iq_ave.expand_dims('rfsoc4x2_1_rb_interleave')

    m_all = iq_ave['rfsoc4x2_1_rb_length'].values
    if m_all[0] != 0:
        raise ValueError('fit_lrb: rb_length must start with 0 (the g / e / f references)')
    m = m_all[1:]

    # references: rb_length 0, all seeds and rb_interleave (no Clifford, no interleaved gate)
    ref = iq_ave.sel(rfsoc4x2_1_rb_length=0)
    z_g = ref.sel(rfsoc4x2_1_rb_final='g').mean().item()
    z_e = ref.sel(rfsoc4x2_1_rb_final='e').mean().item()
    z_f = ref.sel(rfsoc4x2_1_rb_final='f').mean().item()
    a = z_e - z_g
    b = z_f - z_g
    sin_angle = abs((np.conj(a) * b).imag) / abs(a) / abs(b)
    M_inv = np.linalg.inv(np.array([[a.real, b.real],
                                    [a.imag, b.imag]]))

    shape = iq_exp.rfsoc4x2_1_pulse_shape.item()
    test = iq_exp.rfsoc4x2_1_test_shape.item()
    result = {'pulse_shape': shape, 'test_shape': test, 'm': m, 'sin_angle': sin_angle, 'curves': {}, 'lines': []}
    for gate in iq_ave['rfsoc4x2_1_rb_interleave'].values:
        p_f_ends = []
        for final in ['g', 'e']:
            z = iq_ave.sel(rfsoc4x2_1_rb_interleave=gate, rfsoc4x2_1_rb_final=final)
            z = z.transpose('rfsoc4x2_1_rb_seed', 'rfsoc4x2_1_rb_length').values[:, 1:]    # seeds x m (> 0)
            d = z - z_g
            pops = np.tensordot(M_inv, np.stack([d.real, d.imag]), axes=1)                 # [P_e, P_f]
            p_f_ends.append(pops[1])
        p_f = (p_f_ends[0] + p_f_ends[1]) / 2                                             # seeds x m
        mean = p_f.mean(axis=0)
        err = p_f.std(axis=0, ddof=1) / np.sqrt(p_f.shape[0])
        c = {'mean': mean, 'err': err}
        try:
            p_comp = 1 - mean
            slope = max(np.polyfit(m, mean, 1)[0], 1e-6)          # P_f ~ L1 m at the start: initial guess
            lam0 = 0.99
            A0 = min(max(1 - slope / (1 - lam0), 0.01), 0.99)
            popt, pcov = curve_fit(lrb_model, m, p_comp, p0=[A0, lam0], sigma=err, absolute_sigma=True,
                                   bounds=([0, 0], [1, 1]))
            A, lam = popt
            var_A, var_lam, cov_A_lam = pcov[0, 0], pcov[1, 1], pcov[0, 1]
            L1 = (1 - A) * (1 - lam)
            L2 = A * (1 - lam)
            dL1 = np.sqrt((1 - lam) ** 2 * var_A + (1 - A) ** 2 * var_lam + 2 * (1 - lam) * (1 - A) * cov_A_lam)
            dL2 = np.sqrt((1 - lam) ** 2 * var_A + A ** 2 * var_lam - 2 * (1 - lam) * A * cov_A_lam)
            c.update({'A': A, 'lam': lam, 'L1': L1, 'dL1': dL1, 'L2': L2, 'dL2': dL2})
            result['lines'].append(f"{curve_name(str(gate), shape, test)}: leakage per pulse = "
                                   f"{L1 / PULSES_PER_CLIFFORD:.2e} ± {dL1 / PULSES_PER_CLIFFORD:.1e}, "
                                   f"seepage per Clifford = {L2:.2e} ± {dL2:.1e}")
        except Exception as error:
            result['lines'].append(f"{curve_name(str(gate), shape, test)}: fit skipped ({error}); "
                                   f"P_f at m = {m[-1]}: {mean[-1]:.4f} ± {err[-1]:.4f}")
        result['curves'][str(gate)] = c
    result['summary'] = f'sin(angle e, f) = {sin_angle:.2f}, ' + ', '.join(result['lines'])
    return result


def plot_lrb(ax, result, gates=None):
    """P_f after m Cliffords (points: mean over the seeds) and the fit 1 - lrb_model of fit_lrb on ax."""
    if gates is None:
        gates = list(result['curves'])
    m_sim = np.linspace(0, result['m'][-1], 401)
    for gate in gates:
        c = result['curves'][gate]
        name = curve_name(gate, result['pulse_shape'], result['test_shape'])
        eb = ax.errorbar(result['m'], c['mean'], yerr=c['err'], fmt='o', label=name)
        if 'lam' in c:
            ax.plot(m_sim, 1 - lrb_model(m_sim, c['A'], c['lam']), color=eb[0].get_color())
    ax.axhline(0, color='gray', lw=0.5)
    ax.set_xlabel('Number of Cliffords')
    ax.set_ylabel('P(f)')
    ax.legend()
