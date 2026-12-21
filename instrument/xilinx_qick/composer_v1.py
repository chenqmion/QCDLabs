from dataclasses import dataclass, field

import numpy as np
from scipy.interpolate import make_interp_spline

# the ADC is triggered this long before the requested start of the window (QICK delays every ADC trigger by
# its adc_trig_offset)
ADC_TRIG_ADVANCE_US = 0.3


@dataclass
class sequence:
    """Pulse sequence of one repetition, in tProc cycles.

    dr_sequence: {dr_ch: [pulse, ...]}, each pulse with its name and start / stop time
    dr_waveforms: {dr_ch: {name: {'i_data', 'q_data'}}}: the DAC samples to upload, each waveform once
    ro_sequence: {ro_ch: readout window, 'trig_cyl': first ADC trigger, 'sleep_cyl': wait after the sequence}
    pulse_kit:   {name: {'t_data': times in us, 's_data': complex envelope, |s| <= 1, optional 'df_mhz'}}
    """
    soc: 'QickSoc'
    pulse_kit: dict = field(default_factory=dict)

    dr_sequence: dict = field(default_factory=dict)
    dr_waveforms: dict = field(default_factory=dict)
    ro_sequence: dict = field(default_factory=dict)

    def __post_init__(self):
        self.ro_sequence['trig_cyl'] = np.inf
        self.ro_sequence['sleep_cyl'] = 0

    # %% DAC
    def add_pulse(self, dr_ch, t, pulse_name):
        """Pulse `pulse_name` from the kit on generator dr_ch, starting at t (us).

        stop_cyl is the end of the played waveform in tProc cycles. It is a float, as QICK computes it: the generator
        and the tProc have different clocks. A pulse that starts before the previous one on the same channel has ended
        replaces it (QICK would refuse it). For back-to-back pulses use add_pulse_after.
        """
        waveform = self._waveform(dr_ch, pulse_name)

        # length of the played waveform: generator fabric cycles -> tProc cycles, with the same float expression as
        # QICK (asm_v1 pulse): otherwise the end can differ in the last bit, and a pulse that starts right after it is
        # refused as a conflict
        gen_cycles = len(waveform['i_data']) // self.soc['gens'][dr_ch]['samps_per_clk']
        played_cyl = gen_cycles * (self.soc['tprocs'][0]['f_time'] / self.soc['gens'][dr_ch]['f_fabric'])

        start_cyl = int(np.round(self.soc.us2cycles(t)))
        pulse_cyl = {'name': pulse_name, 'start_cyl': start_cyl, 'stop_cyl': start_cyl + played_cyl}

        if dr_ch not in self.dr_sequence:
            self.dr_sequence[dr_ch] = []
        pulses = self.dr_sequence[dr_ch]
        if len(pulses) > 0 and start_cyl < pulses[-1]['stop_cyl']:
            pulses[-1] = pulse_cyl
        else:
            pulses.append(pulse_cyl)

    def end_us(self, dr_ch):
        """End of the last pulse on dr_ch (us), rounded up to a tProc cycle; 0 if there is no pulse yet."""
        pulses = self.dr_sequence.get(dr_ch, [])
        if len(pulses) == 0:
            return 0
        return self.soc.cycles2us(int(np.ceil(pulses[-1]['stop_cyl'])))

    def add_pulse_after(self, dr_ch, pulse_name):
        """Pulse `pulse_name` on dr_ch, starting right after the previous pulse on dr_ch (first tProc cycle after its
        end). Adding the pulse lengths in us instead would round some start times to before the previous end."""
        self.add_pulse(dr_ch, self.end_us(dr_ch), pulse_name)

    def _waveform(self, dr_ch, pulse_name):
        """DAC samples of the kit pulse on dr_ch, computed once per sequence and kept in dr_waveforms for the upload."""
        if dr_ch not in self.dr_waveforms:
            self.dr_waveforms[dr_ch] = {}
        waveforms = self.dr_waveforms[dr_ch]
        if pulse_name not in waveforms:
            pulse_cyl = self.load_pulse(dr_ch, pulse_name)
            waveforms[pulse_name] = {'i_data': pulse_cyl['i_data'], 'q_data': pulse_cyl['q_data']}
        return waveforms[pulse_name]

    def add_waveforms(self, dr_ch, pulse_names):
        """Upload these kit pulses to dr_ch also if the sequence does not play them: the programs of an experiment
        that play different subsets of them (e.g. the random sequences of RB) then have the same envelope memory, which
        only the first one uploads (XilinxProg.acquire)."""
        for pulse_name in pulse_names:
            self._waveform(dr_ch, pulse_name)

    def load_pulse(self, dr_ch, pulse_name):
        """Envelope from the kit, sampled at the DAC sample times of dr_ch and scaled to DAC units.

        The samples are at t_k = k / f_DAC for t_k <= length (the DAC plays them at its own rate, so the pulse keeps its
        length and frequencies), then zeros up to a whole number of fabric cycles (samps_per_clk samples): the whole
        envelope is played, and the played length is that of the uploaded array.
        """
        pulse = self.pulse_kit[pulse_name]

        t_data = pulse['t_data'] - pulse['t_data'][0]
        s_data = pulse['s_data']
        length_us = t_data[-1]

        samps_per_clk = self.soc['gens'][dr_ch]['samps_per_clk']
        f_dac_mhz = self.soc['gens'][dr_ch]['f_fabric'] * samps_per_clk     # DAC samples per us

        # linear interpolation onto the DAC sample times within the pulse
        fun_i = make_interp_spline(t_data, np.real(s_data), k=1)
        fun_q = make_interp_spline(t_data, np.imag(s_data), k=1)
        n_samples = int(np.floor(length_us * f_dac_mhz + 1e-9)) + 1         # t_k = k / f_DAC <= length_us
        t_new = np.arange(n_samples) / f_dac_mhz
        s_new = fun_i(t_new) + 1j * fun_q(t_new)

        if 'df_mhz' in pulse:
            # detuned pulse: the envelope rotates at df relative to the generator frequency
            s_new = s_new * np.exp(1j * (2 * np.pi) * pulse['df_mhz'] * t_new)

        # the DAC full scale is |s| = 1; a larger envelope is scaled down to it (this also absorbs rounding,
        # e.g. |exp(i phi)| = 1 + 1e-16 for a detuned pulse)
        s_new = s_new / max(1, np.max(np.abs(s_new)))

        # zeros up to a whole number of fabric cycles
        n_cycles = int(np.ceil(n_samples / samps_per_clk))
        n_zeros = n_cycles * samps_per_clk - n_samples
        s_new = np.concatenate([s_new, np.zeros(n_zeros)])

        maxv = self.soc.get_maxv(gen_ch=dr_ch)
        return {'name': pulse_name,
                'i_data': np.real(s_new) * maxv,
                'q_data': np.imag(s_new) * maxv}

    # %% ADC
    def add_measure(self, ro_ch, t_us, length_us):
        """Readout window of length_us on ro_ch, starting at t_us."""
        start_cyl = np.round(self.soc.us2cycles(t_us - ADC_TRIG_ADVANCE_US)).astype(int)
        length_adc_cyl = np.round(self.soc.us2cycles(length_us, ro_ch=ro_ch)).astype(int)

        self.ro_sequence[ro_ch] = {'length_adc_cyl': length_adc_cyl}

        # all ADCs are triggered together, at the earliest window
        self.ro_sequence['trig_cyl'] = min(self.ro_sequence['trig_cyl'], start_cyl)

    def add_sleep(self, length):
        """Wait after the sequence (us), e.g. for the qubit to relax."""
        self.ro_sequence['sleep_cyl'] = np.round(self.soc.us2cycles(length)).astype(int)
