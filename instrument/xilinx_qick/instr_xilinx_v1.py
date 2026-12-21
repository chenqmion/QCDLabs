import os
import sys

import numpy as np

driver_path = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, driver_path)

from class_AveProg import Prog
from class_NDAveProg import NDProg


class XilinxProg:
    """One RFSoC card (QICK v1 through Pyro).

    An experiment is a sheet function: register_sweep(sheet, **params) sets the params as attributes of the card and
    calls sheet(card), which builds the config (nets, tProc sweeps, pulse sequence) with add(). sweep(**values)
    changes some params and calls the sheet again (software sweep, used by do_sweep). acquire() runs the program and
    returns a Dataset.
    """
    reps = 1
    soft_avgs = 1
    expts = 1

    def __init__(self, name='rfsoc4x2_1', ip_address="10.0.100.201", start_src='internal', port=8888, mode='auto'):
        from qick.pyro import make_proxy
        soc, soccfg = make_proxy(ns_host=ip_address, ns_port=port, proxy_name=name)
        print(soccfg)

        self.name = name
        self.soc = soc
        self.soccfg = soccfg
        self.ip_address = ip_address
        self.port = port
        self.mode = mode              # 'auto', 'AveragerProgram' or 'NDAveragerProgram'

        self.start_src = start_src    # 'internal': this card triggers the others; 'external': it waits for a trigger
        self.sync_delay = 0
        self.pins_trig = [0]

        self.single_shot = True

        # set by register_sweep
        self._sheet = None
        self._params = {}             # params of the experiment, also set as attributes
        self._config = {}             # built by the sheet with add()
        self._uploaded = None         # the waveforms in the envelope memory, uploaded by the last acquire of the experiment

    # %% experiment
    def register_sweep(self, sheet, **params):
        """New experiment: the params of the previous one are removed, the new ones set, then the sheet is called."""
        for name in self._params:
            delattr(self, name)
        self._sheet = sheet
        self._params = {}
        self._uploaded = None         # the first program of an experiment always uploads its waveforms
        self.sweep(**params)

    def sweep(self, **values):
        """Change some params and rebuild the config with the sheet."""
        for name, value in values.items():
            self._params[name] = value
            setattr(self, name, value)
        self._config = {}
        self._sheet(self)

    def add(self, name, value):
        """Part of the config of the program, built by the sheet: a net ('nt_...'), a tProc sweep ('sw_...') or the
        sequence ('sq_dr', 'sq_wf', 'sq_ro')."""
        self._config[name] = value

    # %% description
    @property
    def config(self):
        """Config of the QICK program: the settings of the card and the parts built by the sheet (add)."""
        config = {"name": self.name,
                  "reps": self.reps,
                  "soft_avgs": self.soft_avgs,
                  "expts": self.expts,
                  "start_src": self.start_src,
                  "sync_delay": self.sync_delay,
                  "pins_trig": self.pins_trig,
                  "single_shot": self.single_shot}
        config.update(self._config)
        return config

    @property
    def status(self):
        """Scalar params, stored as scalar coordinates by do_sweep (a tProc sweep [start, stop, n] is a data axis)."""
        status = {}
        for name, value in self._params.items():
            if np.isscalar(value):
                status[name] = value
        status['sync_delay'] = self.sync_delay
        return status

    # %% data
    def _waveforms(self):
        """The waveforms of the program, in the order of the upload (class_prog_common: per generator, by name), as
        bytes: two programs with equal waveforms give equal tuples."""
        result = []
        for ch, waveforms in sorted(self._config['sq_wf'].items()):
            for name, waveform in sorted(waveforms.items()):
                result.append((ch, name, waveform['i_data'].tobytes(), waveform['q_data'].tobytes()))
        return tuple(result)

    def acquire(self, progress=False, step_rounds=False):
        """Run the program. Its waveforms are uploaded only if they differ from those of the last acquire of the same
        experiment (register_sweep): the upload takes most of the time of a short acquisition, e.g. in RB.

        progress: QICK's progress bar of this acquisition. Off by default: do_sweep shows the progress of the sweep, and
        a closed bar of every acquisition is left in the notebook as 'Error displaying widget: model not found'."""
        mode = self.mode
        if mode == 'auto':
            # tProc sweeps in the config -> NDAveragerProgram, otherwise AveragerProgram
            mode = 'AveragerProgram'
            for name in self._config:
                if name.startswith('sw_'):
                    mode = 'NDAveragerProgram'

        if mode == 'NDAveragerProgram':
            self._prog_cache = NDProg(soccfg=self.soccfg, cfg=self.config)
        elif mode == 'AveragerProgram':
            self._prog_cache = Prog(soccfg=self.soccfg, cfg=self.config)
        else:
            raise ValueError(f"mode must be 'auto', 'AveragerProgram' or 'NDAveragerProgram', not '{mode}'")
        self.soc.reset_gens()  # clear any DC or periodic values on generators
        waveforms = self._waveforms()
        data = self._prog_cache.acquire(self.soc, start_src=self.start_src, load_pulses=waveforms != self._uploaded,
                                        progress=progress, step_rounds=step_rounds)
        self._uploaded = waveforms
        return data

    def acquire_decimated(self, progress=True):
        """ADC time trace of one repetition (to check the readout window timing)."""
        config = self.config
        config['reps'] = 1
        self._prog_cache = Prog(soccfg=self.soccfg, cfg=config)
        self.soc.reset_gens()
        self._uploaded = None         # uploads its own waveforms
        return self._prog_cache.acquire_decimated(self.soc, progress=progress)

    def test(self):
        """Run the sequence without acquiring."""
        self._prog_cache = Prog(soccfg=self.soccfg, cfg=self.config)
        self.soc.reset_gens()
        self._uploaded = None         # uploads its own waveforms
        return self._prog_cache.test(self.soc)
