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
    gaussian_drag: also beta (pulse_shapes.gaussian), with the anharmonicity chi_qq_hz.

    detuning_hz (optional, any shape): the drive frequency during the pulse is dr_freq_ge_hz + detuning_hz, against the
    AC Stark shift. The composer modulates the envelope at df_mhz (on the DAC samples); the phase is 0 at the middle of
    the pulse, so that the detuning adds no z rotation. Between the pulses the frame stays at dr_freq_ge_hz.
    """
    if shape == 'gaussian_drag':
        pulse = gaussian(cal['tau_us'], cal['gain'], beta=cal['beta'], alpha_hz=xilinx_1.chi_qq_hz)
    else:
        pulse = ge_pulse(xilinx_1, shape, cal['tau_us'], cal['gain'])
    if cal.get('detuning_hz', 0) != 0:
        df_mhz = cal['detuning_hz'] * 1e-6
        length_us = pulse['t_data'][-1] - pulse['t_data'][0]
        pulse['s_data'] = pulse['s_data'] * np.exp(-1j * np.pi * df_mhz * length_us)
        pulse['df_mhz'] = df_mhz
    return pulse


def calibrated_pulses(xilinx_1, names):
    """Readout pulse and the calibrated ge pulses names (e.g. ['X_ge']) of the shape pulse_shape (pulse_cal): only
    the pulses the sheet plays, so that a pulse that is not calibrated yet is not needed."""
    shape, cal = xilinx_1.pulse_shape, xilinx_1.pulse_cal
    pulses = {'ro_a': readout_pulse(xilinx_1)}
    for name in names:
        pulses[name] = cal_pulse(xilinx_1, shape, cal[name])
    return pulses


def reference_pulses(xilinx_1, names):
    """Readout pulse and the calibrated ge pulses names of the shape cal_shape (cal_cal; load_conf with cal_shape): the
    pulses that prepare the references or the state, independent of the pulse under test (test_shape)."""
    pulses = {'ro_a': readout_pulse(xilinx_1)}
    for name in names:
        pulses[name] = cal_pulse(xilinx_1, xilinx_1.cal_shape, xilinx_1.cal_cal[name])
    return pulses


def ef_pulse(xilinx_1, tau_us, amp, shape=None):
    """e-f pulse of the shape shape (None: pulse_shape; 'rectangular' or 'gaussian', without DRAG for 'gaussian_drag';
    length tau_us, gain amp), played on the qubit generator: the composer modulates the envelope by exp(i 2 pi df t),
    df = dr_freq_ef_hz - dr_freq_ge_hz (the carrier), t from the start of the pulse.

    dr_freq_ef_hz and the gain must be scalars: a tProc sweep of the qubit generator would also change the ge pulses.
    """
    assert np.isscalar(xilinx_1.dr_freq_ef_hz) and np.isscalar(amp), \
        'e-f pulse: dr_freq_ef_hz and the gain must be scalars (software sweep), a tProc sweep would also change X_ge'
    if shape is None:
        shape = xilinx_1.pulse_shape
    pulse = PULSE_SHAPES[shape](tau_us, amp)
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


def phase_shifted(pulse, factor):
    """Copy of the pulse with its envelope multiplied by factor (e.g. 1j: Y from X, -1: the negative rotation). The
    other entries (t_data, df_mhz: the drive detuning) stay as they are."""
    new_pulse = dict(pulse)
    new_pulse['s_data'] = pulse['s_data'] * factor
    return new_pulse


def truncated(pulse, tau_us):
    """Copy of the pulse cut at tau_us after its start (0 < tau_us <= its length): the samples before tau_us and the
    envelope at tau_us (linear interpolation). The other entries (df_mhz: the drive detuning) stay as they are, so the
    cut pulse is the first tau_us of the full one."""
    t_data = pulse['t_data']
    s_data = pulse['s_data']
    keep = t_data < tau_us
    s_end = np.interp(tau_us, t_data, s_data.real) + 1j * np.interp(tau_us, t_data, s_data.imag)
    new_pulse = dict(pulse)
    new_pulse['t_data'] = np.append(t_data[keep], tau_us)
    new_pulse['s_data'] = np.append(s_data[keep], s_end)
    return new_pulse


def zero_padded(pulse, length_us):
    """Copy of the pulse followed by zeros up to length_us after its start (unchanged if it is already as long)."""
    t_data = pulse['t_data']
    if t_data[-1] - t_data[0] >= length_us:
        return pulse
    t_end = t_data[0] + length_us
    t_drop = t_data[-1] + 1e-4                     # the envelope drops to 0 within 0.1 ns (one DAC sample)
    new_pulse = dict(pulse)
    if t_drop < t_end:
        new_pulse['t_data'] = np.append(t_data, [t_drop, t_end])
        new_pulse['s_data'] = np.append(pulse['s_data'], [0, 0])
    else:
        new_pulse['t_data'] = np.append(t_data, t_end)
        new_pulse['s_data'] = np.append(pulse['s_data'], 0)
    return new_pulse


def rb_pulses(xilinx_1, shape, cal):
    """X_ge, X_ge/2 of the shape with the calibration cal, and Y and the negative rotations: the same envelope times a
    phase, Y = X * 1j (sign convention, to be checked with a phase Ramsey), -X/2 = X/2 * -1. I: wait for the length
    of X_ge (zero envelope)."""
    x = cal_pulse(xilinx_1, shape, cal['X_ge'])
    x2 = cal_pulse(xilinx_1, shape, cal['X_ge/2'])

    pulses = {}
    pulses['X_ge'] = x
    pulses['X_ge/2'] = x2
    pulses['Y_ge'] = phase_shifted(x, 1j)
    pulses['Y_ge/2'] = phase_shifted(x2, 1j)
    pulses['-X_ge/2'] = phase_shifted(x2, -1)
    pulses['-Y_ge/2'] = phase_shifted(x2, -1j)
    pulses['I'] = {'t_data': x['t_data'], 's_data': 0 * x['s_data']}
    return pulses
