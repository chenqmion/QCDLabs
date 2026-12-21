"""IQ data -> real signal.

    sig, proj = iq_projection(iq, method='pca')                 # principal axis of the IQ points (no calibration)
    sig, proj = iq_projection(iq, method='reference', g=z_g, e=z_e)   # P(e): 0 at |g>, 1 at |e>
    sig, proj = iq_projection(iq, method='angle', angle=0.3)    # rotate by a fixed angle, take I
    sig, proj = iq_projection(iq, method='abs')                 # |IQ|
    sig, proj = iq_projection(iq, method='phase')               # angle(IQ)

    sig2 = proj.apply(iq2)      # the same projection applied to other data (e.g. the single shots)
    sigma = proj.error_of_mean(shots, dim='reps')   # standard error of the averaged signal

    pops = three_state_populations(shots, z_g, z_e, z_f, dim='reps')  # P(e), P(f) from the references of g, e, f

iq can be a numpy array or an xarray.DataArray of any shape; sig has the same shape, type and coordinates.

Adding a method: write a function  data -> Projection  and add it to iq_projection.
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
    def func(z):
        return np.real((z - center) * np.conj(direction)) / scale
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


def iq_projection(iq, method='pca', **kwargs):
    """Return (signal, projection). See the module docstring. kwargs: the parameters of the method (g and e for
    'reference', angle (and center) for 'angle')."""
    data = np.asarray(iq)
    if method == 'pca':
        proj = _pca(data)
    elif method == 'reference':
        proj = _reference(data, **kwargs)
    elif method == 'angle':
        proj = _angle(data, **kwargs)
    elif method == 'abs':
        proj = _abs(data)
    elif method == 'phase':
        proj = _phase(data)
    else:
        raise ValueError(f"unknown method '{method}': pca, reference, angle, abs or phase")
    return proj.apply(iq), proj


def three_state_populations(shots, z_g, z_e, z_f, dim):
    """P(e) and P(f) from the IQ of g, e, f (e.g. averaged references): z - z_g = P_e (z_e - z_g) + P_f (z_f - z_g),
    two real equations (I and Q). Applied to each shot (it is linear), then averaged over dim.

    Returns a dict: p_e, p_f (mean over dim), sigma_e, sigma_f (standard errors), sin_angle (sine of the angle between
    z_e - z_g and z_f - z_g: near 0, f is not separable from the line g - e).
    shots: xarray.DataArray of complex IQ with the dimension dim.
    """
    a = z_e - z_g
    b = z_f - z_g
    M_inv = np.linalg.inv(np.array([[a.real, b.real],
                                    [a.imag, b.imag]]))
    d = shots - z_g
    p_e_shots = M_inv[0, 0] * np.real(d) + M_inv[0, 1] * np.imag(d)
    p_f_shots = M_inv[1, 0] * np.real(d) + M_inv[1, 1] * np.imag(d)
    n = shots.sizes[dim]
    return {'p_e': p_e_shots.mean(dim=dim), 'p_f': p_f_shots.mean(dim=dim),
            'sigma_e': p_e_shots.std(dim=dim, ddof=1) / np.sqrt(n),
            'sigma_f': p_f_shots.std(dim=dim, ddof=1) / np.sqrt(n),
            'sin_angle': abs((np.conj(a) * b).imag) / abs(a) / abs(b)}
