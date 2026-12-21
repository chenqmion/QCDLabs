import numpy as np
from qick.averager_program import NDAveragerProgram, QickSweep, merge_sweeps

from class_prog_common import SequenceProgram


class NDProg(SequenceProgram, NDAveragerProgram):
    """Sequence with tProc sweeps (cfg['sw_*']): one data axis per sweep."""

    def initialize(self):
        self.ro_chns = []
        self.sw_items = []                    # class_sweep.SweepItem of every swept register
        for key, value in self.cfg.items():
            if key.startswith('nt_'):
                self._declare_net(value)
            elif key.startswith('sw_'):
                self._add_sweep(value)
        self._start()

    def _add_sweep(self, sw):
        """One tProc sweep; several registers in one class_sweep.sweep are stepped together."""
        sweeps = []
        for item in sw.items:
            self.sw_items.append(item)
            register = self.get_gen_reg(item.dr_ch, item.var)
            sweeps.append(QickSweep(self, register, item.start, item.stop, item.expts))
        self.add_sweep(merge_sweeps(sweeps))

    def acquire(self, soc, start_src='internal', load_pulses=True, progress=True, step_rounds=False):
        if step_rounds:                       # XilinxCluster runs the rounds itself
            return super().acquire(soc, start_src=start_src, load_pulses=load_pulses, progress=progress,
                                   step_rounds=step_rounds)

        expt_pts, i_data, q_data = super().acquire(soc, start_src=start_src, load_pulses=load_pulses,
                                                   progress=progress, step_rounds=step_rounds)
        if self.cfg['single_shot']:
            i_data, q_data = self._single_shots()
        return self._raw2dataset((expt_pts, i_data, q_data))

    def _sweep_coords(self, expt_pts):
        """Dims and coordinates of the sweeps, in the order of the data axes (the last added sweep is outermost)."""
        dims, coords = [], []
        for item, x in zip(reversed(self.sw_items), reversed(expt_pts)):
            x = np.squeeze(x)
            if item.var == 'gain':
                x = x / self.get_maxv(gen_ch=item.dr_ch)  # register value -> fraction of full scale
            elif item.var == 'freq':
                x = x * 1e6                                # MHz -> Hz
            dims.append(self.cfg['name'] + '_' + item.label)
            coords.append(x)
        return dims, coords
