"""Single-qubit Clifford group for randomized benchmarking: the 24 Cliffords as pulse sequences and their unitaries."""
import numpy as np

# the 24 single-qubit Cliffords as pulse sequences, applied left to right (Epstein et al., PRA 89, 062321 (2014))
CLIFFORDS = [
    # Paulis
    [], ['X_ge'], ['Y_ge'], ['Y_ge', 'X_ge'],
    # 2pi/3 rotations
    ['X_ge/2', 'Y_ge/2'], ['X_ge/2', '-Y_ge/2'], ['-X_ge/2', 'Y_ge/2'], ['-X_ge/2', '-Y_ge/2'],
    ['Y_ge/2', 'X_ge/2'], ['Y_ge/2', '-X_ge/2'], ['-Y_ge/2', 'X_ge/2'], ['-Y_ge/2', '-X_ge/2'],
    # pi/2 rotations
    ['X_ge/2'], ['-X_ge/2'], ['Y_ge/2'], ['-Y_ge/2'],
    ['-X_ge/2', 'Y_ge/2', 'X_ge/2'], ['-X_ge/2', '-Y_ge/2', 'X_ge/2'],
    # Hadamard-like
    ['X_ge', 'Y_ge/2'], ['X_ge', '-Y_ge/2'], ['Y_ge', 'X_ge/2'], ['Y_ge', '-X_ge/2'],
    ['X_ge/2', 'Y_ge/2', 'X_ge/2'], ['-X_ge/2', 'Y_ge/2', '-X_ge/2'],
]


def _rotation(sigma, angle):
    """exp(-i angle sigma / 2): rotation by angle about the axis of the Pauli matrix sigma."""
    return np.cos(angle / 2) * np.eye(2) - 1j * np.sin(angle / 2) * sigma


_X = np.array([[0, 1], [1, 0]])
_Y = np.array([[0, -1j], [1j, 0]])
PULSE_UNITARIES = {'X_ge': _rotation(_X, np.pi), 'X_ge/2': _rotation(_X, np.pi / 2), '-X_ge/2': _rotation(_X, -np.pi / 2),
                   'Y_ge': _rotation(_Y, np.pi), 'Y_ge/2': _rotation(_Y, np.pi / 2), '-Y_ge/2': _rotation(_Y, -np.pi / 2),
                   'I': np.eye(2)}


def unitary(pulse_names):
    """Unitary of a pulse sequence (the first pulse acts first)."""
    u = np.eye(2)
    for name in pulse_names:
        u = PULSE_UNITARIES[name] @ u
    return u


def recovery(pulse_names):
    """Index of the Clifford equal to the inverse of the pulse sequence (up to a global phase: |tr(A^dag B)| = 2)."""
    u_inv = unitary(pulse_names).conj().T
    for k in range(len(CLIFFORDS)):
        overlap = np.trace(unitary(CLIFFORDS[k]).conj().T @ u_inv)
        if np.isclose(abs(overlap), 2):
            return k
    raise ValueError(f'no Clifford is the inverse of {pulse_names}')
