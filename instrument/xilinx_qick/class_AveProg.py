import numpy as np
import xarray as xr
from qick.averager_program import AveragerProgram

from class_prog_common import SequenceProgram


class Prog(SequenceProgram, AveragerProgram):
    """Sequence without tProc sweeps: one data point (or one single shot per repetition)."""

    def initialize(self):
        self.ro_chns = []
        for key, nt in self.cfg.items():
            if key.startswith('nt_'):
                self._declare_net(nt)
        self._start()

    def acquire(self, soc, start_src='internal', load_pulses=True, progress=True, step_rounds=False):
        if step_rounds:                       # XilinxCluster runs the rounds itself
            return super().acquire(soc, start_src=start_src, load_pulses=load_pulses, progress=progress,
                                   step_rounds=step_rounds)

        i_data, q_data = super().acquire(soc, start_src=start_src, load_pulses=load_pulses, progress=progress,
                                         step_rounds=step_rounds)
        if self.cfg['single_shot']:
            i_data, q_data = self._single_shots()
        return self._raw2dataset((None, i_data, q_data))

    # %% tools: run without acquiring, ADC time trace
    def test(self, soc):
        self.config_all(soc)
        soc.tproc.start()

    def acquire_decimated(self, soc, progress=True):
        """ADC time trace of one repetition, to check the timing of the readout window."""
        cfg = self.cfg
        iq_list = super().acquire_decimated(soc, progress=progress)

        data_set = []
        for idx, ro_ch in enumerate(self.ro_chns):
            i_trace, q_trace = iq_list[idx]
            t_us = self.cycles2us(np.arange(len(i_trace)), ro_ch=ro_ch)
            dim_t = f"{cfg['name']}_ch{ro_ch}_time_us"
            data_set.append(xr.DataArray(i_trace + 1j * q_trace, coords={dim_t: t_us}, dims=[dim_t],
                                         name=f"{cfg['name']}_ch{ro_ch}_iq"))

        res_data = xr.merge(data_set)
        return res_data.assign_coords({cfg['name'] + '_reps': cfg['reps']})
