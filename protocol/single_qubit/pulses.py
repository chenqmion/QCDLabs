"""Pulses of the sheets: the calibration (pulse_cal, test_cal of params.load_conf, attributes of the card) -> the pulse
dicts {'t_data', 's_data', optional 'df_mhz'} of the pulse_kit of composer_v1.sequence. The envelopes: pulse_shapes."""
import numpy as np

from pulse_shapes import rectangular, gaussian, arbitrary, PULSE_SHAPES


def scale(pulse, gain):
    """A scalar gain multiplies the envelope. A swept gain [start, stop, n] is applied by the tProc to the
    generator gain register, so the envelope is normalised to 1."""
    s_data = pulse['s_data']
    if np.isscalar(gain):
        pulse['s_data'] = gain * s_data
    else:
        pulse['s_data'] = s_data / np.max(np.abs(s_data))


def readout_pulse(xilinx_1):
    """Rectangular readout pulse on the a line: length tau_a_us, gain gain_a."""
    pulse = rectangular(xilinx_1.tau_a_us)
    scale(pulse, xilinx_1.gain_a)
    return pulse


def ge_pulse(xilinx_1, shape, tau_us, amp):
    """ge pulse of the shape: 'rectangular' or 'gaussian' (also for 'gaussian_drag': without DRAG) of length tau_us,
    or else the pulse named shape in pulse_file (its length is that of the file; tau_us is not used)."""
    if shape in PULSE_SHAPES:
        return PULSE_SHAPES[shape](tau_us, amp)
    return arbitrary(xilinx_1.pulse_file, shape, amp)


def cal_pulse(xilinx_1, shape, cal):
    """Calibrated ge pulse of the shape, cal = {tau_us, gain} of a section pulse_<shape> (e.g. pulse_cal['X_ge']).
    gaussian_drag: also {beta, detuning_hz} (pulse_shapes.gaussian), with the anharmonicity chi_qq_hz."""
    if shape == 'gaussian_drag':
        return gaussian(cal['tau_us'], cal['gain'], beta=cal['beta'], detuning_hz=cal['detuning_hz'],
                        alpha_hz=xilinx_1.chi_qq_hz)
    return ge_pulse(xilinx_1, shape, cal['tau_us'], cal['gain'])


def calibrated_pulses(xilinx_1, names):
    """Readout pulse and the calibrated ge pulses names (e.g. ['X_ge']) of the shape pulse_shape (pulse_cal): only
    the pulses the sheet plays, so that a pulse that is not calibrated yet is not needed."""
    shape, cal = xilinx_1.pulse_shape, xilinx_1.pulse_cal
    pulses = {'ro_a': readout_pulse(xilinx_1)}
    for name in names:
        pulses[name] = cal_pulse(xilinx_1, shape, cal[name])
    return pulses


def ef_pulse(xilinx_1, tau_us, amp):
    """e-f pulse of the shape pulse_shape ('rectangular' or 'gaussian', without DRAG for 'gaussian_drag'; length
    tau_us, gain amp), played on the qubit generator: the composer modulates the envelope by exp(i 2 pi df t), df = dr_freq_ef_hz - dr_freq_ge_hz (the carrier), t from the start of the pulse.

    dr_freq_ef_hz and the gain must be scalars: a tProc sweep of the qubit generator would also change the ge pulses.
    """
    assert np.isscalar(xilinx_1.dr_freq_ef_hz) and np.isscalar(amp), \
        'e-f pulse: dr_freq_ef_hz and the gain must be scalars (software sweep), a tProc sweep would also change X_ge'
    pulse = PULSE_SHAPES[xilinx_1.pulse_shape](tau_us, amp)
    pulse['df_mhz'] = (xilinx_1.dr_freq_ef_hz - xilinx_1.dr_freq_ge_hz) * 1e-6
    return pulse


def add_ef_pulse(xilinx_1, seq, t_us, name, phase):
    """Add the e-f pulse name at t_us, with the phase 2 pi df t_start: all e-f pulses are then part of one continuous
    tone at dr_freq_ef_hz (the composer starts the modulation of every pulse at 0). phase (rad) is added on top, e.g.
    the virtual detuning of a Ramsey. Each start gets its own waveform."""
    pulse = seq.pulse_kit[name]
    start_cyl = int(np.round(xilinx_1.soccfg.us2cycles(t_us)))              # as the composer rounds the start
    t_start_us = xilinx_1.soccfg.cycles2us(start_cyl)
    name_at = f'{name} at {start_cyl}'
    seq.pulse_kit[name_at] = {'t_data': pulse['t_data'],
                              's_data': pulse['s_data'] * np.exp(1j * (2 * np.pi * pulse['df_mhz'] * t_start_us + phase)),
                              'df_mhz': pulse['df_mhz']}
    seq.add_pulse(xilinx_1.dr_ch_q, t_us, name_at)


def rb_pulses(xilinx_1, shape, cal):
    """X_ge, X_ge/2 of the shape with the calibration cal, and Y and the negative rotations: the same envelope times a
    phase, Y = X * 1j (sign convention, to be checked with a phase Ramsey), -X/2 = X/2 * -1. I: wait for the length
    of X_ge (zero envelope)."""
    x = cal_pulse(xilinx_1, shape, cal['X_ge'])
    x2 = cal_pulse(xilinx_1, shape, cal['X_ge/2'])
    return {'X_ge': x,
            'X_ge/2': x2,
            'Y_ge': {'t_data': x['t_data'], 's_data': 1j * x['s_data']},
            'Y_ge/2': {'t_data': x2['t_data'], 's_data': 1j * x2['s_data']},
            '-X_ge/2': {'t_data': x2['t_data'], 's_data': -1 * x2['s_data']},
            '-Y_ge/2': {'t_data': x2['t_data'], 's_data': -1j * x2['s_data']},
            'I': {'t_data': x['t_data'], 's_data': 0 * x['s_data']}}
