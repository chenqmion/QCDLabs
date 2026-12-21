"""Parts shared by Prog (class_AveProg) and NDProg (class_NDAveProg).

The program config is built by XilinxProg:
    cfg['nt_*']   net: one generator (drive) and its readout channel
    cfg['sw_*']   tProc sweeps (NDProg only)
    cfg['sq_dr']  pulses per generator, cfg['sq_wf']: their waveforms, cfg['sq_ro']: readout windows (composer_v1.sequence)
"""
import numpy as np
import xarray as xr


class SequenceProgram:
    """Mixin for a QICK v1 averager program: put it before the QICK class, e.g. class Prog(SequenceProgram, AveragerProgram)."""

    # %% initialize
    def _declare_net(self, nt):
        """Generator with its pulses, and the readout channel, of one net that the sequence uses."""
        waveforms = self.cfg['sq_wf']
        ro_sequence = self.cfg['sq_ro']

        if nt.dr_ch in waveforms:
            self.declare_gen(ch=nt.dr_ch, nqz=nt.dr_nqz)
            self.default_pulse_registers(ch=nt.dr_ch,
                                         freq=nt.dr_frequency_cyl,
                                         gain=self.get_maxv(gen_ch=nt.dr_ch),
                                         phase=nt.dr_phase_cyl,
                                         style='arb')

            # sorted by name: two programs with the same waveforms have the same envelope memory, so the second one
            # need not upload them (XilinxProg.acquire)
            for name, waveform in sorted(waveforms[nt.dr_ch].items()):
                self.add_pulse(ch=nt.dr_ch, name=name, idata=waveform['i_data'], qdata=waveform['q_data'])

        if nt.ro_ch in ro_sequence:
            self.ro_chns.append(nt.ro_ch)
            self.declare_readout(ch=nt.ro_ch,
                                 length=ro_sequence[nt.ro_ch]['length_adc_cyl'],
                                 freq=nt.ro_frequency,
                                 gen_ch=nt.dr_ch)

    def _start(self):
        """Wait until the pulses are configured; the master card triggers the others, which wait sync_delay."""
        cfg = self.cfg
        self.synci(self.us2cycles(1))
        if cfg['start_src'] == 'internal':
            self.trigger(pins=cfg['pins_trig'], t=0)
            self.synci(self.us2cycles(1))
        else:
            self.synci(self.us2cycles(cfg['sync_delay']))

    # %% one repetition
    def play_seq(self):
        for dr_ch, pulse_list in self.cfg['sq_dr'].items():
            for pulse in pulse_list:
                self.set_pulse_registers(ch=dr_ch, waveform=pulse['name'], phrst=0, mode="oneshot")
                self.pulse(ch=dr_ch, t=pulse['start_cyl'])

        self.synci(self.us2cycles(0.01))

    def body(self):
        ro_sequence = self.cfg['sq_ro']
        self.trigger(adcs=self.ro_chns, t=ro_sequence['trig_cyl'])     # ADCs start trig_cyl after the sync
        self.play_seq()
        self.wait_all()
        self.sync_all(ro_sequence['sleep_cyl'])                       # wait for the qubit to relax

    # %% data
    def _single_shots(self):
        """I and Q of every repetition, per readout channel (raw ADC sums over the window)."""
        raw = self.get_raw()
        i_data = []
        q_data = []
        for r in raw:                         # one array per readout channel, last axis: I, Q
            i_data.append(r[..., 0])
            q_data.append(r[..., 1])
        return i_data, q_data

    def _sweep_coords(self, expt_pts):
        """Dims and coordinates of the tProc sweeps; none here, NDProg overrides it."""
        return [], []

    def _raw2dataset(self, raw_data):
        """(expt_pts, i_data, q_data) -> Dataset with one complex variable per readout channel."""
        cfg = self.cfg
        expt_pts, i_data, q_data = raw_data

        dims, coords = self._sweep_coords(expt_pts)
        if cfg['single_shot']:
            dims = [cfg['name'] + '_reps'] + dims
            coords = [np.arange(cfg['reps'])] + coords

        data_set = []
        for idx, ro_ch in enumerate(self.ro_chns):
            iq = (np.array(i_data[idx]) + 1j * np.array(q_data[idx])).squeeze()
            if cfg['single_shot']:
                iq = iq / cfg['sq_ro'][ro_ch]['length_adc_cyl']       # sum over the window -> mean, as in the averaged data
            data_set.append(xr.DataArray(iq, coords=dict(zip(dims, coords)), dims=dims,
                                         name=f"{cfg['name']}_ch{ro_ch}_iq"))

        res_data = xr.merge(data_set)
        if not cfg['single_shot']:
            res_data = res_data.assign_coords({cfg['name'] + '_reps': cfg['reps']})
        return res_data
