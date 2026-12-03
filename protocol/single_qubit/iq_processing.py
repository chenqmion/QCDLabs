"""IQ data -> real signal.

    sig, proj = iq_projection(iq, method='pca')                 # principal axis of the IQ points (no calibration)
    sig, proj = iq_projection(iq, method='reference', g=z_g, e=z_e)   # P(e): 0 at |g>, 1 at |e>
    sig, proj = iq_projection(iq, method='angle', angle=0.3)    # rotate by a fixed angle, take I
    sig, proj = iq_projection(iq, method='abs')                 # |IQ|
    sig, proj = iq_projection(iq, method='phase')               # angle(IQ)

    sig2 = proj.apply(iq2)      # the same projection applied to other data (e.g. the single shots)
    sigma = proj.error_of_mean(shots, dim='reps')   # standard error of the averaged signal

iq can be a numpy array or an xarray.DataArray of any shape; sig has the same shape, type and coordinates.

Adding a method: write a function  data -> Projection  and register it in METHODS.
"""
import numpy as np
import xarray as xr


class Projection:
    """A fixed map  complex IQ -> real signal,  with the parameters that define it."""

    def __init__(self, method, func, **params):
        self.method = method
        self.func = func          # numpy complex array -> numpy real array
        self.params = params

    def apply(self, iq):
        if isinstance(iq, xr.DataArray):
            return iq.copy(data=self.func(iq.values))       # keep dims and coords
        return self.func(np.asarray(iq))

    def error_of_mean(self, shots, dim):
        """Standard error of the mean of the projected single shots along `dim` (xarray)."""
        projected = self.apply(shots)
        return projected.std(dim=dim, ddof=1) / np.sqrt(projected.sizes[dim])

    def __repr__(self):
        return f"Projection({self.method}, {self.params})"


# %% linear projections: signal = Re[(z - center) * conj(direction)] / scale
def _linear(method, center, direction, scale=1.0, **extra):
    func = lambda z: np.real((z - center) * np.conj(direction)) / scale
    return Projection(method, func, center=center, direction=direction, **extra)


def _pca(data):
    """Principal axis of the measured IQ points; sign: the first point projects to <= 0."""
    z = data.ravel()
    z = z[np.isfinite(z)]                 # points not measured yet (nan) do not define the axis
    center = z.mean()
    u, _, _ = np.linalg.svd(np.stack([(z - center).real, (z - center).imag]), full_matrices=False)
    direction = u[0, 0] + 1j * u[1, 0]
    if np.real((z[0] - center) * np.conj(direction)) > 0:
        direction = -direction
    return _linear('pca', center, direction, angle=np.angle(direction))


def _reference(data, g, e):
    """Projection on the g -> e axis, normalised: |g> -> 0, |e> -> 1."""
    return _linear('reference', g, e - g, abs(e - g) ** 2)


def _angle(data, angle, center=0j):
    """Rotate by -angle around center and take the real part."""
    return _linear('angle', center, np.exp(1j * angle), angle=angle)


def _abs(data):
    return Projection('abs', np.abs)


def _phase(data):
    return Projection('phase', np.angle)


METHODS = {'pca': _pca, 'reference': _reference, 'angle': _angle, 'abs': _abs, 'phase': _phase}


def iq_projection(iq, method='pca', **kwargs):
    """Return (signal, projection). See the module docstring."""
    proj = METHODS[method](np.asarray(iq), **kwargs)
    return proj.apply(iq), proj
