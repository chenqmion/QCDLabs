"""Parameters of a sample: sample_N_params.yaml <-> the parameters of the sheets.

sample_N_params.yaml has sections (sample, wiring, readout, coherence), which load_params merges into flat parameters,
sections of calibrated pulses pulse_<shape> ({pulse name: {tau_us, gain}}), of which load_conf takes those of
pulse_shape and test_shape, and pulse_file (top level): the file of the pulses that are not rectangular or gaussian.

Names in the yaml -> parameter names used by the sheets:
freq_*:    transition frequencies of the sample (property)
dr_freq_*: drive frequencies of the experiment (setting); by default equal to the transition frequency, and for the
           resonator line equal to the readout frequency freq_adc_hz (readout pulse and ADC demodulation).
Lines: qubit (dr_ch_q, ro_ch_q) and resonator (dr_ch_a, ro_ch_a). Gains: gain_ge (X_ge in sheet_rabi), gain_ef (X_ef),
gain_a (readout pulse); calibrated pulses: pulse_cal = {'X_ge': {'tau_us', 'gain'}, 'X_ge/2': ...}.
"""
import os

import numpy as np
from ruamel.yaml import YAML

_RENAME = {'freq_ge_hz': 'dr_freq_ge_hz',
           'freq_ef_hz': 'dr_freq_ef_hz',
           'freq_adc_hz': 'dr_freq_a_hz'}


def load_params(path):
    """Parameters of sample_N_params.yaml (names as in the yaml): the sections merged into flat parameters, except the
    sections pulse_<shape>, which are kept as they are ({pulse name: {tau_us, gain}}).

    pulse_file (top level of the yaml) is a path relative to the folder of the yaml.

    params = load_params('sample_4_params.yaml')
    params['pulse_gaussian']['X_ge']['gain']
    """
    with open(path, 'r') as f:
        sections = YAML(typ='safe').load(f)

    params = {}
    for name, values in sections.items():
        if not isinstance(values, dict) or name.startswith('pulse_'):   # top-level value (pulse_file) or pulse section
            entries = {name: values}
        else:                                                            # section merged into the flat parameters
            entries = values
        for key, value in entries.items():
            if key in params:                        # a later section would silently replace the earlier value
                raise ValueError(f"{path}: '{key}' is defined twice (also in section '{name}')")
            params[key] = value
    if 'pulse_file' in params:
        params['pulse_file'] = os.path.join(os.path.dirname(path), params['pulse_file'])
    return params


def load_conf(params, pulse_shape='rectangular', test_shape=None, cal_shape=None, **overrides):
    """Sheet parameters: the flat parameters of load_params with the yaml names mapped to the sheet names (_RENAME),
    pulse_shape and pulse_cal (the section pulse_<pulse_shape>), test_shape and test_cal (the section
    pulse_<test_shape>), cal_shape and cal_cal (the section pulse_<cal_shape>, if cal_shape is given). Keyword
    arguments override them.

    A sample that is not calibrated yet has no section pulse_<shape>: then there is no pulse_cal (or test_cal), which
    the measurements without calibrated pulses (punch-out, Rabi) do not need.

    pulse_shape: shape of the pulses of the sheets: 'rectangular', 'gaussian', 'gaussian_drag' (pulse_shapes.
                 PULSE_SHAPES), or else the name of a pulse in the file pulse_file.
    test_shape:  shape of the pulse under test (interleaved in sheet_rb); None: pulse_shape.
    cal_shape:   shape of the calibrated pulses used besides pulse_shape (e.g. X_ef for rb_final 'f' in sheet_rb);
                 None: none.
    params: the dict of load_params, or the file name.

    params = load_params('sample_4_params.yaml')
    conf_params = load_conf(params, pulse_shape='gaussian', gain_ge=[0.05, 1, 20], tau_ge_us=0.5)
    xilinx_1.register_sweep(sheet_rabi, **conf_params)
    """
    if not isinstance(params, dict):
        params = load_params(params)
    if test_shape is None:
        test_shape = pulse_shape

    conf = {}
    for name, value in params.items():
        if isinstance(value, dict):              # a section pulse_<shape>: only those of pulse_shape and test_shape
            continue
        if name in _RENAME:
            name = _RENAME[name]
        conf[name] = value
    conf['pulse_shape'] = pulse_shape
    conf['test_shape'] = test_shape
    conf['cal_shape'] = cal_shape
    if f'pulse_{pulse_shape}' in params:
        conf['pulse_cal'] = params[f'pulse_{pulse_shape}']
    if f'pulse_{test_shape}' in params:
        conf['test_cal'] = params[f'pulse_{test_shape}']
    if cal_shape is not None:
        conf['cal_cal'] = params[f'pulse_{cal_shape}']
    conf.update(overrides)
    return conf


def update_params(path, *keys, **values):
    """Change values of sample_N_params.yaml and write the file back. keys: the path of sections down to the values
    (none: top level). Names as in the yaml.

    update_params('sample_4_params.yaml', 'sample', freq_ge_hz=3.8891e9)
    update_params('sample_4_params.yaml', 'pulse_gaussian', 'X_ge', gain=0.93)
    update_params('sample_4_params.yaml', pulse_file='pulse_kit_patch.npy')

    The comments and the order of the file are kept. A section or a name that is not in the file yet is added at the
    end (check the printout for typos).
    """
    rt = YAML()                                  # round trip: keeps comments, blank lines and order
    with open(path, 'r') as f:
        sections = rt.load(f)

    target = sections
    for key in keys:
        if key not in target:
            target[key] = {}
        target = target[key]
    for name, value in values.items():
        # fit results are numpy numbers (np.float64); yaml can only store plain python numbers
        if isinstance(value, np.generic):
            value = value.item()
        print(f"{'.'.join(keys + (name,))}: {target.get(name)} -> {value}")
        target[name] = value

    with open(path, 'w') as f:
        rt.dump(sections, f)

