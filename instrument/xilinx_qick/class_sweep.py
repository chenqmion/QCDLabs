from dataclasses import dataclass, field
from collections import namedtuple

import numpy as np

SweepItem = namedtuple('SweepItem', ['dr_ch', 'var', 'start', 'stop', 'expts', 'label'])


@dataclass
class sweep:
    """tProc sweep of generator registers; the items of one sweep are stepped together.

    var: 'freq' (start / stop in MHz) or 'gain' (start / stop as a fraction of full scale).
    """
    soc: 'QickSoc'
    items: list = field(default_factory=list)

    def add(self, dr_ch, var, start, stop, expts, label):
        if var == 'gain':
            maxv = self.soc.get_maxv(gen_ch=dr_ch)
            start = np.round(start * maxv).astype(int)       # fraction -> register value
            stop = np.round(stop * maxv).astype(int)

        self.items.append(SweepItem(dr_ch, var, start, stop, expts, label))
