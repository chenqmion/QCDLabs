"""Sheets: one function per experiment. A sheet reads its parameters from the attributes of the card (set by
register_sweep / sweep, see params.load_conf) and builds the config: nets and tProc sweeps (set_qubit_resonator) and the
pulse sequence. The pulses (calibration -> envelopes): pulses.py. Randomized benchmarking: rb.py; AllXY: allxy.py."""
import os
import sys

import numpy as np

_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(_root, 'instrument', 'xilinx_qick'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from class_net import net
from class_sweep import sweep
from composer_v1 import sequence
from pulses import (scale, readout_pulse, ge_pulse, cal_pulse, calibrated_pulses, ef_pulse, add_ef_pulse, phase_shifted,
                    truncated, zero_padded, reference_pulses)


# %% nets and tProc sweeps
def _start(value):
    """Value of a parameter that is a scalar, or the first value of a tProc sweep [start, stop, n]."""
    if np.isscalar(value):
        return value
    return value[0]


def add_sweep(xilinx_1, name, dr_ch, var, value, unit, label):
    """tProc sweep of a generator register if value = [start, stop, n] (divided by unit for QICK); none for a scalar.

    The data axis of the sweep is called label. The order of the add_sweep calls sets the order of the data axes.
    """
    if np.isscalar(value):
        return
    start, stop, expts = value
    sw = sweep(soc=xilinx_1.soccfg)
    sw.add(dr_ch, var, start / unit, stop / unit, expts, label=label)
    xilinx_1.add(name, sw)


def set_qubit_resonator(xilinx_1):
    """Nets of the qubit line (q) and the resonator line (a), and their tProc sweeps.

    dr_freq_ge_hz (carrier of the qubit line), dr_freq_a_hz, gain_a: scalar or tProc sweep [start, stop, n].
    """
    # qubit
    f_q_mhz = _start(xilinx_1.dr_freq_ge_hz) / 1e6
    xilinx_1.add('nt_q', net(soc=xilinx_1.soccfg, dr_ch=xilinx_1.dr_ch_q, ro_ch=xilinx_1.ro_ch_q, dr_frequency=f_q_mhz))
    add_sweep(xilinx_1, 'sw_freq_ge', xilinx_1.dr_ch_q, 'freq', xilinx_1.dr_freq_ge_hz, 1e6, 'dr_freq_ge_hz')

    # resonator: the readout (ADC) is demodulated at the drive frequency
    f_a_mhz = _start(xilinx_1.dr_freq_a_hz) / 1e6
    xilinx_1.add('nt_a', net(soc=xilinx_1.soccfg, dr_ch=xilinx_1.dr_ch_a, ro_ch=xilinx_1.ro_ch_a,
                             dr_frequency=f_a_mhz, ro_frequency=f_a_mhz))
    add_sweep(xilinx_1, 'sw_freq_a', xilinx_1.dr_ch_a, 'freq', xilinx_1.dr_freq_a_hz, 1e6, 'dr_freq_a_hz')
    add_sweep(xilinx_1, 'sw_gain_a', xilinx_1.dr_ch_a, 'gain', xilinx_1.gain_a, 1, 'gain_a')


# %% readout
def readout(xilinx_1, seq, t_ro_us):
    """Readout pulse at t_ro_us, ADC window at the end of the readout pulse, then sleep."""
    seq.add_pulse(xilinx_1.dr_ch_a, t_ro_us, 'ro_a')
    seq.add_measure(xilinx_1.ro_ch_a, t_ro_us + (xilinx_1.tau_a_us - xilinx_1.tau_adc_us), xilinx_1.tau_adc_us)
    seq.add_sleep(xilinx_1.sleep_us)

    xilinx_1.add('sq_dr', seq.dr_sequence)
    xilinx_1.add('sq_wf', seq.dr_waveforms)
    xilinx_1.add('sq_ro', seq.ro_sequence)


# %% sheets
def sheet_punch_out(xilinx_1):
    """Readout pulse only: resonator response vs readout frequency (dr_freq_a_hz) and power (gain_a)."""
    set_qubit_resonator(xilinx_1)

    pulses = {'ro_a': readout_pulse(xilinx_1)}

    seq = sequence(soc=xilinx_1.soccfg, pulse_kit=pulses)
    readout(xilinx_1, seq, 0)


def sheet_rabi(xilinx_1):
    """n_pulse pulses back to back on the transition ('ge' or 'ef'), readout.

    ge: pulse of the shape pulse_shape, length tau_ge_us, gain gain_ge. Amplitude Rabi: gain_ge = [start, stop, n]
        (tProc sweep). Time Rabi: scalar gain_ge, software sweep of tau_ge_us (not for a pulse from pulse_file, whose
        length is fixed).
    ef: pulse of the shape pulse_shape at dr_freq_ef_hz, length tau_ef_us, gain gain_ef, between two pi pulses X_ge
        (the first prepares e, the second maps e back to g). gain_ef and dr_freq_ef_hz are swept in software.
    n_pulse > 1: the rotation angle is n_pulse times that of one pulse, e.g. n_pulse = 2 calibrates X_ge/2 as a Rabi,
    a larger n_pulse amplifies the error of the gain.
    """
    set_qubit_resonator(xilinx_1)

    if xilinx_1.transition == 'ge':
        add_sweep(xilinx_1, 'sw_gain_ge', xilinx_1.dr_ch_q, 'gain', xilinx_1.gain_ge, 1, 'gain_ge')
        pulses = {'ro_a': readout_pulse(xilinx_1),
                  'rabi': ge_pulse(xilinx_1, xilinx_1.pulse_shape, xilinx_1.tau_ge_us, 1)}
        scale(pulses['rabi'], xilinx_1.gain_ge)

        seq = sequence(soc=xilinx_1.soccfg, pulse_kit=pulses)
        for _ in range(xilinx_1.n_pulse):
            seq.add_pulse_after(xilinx_1.dr_ch_q, 'rabi')

    elif xilinx_1.transition == 'ef':
        pulses = calibrated_pulses(xilinx_1, ['X_ge'])
        pulses['rabi'] = ef_pulse(xilinx_1, xilinx_1.tau_ef_us, xilinx_1.gain_ef)

        seq = sequence(soc=xilinx_1.soccfg, pulse_kit=pulses)
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'X_ge')
        for _ in range(xilinx_1.n_pulse):
            add_ef_pulse(xilinx_1, seq, seq.end_us(xilinx_1.dr_ch_q), 'rabi', 0)
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'X_ge')

    readout(xilinx_1, seq, seq.end_us(xilinx_1.dr_ch_q))


def sheet_t1(xilinx_1):
    """pi pulse X_ge, wait tau_delay_us, readout: decay of |e>."""
    set_qubit_resonator(xilinx_1)

    pulses = calibrated_pulses(xilinx_1, ['X_ge'])
    tau_X = pulses['X_ge']['t_data'][-1]

    seq = sequence(soc=xilinx_1.soccfg, pulse_kit=pulses)
    seq.add_pulse(xilinx_1.dr_ch_q, 0, 'X_ge')
    readout(xilinx_1, seq, tau_X + xilinx_1.tau_delay_us)


def sheet_ramsey(xilinx_1):
    """pi/2, free evolution tau_delay_us, pi/2 on the transition ('ge' or 'ef'), readout: fringes at the detuning of
    the drive from the transition plus the virtual detuning.

    Virtual detuning (RamseyXY): the second pi/2 gets the phase 2 pi virtual_detuning_hz tau_delay_us, and pi/2 more for
    ramsey_axis 'y' (rotation about y). With 'x' and 'y' the fringes give the detuning with its sign (fitting.
    fit_ramsey_xy). virtual_detuning_hz = 0, ramsey_axis 'x': the plain Ramsey, fringes at the physical detuning.

    ge: X_ge/2 of pulse_cal, drive dr_freq_ge_hz.
    ef: X_ef/2 (shape pulse_shape, length and half the gain of X_ef of pulse_cal) at dr_freq_ef_hz, between two pi pulses
        X_ge (the first prepares e, the second maps e back to g).
    """
    set_qubit_resonator(xilinx_1)

    phase = 2 * np.pi * xilinx_1.virtual_detuning_hz * 1e-6 * xilinx_1.tau_delay_us
    if xilinx_1.ramsey_axis == 'y':
        phase = phase + np.pi / 2
    elif xilinx_1.ramsey_axis != 'x':
        raise ValueError(f"ramsey_axis must be 'x' or 'y', not '{xilinx_1.ramsey_axis}'")

    if xilinx_1.transition == 'ge':
        pulses = calibrated_pulses(xilinx_1, ['X_ge/2'])
        x2 = pulses['X_ge/2']
        pulses['X_ge/2 second'] = phase_shifted(x2, np.exp(1j * phase))
        tau_X = x2['t_data'][-1]

        seq = sequence(soc=xilinx_1.soccfg, pulse_kit=pulses)
        seq.add_pulse(xilinx_1.dr_ch_q, 0, 'X_ge/2')
        seq.add_pulse(xilinx_1.dr_ch_q, tau_X + xilinx_1.tau_delay_us, 'X_ge/2 second')

    elif xilinx_1.transition == 'ef':
        x_ef = xilinx_1.pulse_cal['X_ef']
        pulses = calibrated_pulses(xilinx_1, ['X_ge'])
        pulses['X_ef/2'] = ef_pulse(xilinx_1, x_ef['tau_us'], x_ef['gain'] / 2)

        seq = sequence(soc=xilinx_1.soccfg, pulse_kit=pulses)
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'X_ge')
        add_ef_pulse(xilinx_1, seq, seq.end_us(xilinx_1.dr_ch_q), 'X_ef/2', 0)
        add_ef_pulse(xilinx_1, seq, seq.end_us(xilinx_1.dr_ch_q) + xilinx_1.tau_delay_us, 'X_ef/2', phase)
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'X_ge')

    readout(xilinx_1, seq, seq.end_us(xilinx_1.dr_ch_q))


def sheet_fine_amplitude(xilinx_1):
    """Error amplification of the rotation angle of fine_gate ('X_ge' or 'X_ge/2' of the shape test_shape, test_cal),
    at its gain.

    X_ge/2 of cal_shape (cal_cal; puts the state on the equator, where the readout is most sensitive to the angle),
    fine_reps times fine_gate of test_shape, readout: an angle error d_theta per gate tilts the state by
    fine_reps * d_theta (fitting.fit_fine_amplitude).
    fine_reference: the readout of the reference states, to convert the signal into populations:
        'g': no pulse;
        'e': X_ge of cal_shape;
        'f': X_ge, then X_ef of cal_shape (cal_cal['X_ef'], after section 2.2): with it, P(f) of the sequence
             (iq_processing.three_state_populations), e.g. the leakage of the n gates;
        '': the sequence.
    The references and X_ge/2 are the calibrated pulses of cal_shape, so that they do not depend on the pulse under
    test. load_conf(params, cal_shape=..., test_shape=...); calibrating cal_shape itself: test_shape = cal_shape.
    """
    set_qubit_resonator(xilinx_1)

    pulses = reference_pulses(xilinx_1, ['X_ge', 'X_ge/2'])
    pulses['test'] = cal_pulse(xilinx_1, xilinx_1.test_shape, xilinx_1.test_cal[xilinx_1.fine_gate])
    if xilinx_1.fine_reference == 'f':
        x_ef = xilinx_1.cal_cal['X_ef']
        pulses['X_ef'] = ef_pulse(xilinx_1, x_ef['tau_us'], x_ef['gain'], xilinx_1.cal_shape)

    seq = sequence(soc=xilinx_1.soccfg, pulse_kit=pulses)
    seq.add_waveforms(xilinx_1.dr_ch_q, ['X_ge', 'X_ge/2', 'test'])      # the same for the references: uploaded once
    if xilinx_1.fine_reference == 'e':
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'X_ge')
    elif xilinx_1.fine_reference == 'f':
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'X_ge')
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'X_ef')                    # its phase does not matter
    elif xilinx_1.fine_reference == '':
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'X_ge/2')
        for _ in range(xilinx_1.fine_reps):
            seq.add_pulse_after(xilinx_1.dr_ch_q, 'test')
    readout(xilinx_1, seq, seq.end_us(xilinx_1.dr_ch_q))


def sheet_time_evolution(xilinx_1):
    """Time evolution during a pulse: evo_gate ('X_ge' or 'X_ge/2' of the shape test_shape, test_cal) cut at
    tau_evo_us after its start (pulses.truncated), readout. Sweep tau_evo_us in software from 0 to the length of the
    pulse (tau_us of test_cal): the readout follows the state during the pulse.
    evo_reference: the readout of the reference states (calibrated pulses of cal_shape, cal_cal), to convert the signal
    into populations:
        'g': no pulse;
        'e': X_ge of cal_shape;
        'f': X_ge, then X_ef of cal_shape (as in sheet_ramsey for 'ef'; at dr_freq_ef_hz);
        '': the cut pulse (none for tau_evo_us = 0).
    load_conf(params, cal_shape=..., test_shape=...).
    With 'g', 'e', 'f': z = P_g z_g + P_e z_e + P_f z_f, P_g + P_e + P_f = 1 gives P_e and P_f from the averaged IQ
    (if z_f is not on the line through z_g and z_e).
    QICK plays waveforms of at least 3 fabric cycles (~4.9 ns): a shorter cut pulse is followed by zeros up to that
    length, so its readout comes up to ~4.9 ns later (no drive in between).
    """
    set_qubit_resonator(xilinx_1)

    pulses = reference_pulses(xilinx_1, ['X_ge'])
    if xilinx_1.evo_reference == 'f':
        x_ef = xilinx_1.cal_cal['X_ef']
        pulses['X_ef'] = ef_pulse(xilinx_1, x_ef['tau_us'], x_ef['gain'], xilinx_1.cal_shape)
    if xilinx_1.evo_reference == '' and xilinx_1.tau_evo_us > 0:
        full = cal_pulse(xilinx_1, xilinx_1.test_shape, xilinx_1.test_cal[xilinx_1.evo_gate])
        t_min_us = 3 / xilinx_1.soccfg['gens'][xilinx_1.dr_ch_q]['f_fabric']      # QICK: at least 3 fabric cycles
        pulses['evo'] = zero_padded(truncated(full, xilinx_1.tau_evo_us), t_min_us)

    seq = sequence(soc=xilinx_1.soccfg, pulse_kit=pulses)
    if xilinx_1.evo_reference == 'e':
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'X_ge')
    elif xilinx_1.evo_reference == 'f':
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'X_ge')
        add_ef_pulse(xilinx_1, seq, seq.end_us(xilinx_1.dr_ch_q), 'X_ef', 0)
    elif 'evo' in pulses:
        seq.add_pulse_after(xilinx_1.dr_ch_q, 'evo')
    readout(xilinx_1, seq, seq.end_us(xilinx_1.dr_ch_q))
