import re

import numpy as np

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from class_instr import instr

class Valon5015(instr):
    def __init__(self, name, ip_address, port=23, buffer_size=1024, time_out=30, line_ending='\r'):
        super().__init__(name, ip_address, port=port, buffer_size=buffer_size, time_out=time_out, line_ending=line_ending)

        self._frequency = None
        self._power = None
        self._output = None
        self._enable = None
        self._reference = None

        self.output(False)
        self._send_command("?")

    @property
    def status(self):
        params_dic = {}
        # params_dic['name'] = self.name
        params_dic['frequency_hz'] = self._frequency
        params_dic['power_dbm'] = self._power
        params_dic['output'] = self._output
        params_dic['enable'] = self._enable
        params_dic['reference'] = self._reference
        return params_dic

    # settings 
    def frequency(self, frequency_hz = None, force_read = False):
        command = "FREQ"
        if frequency_hz is not None:
            self._send_command(command + f" {int(np.round(frequency_hz)):1d}")
            self._frequency = frequency_hz
        else:
            if force_read or self._frequency is None:
                response = self._send_command(command + "?")
                response = re.search(r"F\s([\d\.]+)\s", response).group(1)
                self._frequency = float(response) * 1e6
            return self._frequency

    def power(self, power_dbm = None, force_read = False):
        command = "PWR"
        if power_dbm is not None:
            self._send_command(command + f" {power_dbm:.3f}")
            self._power = power_dbm
        else:
            if force_read or self._power is None:
                response = self._send_command(command + "?")
                response = re.search(r"PWR\s(-?[\d\.]+);", response).group(1)
                self._power = float(response)
            return self._power

    def reference(self, ref_source = None, force_read = False):
        """'EXT' or 'INT' (anything else than 'EXT')."""
        command = "ReferenceSource"
        if ref_source is not None:
            is_ext = ref_source == 'EXT'
            self._send_command(command + f" {int(is_ext)}")
            self._reference = 'EXT' if is_ext else 'INT'

        else:
            if force_read or self._reference is None:
                response = self._send_command(command + "?")
                self._reference = response
            return self._reference

    def output(self, flag_output = None, force_read = False):
        command = "OEN"
        if flag_output is not None:
            if flag_output:
                self.enable(True)          # the output needs the synthesizer powered up
            str_output = "ON" if flag_output else "OFF"
            self._send_command(command + f" {str_output}")
            self._output = str_output
        else:
            if force_read or self._output is None:
                response = self._send_command(command + "?")
                self._output = float(response)
            return self._output

    def enable(self, flag_enable = None, force_read = False):
        command = "PDN"
        if flag_enable is not None:
            str_enable = "ON" if flag_enable else "OFF"
            self._send_command(command + f" {str_enable}")
            self._enable = str_enable
        else:
            if force_read or self._enable is None:
                response = self._send_command(command + "?")
                self._enable = float(response)
            return self._enable

