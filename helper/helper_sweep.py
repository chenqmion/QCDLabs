import os
import shutil
import itertools

import numpy as np
import zarr
import xarray as xr
from tqdm.notebook import tqdm


def do_sweep(config_device, config_sweep, get_trace, file_path, flag_init=True):
    """Software sweep: set every point of config_sweep, call get_trace() and write the trace into a zarr store.

    config_device: instruments whose status is stored with the data (scalar coordinates)
    config_sweep:  [axis, ...], axis = [[func, arg_name, values], ...]; the entries of one axis are stepped together.
                   func is a method of an instrument; the data axis is called '<instrument name>_<arg_name>'.
                   [] measures a single point (e.g. when the card sweeps everything with the tProc).
    flag_init:     True: start a new store; False: write into the existing one
    """
    flag_init = _prepare_output(file_path, flag_init)

    sweep_axes = _sweep_axis_list(config_sweep)
    static_coords = _static_coords(_instr_status_coords(config_device), sweep_axes)

    sweep_shape = [len(axis['vals'][0]) for axis in sweep_axes]
    total_steps = int(np.prod(sweep_shape))

    initialized = False

    with tqdm(total=total_steps) as pbar:
        for params_val in _value_iterator(sweep_axes):

            sweep_calls, sweep_dims = _resolve_sweep_point(sweep_axes, params_val)

            # apply this sweep point to the instruments
            for func, kwargs in sweep_calls.items():
                func(**kwargs)

            trace = _decorate_trace(get_trace(), sweep_dims, static_coords)

            if not initialized:
                _init_zarr_store(file_path, trace, sweep_axes, sweep_dims, flag_init)
                store = zarr.open_group(file_path, mode='r+')
                grid = _sweep_grid(store, sweep_dims)
                initialized = True

            _write_point(store, trace, grid, sweep_dims)
            pbar.update(1)


def _prepare_output(file_path, flag_init):
    """Clear the output store if re-initializing; force init if it doesn't exist."""
    if os.path.exists(file_path):
        if flag_init:
            shutil.rmtree(file_path)
    else:
        flag_init = True

    print('initialization finished')
    return flag_init


def _value_iterator(sweep_axes):
    """All points of the sweep grid, the last axis innermost. A point has one entry per axis: the tuple of the values of
    the entries of that axis, which are stepped together (k-th value of each)."""
    points_per_axis = []
    for axis in sweep_axes:
        n_points = len(axis['vals'][0])
        points = []
        for k in range(n_points):
            point = []
            for vals in axis['vals']:
                point.append(vals[k])
            points.append(tuple(point))
        points_per_axis.append(points)
    # every combination of one point of each axis (nested loops, the last axis innermost)
    return itertools.product(*points_per_axis)


def _resolve_sweep_point(sweep_axes, params_val):
    """
    Map a sweep point to:
    - sweep_calls: {func: {arg_name: value}}  the instrument calls to make
    - sweep_dims:  {dim_name: value}          the shared-coord values this point sets
    """
    sweep_calls = {}
    sweep_dims = {}

    for axis, val_tuple in zip(sweep_axes, params_val):
        for i in range(len(axis["func"])):
            func = axis["func"][i]
            if func not in sweep_calls:
                sweep_calls[func] = {}
            sweep_calls[func][axis["arg_name"][i]] = val_tuple[i]
            sweep_dims[axis["dim_name"][i]] = val_tuple[i]

    return sweep_calls, sweep_dims


def _decorate_trace(trace, sweep_dims, static_coords):
    """
    Attach this sweep point to the trace Dataset:
    - cast every variable to complex64
    - add each swept dim as a length-1 shared dimension (its current value)
    - attach static instrument params as scalar coordinates (no new dims)
    """
    trace = trace.astype(np.complex64)
    new_dims = {}
    for dim, value in sweep_dims.items():
        new_dims[dim] = [value]
    trace = trace.expand_dims(new_dims)
    return trace.assign_coords(static_coords)


def _chunking(da_var, sweep_names):
    """One chunk per sweep point (swept dims chunked by 1), every other dim as a single chunk.

    Each sweep point is then written exactly once, without reading back or rewriting its neighbours.
    """
    chunks = []
    for dim in da_var.dims:
        if dim in sweep_names:
            chunks.append(1)
        else:
            chunks.append(da_var.sizes[dim])
    return tuple(chunks)


def _sweep_grid(store, sweep_dims):
    """{dim_name: values} of every swept dim, read once from the store (also correct when appending, flag_init=False)."""
    grid = {}
    for dim in sweep_dims:
        grid[dim] = store[dim][:]
    return grid


def _write_point(store, trace, grid, sweep_dims):
    """Write one sweep point into the zarr store by integer index (no coordinate lookup in the store)."""
    # position of this point along each swept dim
    index = {}
    for dim, value in sweep_dims.items():
        index[dim] = int(np.flatnonzero(grid[dim] == value)[0])

    for name, da_var in trace.data_vars.items():
        array = store[name]
        dims = array.metadata.dimension_names
        # swept dims: the integer position (which removes the dim); the other dims: all of them
        key = []
        shape = []
        for d, n in zip(dims, array.shape):
            if d in index:
                key.append(index[d])
            else:
                key.append(slice(None))
                shape.append(n)
        # the swept dims have length 1 in the trace: reshape drops them
        array[tuple(key)] = da_var.transpose(*dims).values.reshape(shape)


def _init_zarr_store(file_path, trace, sweep_axes, sweep_dims, flag_init):
    """Build the full-size zarr template from the first trace."""
    ds_dummy = _create_dummy(trace, sweep_axes)

    sweep_names = list(sweep_dims)
    encoding = {}
    for name, da_var in ds_dummy.data_vars.items():
        encoding[name] = {"chunks": _chunking(da_var, sweep_names),
                          "compressors": None}     # IQ noise does not compress; compression only costs CPU

    if flag_init:
        ds_dummy.to_zarr(file_path, mode='w', zarr_format=3,
                         encoding=encoding, consolidated=False)


# %% sweep description and zarr template
def _instr_status_coords(config_device):
    """{'<instrument>_<param>': value} of the status of every instrument."""
    coords = {}
    for instance in config_device:
        for key, value in instance.status.items():
            coords[f"{instance.name}_{key}"] = value
    return coords


def _static_coords(status_coords, sweep_axes):
    """The status coordinates that are not swept (stored as scalar coordinates)."""
    swept = []
    for axis in sweep_axes:
        swept.extend(axis['dim_name'])
    static = {}
    for name, value in status_coords.items():
        if name not in swept:
            static[name] = value
    return static


def _sweep_axis_list(config_sweep):
    """config_sweep = [axis, ...], axis = [[func, arg_name, values], ...] -> one dict per axis."""
    sweep_axes = []
    for linked_sweep in config_sweep:
        axis = {'func': [], 'arg_name': [], 'vals': [], 'dim_name': []}
        for func, key, vals in linked_sweep:
            axis['func'].append(func)
            axis['arg_name'].append(key)
            axis['vals'].append(vals)
            axis['dim_name'].append(f"{func.__self__.name}_{key}")
        sweep_axes.append(axis)
    return sweep_axes


def _create_dummy(trace, sweep_axes):
    """All-NaN template Dataset spanning the full sweep grid, built from the first trace.

    Each data variable keeps its own dims:
    - swept dim (listed in sweep_axes) -> the full sweep grid
    - any other dim (the instrument's own axis, e.g. frequency or reps) -> the coords of the first trace
    """
    sweep_full = {}
    for axis in sweep_axes:
        for dim_name, vals in zip(axis['dim_name'], axis['vals']):
            sweep_full[dim_name] = np.unique(vals)

    data_vars = {}
    coords = {}
    for var_name, da_var in trace.data_vars.items():
        dims = []
        shape = []
        for d in da_var.dims:
            if d in sweep_full:
                values = sweep_full[d]
            else:
                values = da_var.coords[d].values
            coords[d] = values
            dims.append(d)
            shape.append(len(values))
        data_vars[var_name] = (tuple(dims), np.full(tuple(shape), np.nan, dtype=np.complex64))

    ds_dummy = xr.Dataset(data_vars, coords=coords)

    # carry over scalar / non-dimension coords (e.g. reps, static instrument params)
    for aux_key in trace.coords:
        if aux_key not in trace.dims:
            ds_dummy = ds_dummy.assign_coords({aux_key: trace.coords[aux_key].values})

    return ds_dummy
