# QCDLabs
Measurement code for superconducting circuits in QCD Labs: instrument drivers, QICK (RFSoC) pulse sequences, sweeps saved as zarr, and fitting.

## Layout
| Folder | Content |
|---|---|
| `instrument/` | Instrument drivers (socket / vxi11). `xilinx_qick/`: QICK v1 card (`XilinxProg`), several cards (`XilinxCluster`), pulse composer (`composer_v1`). |
| `helper/` | Generic helpers: `do_sweep` (sweep → zarr), plot style (`config_plot`). |
| `protocol/single_qubit/` | Qubit + resonator measurements: `params.py` (yaml ↔ sheet parameters), `single_qubit_sheets.py` (one sheet per experiment), `pulse_shapes.py`, `clifford.py` (RB), `fitting.py`, `iq_processing.py`. |
| `lab/` | Measurement folders (notebooks, `sample_N_params.yaml`, pulse files). Each PC keeps its own. |
| `test/` | Small examples for single instruments. |

## Workflow
1. `sample_N_params.yaml` is the reference for a sample:
   - sections `sample` (transition frequencies, dispersive shifts), `wiring`, `readout`, `coherence`: merged into flat
     parameters by `load_params`. `freq_a_hz` is the resonator frequency, `freq_adc_hz` the readout frequency (readout
     pulse and ADC demodulation).
   - sections `pulse_<shape>` (`pulse_rectangular`, `pulse_gaussian`, `pulse_patch_m14`, ...): the calibrated pulses of
     one shape, `{X_ge: {tau_us, gain}, X_ge/2: {tau_us, gain}, ...}`. Every section must be complete.
   - `pulse_file` (top level): the file (`np.save` of `{name: {'t_data', 's_data'}}`, next to the yaml) of the pulses
     that are not rectangular or gaussian; `pulse_shape='patch_m14'` plays the pulse of that name.

   Fit cells write results back with `update_params(path, *sections, name=value)`, which keeps the comments
   (ruamel.yaml), e.g. `update_params(path, 'pulse_gaussian', 'X_ge', gain=0.93)`.
2. Measurement notebook, one cell per measurement:
   ```python
   params = load_params('sample_1_params.yaml')
   conf_params = load_conf(params, pulse_shape='gaussian', tau_delay_us=0.2)
   xilinx_1.register_sweep(sheet_t1, **conf_params)
   do_sweep([xilinx_1], [[[xilinx_1.sweep, 'tau_delay_us', tau_list]]], xilinx_1.acquire, data_dir / 'sample_1_T1.zarr')
   ```
   `load_conf` maps the yaml names to the sheet names and puts the section `pulse_<pulse_shape>` into `pulse_cal`
   (`test_shape`: the pulse interleaved in RB). A sheet reads its parameters from the attributes of the card.
   Parameters given as `[start, stop, n]` are swept by the tProc; `do_sweep(..., [], ...)` then measures them in a
   single acquisition.
   Each notebook defines `sample = 'sample_N'` once; file names and the yaml follow from it.
3. Calibration notebook (`<date>_card_<n>_<sample>_fast_calibration.ipynb`, one per sample), run from top to bottom:
   amplitude Rabi (rough: X_ge of rectangular and gaussian, X_ef of `cal_shape`; scans up to `gain_max`) -> RamseyXY
   (virtual detuning, x and y: the qubit frequency with its sign) -> RamseyXY of e-f (`chi_qq_hz` for the patch pulses)
   -> patch pulses and their rough amplitude -> fine amplitude (error amplification at the calibrated gain, with g / e
   references) -> AllXY (check) -> single shot -> RB (`rb_shape`: the shape of the Cliffords, e.g. the patch pulses;
   `rb_interleave_list`: '' standard RB, 'I' a wait as long as X_ge, 'X_ge' interleaved RB).
   The results go to the daily copy of the yaml: the first calibration of the day of a value is always written, later
   ones only if the change is larger than 2 sigma (`params.update_needed`). `wiring.phase_sign` (the sign between the
   phase of the envelope and the rotation axis) is measured once per setup in section 1.
4. Plot notebook: one cell plots |IQ|, phase and the IQ projection; the next cell fits and can update the yaml.
   The fits in `fitting.py` use model parameter names (`f0_hz`, `gain_pi`, ...); the cell maps them to yaml names.
   While the measurement is running, the raw data is plotted and the fits are skipped.

## Data
Each zarr file holds the data with the sweep axes as coordinates; the scalar parameters of the instruments (e.g. the
register_sweep parameters, `pulse_shape`) are stored as scalar coordinates. The calibrated pulses (`pulse_cal`) are
not stored: they are those of the yaml at the time of the measurement.

## Updating the measurement PC
The measurement PC is offline and has its own `lab/` content. Copy only the code over the folders of the same name:
`helper/`, `instrument/`, `protocol/`, `README.md`, `requirements.txt`. Never copy the whole `lab/` folder; copy single
lab files (e.g. a new notebook) by hand. Restart the Jupyter kernel afterwards.

## Requirements
`pip install -r requirements.txt`. `qick` must match the version on the boards.
