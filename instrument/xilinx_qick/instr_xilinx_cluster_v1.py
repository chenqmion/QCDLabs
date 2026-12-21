import os
import sys
import asyncio

import xarray as xr

driver_path = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, driver_path)

from instr_xilinx_v1 import XilinxProg


class XilinxCluster:
    """Several cards measured together: the master card (no pin_trig) triggers the others.

    The rounds of all cards are run in parallel and must finish together.
    """

    def __init__(self):
        self.cards = []
        self.pins_trig = []
        self.reps = 1
        self.loop = asyncio.get_event_loop()

    def add_card(self, card, pin_trig=None):
        card.mode = 'NDAveragerProgram'       # sync_acquire expects (expt_pts, i_data, q_data)
        if pin_trig is None:
            card.start_src = 'internal'
            self.master_card = card
        else:
            card.start_src = 'external'
            self.pins_trig.append(pin_trig)

        card.reps = self.reps
        self.cards.append(card)

    @property
    def reps(self):
        return self._reps

    @reps.setter
    def reps(self, value):
        self._reps = value
        for card in self.cards:
            card.reps = value

    def acquire(self):
        self.master_card.pins_trig = self.pins_trig
        data_list = self.loop.run_until_complete(self.sync_acquire())
        datasets = []
        for prog, raw_data in zip(self.progs, data_list):
            datasets.append(prog._raw2dataset(raw_data))
        return xr.merge(datasets)

    async def wrap_round(self, prog):
        return await self.loop.run_in_executor(None, prog.finish_round)

    async def sync_acquire(self):
        self.progs = []
        for card in self.cards:
            card.acquire(step_rounds=True)
            self.progs.append(card._prog_cache)

        while True:
            # one round on every card, in parallel; the block waits until all are finished
            async with asyncio.TaskGroup() as tg:
                tasks = []
                for prog in self.progs:
                    tasks.append(tg.create_task(self.wrap_round(prog)))

            results = []
            for task in tasks:
                results.append(task.result())
            if not any(results):
                break
            if not all(results):              # the cards are out of sync: the data would not belong together
                raise RuntimeError(f"Some done, some not: {results}")

            for prog in self.progs:
                prog.prepare_round()

        data_list = []
        for prog in self.progs:
            expt_pts, i_data, q_data = prog.finish_acquire()
            if prog.cfg['single_shot']:
                i_data, q_data = prog._single_shots()
            data_list.append((expt_pts, i_data, q_data))
        return data_list
