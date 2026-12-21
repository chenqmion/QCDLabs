from dataclasses import dataclass

FS_DAC_MHZ = 9830.4     # DAC sample rate of the RFSoC4x2; Nyquist zone 1 is below FS_DAC_MHZ / 2


@dataclass
class net:
    """One generator (drive) and, optionally, the ADC that reads it out. Frequencies in MHz, phase in degrees."""
    soc: 'QickSoc'
    dr_ch: int
    dr_frequency: float
    dr_phase: float = 0.0

    ro_ch: int = None
    ro_frequency: float = None

    @property
    def dr_phase_cyl(self):
        return self.soc.deg2reg(self.dr_phase, gen_ch=self.dr_ch)

    @property
    def dr_nqz(self):
        if self.dr_frequency <= FS_DAC_MHZ / 2:
            return 1
        return 2

    @property
    def dr_frequency_cyl(self):
        # rounded to a frequency that both the generator and the ADC can represent
        return self.soc.freq2reg(self.dr_frequency, gen_ch=self.dr_ch, ro_ch=self.ro_ch)
