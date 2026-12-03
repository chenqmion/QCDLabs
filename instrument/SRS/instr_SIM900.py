import time

import numpy as np
import vxi11


class SIM900:
    """One module (e.g. SIM928 voltage source) in a slot of an SRS SIM900 mainframe, through a GPIB-LAN gateway."""

    def __init__(self, ip_address, slot=1, port=23, buffer_size=4096, time_out=600, line_ending="\r"):
        inst_str = f"TCPIP::{ip_address}::gpib0,2::INSTR"
        self.inst = vxi11.Instrument(inst_str)
        self.inst.timeout = time_out
        self.line_ending = line_ending
        self.slot = slot
        self.name = f"SIM900 slot {self.slot}"

        self._voltage = None
        self._output = None

        self.inst.write("*CLS" + self.line_ending)
        self.inst.write(f"FLSH {slot}" + self.line_ending)
        self.inst.ask("*IDN?" + self.line_ending)

    @property
    def status(self):
        return {'voltage': self._voltage, 'output': self._output}

    def _send_command(self, cmd):
        """Send cmd to the module in this slot; for a query, read its answer."""
        self.inst.write(f'SNDT {self.slot}, "{cmd + self.line_ending}"')
        if "?" in cmd:
            time.sleep(0.1)
            return self.inst.ask(f'GETN? {self.slot}, 80' + self.line_ending).strip()

    def output(self, flag_output=None):
        """Switch the output on (True) / off (False); without argument: the last state set (None if unknown)."""
        if flag_output is None:
            return self._output
        self._send_command("OPON" if flag_output else "OPOF")
        self._output = 1 if flag_output else 0

    def voltage(self, volt=None, force_read=False):
        command = "VOLT"
        if volt is not None:
            self._send_command(command + f" {volt:.3f}")
            self._voltage = volt
        else:
            if force_read or self._voltage is None:
                response = self._send_command(command + "?")
                # GETN answers '#3nnn<data>': '#', the number of digits (3) of the length nnn, then the data
                self._voltage = float(response[2 + int(response[1]):])
            return self._voltage

    def slow_set(self, volt, dv=0.01, dt=1):
        """Ramp the voltage to volt in steps of at most dv, one step every dt seconds."""
        if self.output() == 0:                # output known to be off: start the ramp from 0 V
            self.voltage(0)
            self.output(1)

        volt_0 = self.voltage(force_read=True)
        n_steps = max(int(np.ceil(abs(volt - volt_0) / dv)), 1)
        for val_volt in np.linspace(volt_0, volt, n_steps + 1)[1:]:
            self.voltage(np.round(val_volt, 3))
            time.sleep(dt)

    def close(self):
        self.inst.close()
