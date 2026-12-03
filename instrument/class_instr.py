import socket
import time


class instr:
    """Instrument controlled with text commands (SCPI) over a TCP socket. A command with '?' is a query: its answer
    (up to the newline) is returned."""

    def __init__(self, name: str, ip_address: str, port=5025, buffer_size=1024, time_out=10, line_ending="\n"):
        self.name = name
        self.ip_address = ip_address
        self.port = port
        self.buffer_size = buffer_size
        self.time_out = time_out
        self.line_ending = line_ending

        self._connection = socket.create_connection((ip_address, port), timeout=time_out)
        print(f"Connected to {self.name} [{self.ip_address}:{self.port}].")

    def close(self):
        self._connection.close()
        print(f"Disconnected from {self.name} [{self.ip_address}:{self.port}].")

    def _send_command(self, command: str):
        self._connection.sendall((command + self.line_ending).encode('ascii'))
        time.sleep(0.05)                     # give the instrument a moment to process the command

        if "?" not in command:
            return None

        response = b""
        while b"\n" not in response:         # the answer ends with a newline
            chunk = self._connection.recv(self.buffer_size)
            if not chunk:                    # the instrument closed the connection: no more data will come
                raise ConnectionError(f"{self.name} closed the connection while answering '{command}'.")
            response += chunk
        return response.decode('ascii').strip()
