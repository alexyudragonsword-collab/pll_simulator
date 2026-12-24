# pllsim — System-Level / Behavioral PLL Simulation

Python behavioral models of six PLL architectures with phase-noise budgeting,
spurious analysis and built-in calibration algorithms.

**Illustrated design guide** (bilingual EN/中文): open
[`docs/index.html`](docs/index.html) in a browser — design rationale, worked
examples with plots, cross-domain result comparisons and lessons learned.

Also: [`CONTRIBUTING.md`](CONTRIBUTING.md) (setup, the conventions that bite,
how to add a preset/example/architecture, how a release actually happens),
[`docs/config-reference.md`](docs/config-reference.md) (every editable config
field with its units), [`docs/release-notes/`](docs/release-notes) (one file
per version: which number changed and why) and
[`docs/roadmap.md`](docs/roadmap.md) (known gaps, measured — plus the limits
that are scope rather than backlog).  MIT licensed.

| Architecture | Frequency domain | Time domain | Example | Jitter class |
|---|---|---|---|---|
| Charge-pump PLL (int-N / frac-N + DTC) | s-domain linear phase model | ref-edge event-driven | ex01, ex02 | ~170–260 fs |
| Sub-sampling PLL (+ FLL, int-N & **frac-N/DTC**) | **exact discrete z-domain** | ref-edge event-driven | ex03, ex08 | ~140–170 fs |
| Sampling PLL (reference-sampling, int-N & **frac-N/DTC**) | s-domain | ref-edge event-driven | ex04, ex14 | ~75–200 fs |
| ADPLL (counter+TDC / DTC+BBPD) | exact z-domain | ref-edge event-driven | ex05 | ~110 fs |
| Injection-locked clock multiplier (+ FTL, timing cal) | z-domain realignment model | per-cycle recursion (+intra-period spur sampling) | ex06, ex08 | ~115 fs |
| Multiplying DLL (edge replacement + digital tuning) | 1−ZOH oscillator NTF | per-cycle recursion (+intra-period sampling) | ex12 | ring-limited |

Beyond the architectures: **loop synthesis** (`pllsim.synth` — filter/DLF
component values from UGB/PM targets, jitter-vs-bandwidth optimization, ex07),
**second-order impairments** (Kvco nonlinearity, supply pushing, reference-
doubler duty error, coarse band selection — ex09), **literature benchmarks
against seven JSSC papers** — Gao'09/'10 integer-N SSPLL (ex10, in-band
−126 dBc/Hz / 0.15 ps class), Dartizio'23 DTC+BBPD digital PLL (77 fs @
9.25 GHz), Markulić'16 fractional DTC-SSPLL (176/198 fs @ 10.24 GHz),
Wu'19 fractional sampling PLL (75 fs @ 6.25 GHz, 10 kHz–10 MHz band),
Da Dalt'03 integer-N charge-pump PLL (−115 dBc/Hz @ 1 MHz on 2.488 GHz),
Helal'09 pulse-injection-locked clock multiplier (130 fs, ×64) and
Elshazly'13 digital MDLL (400 fs, ×4) — one anchor per architecture,
landing on the published number with labelled technology-plausible
assumptions (ex14), **deterministic fractional-spur prediction** (bit-true
MASH-through-DTC tones referred through the loop NTF, 0.2 dB against the
time domain; worst-channel law and INL spec extraction — ex15),
**bench-data import** (`pllsim.fit`: Leeson fit, closed-loop estimators,
NNLS budget attribution with identifiability groups — ex16; or skip the fit:
`OscConfig.pn_table` takes the measured curve as the oscillator, in both
domains, for every loop but the ADPLL), **two-point
GMSK modulation + EVM** (`pllsim.modulation`, ADPLL and SSPLL injection —
ex17), an **architecture selector** (`pllsim.selector` ranks all seven
architectures against a requirement with synthesized loops — ex18),
**channel-hop settling analysis** (`pllsim.settling`: pull-in/phase
settling instants, seed-population statistics and the FLL hand-off
stability bound — ex19), **drift-tracking validation** (per-cycle DTC
gain trajectories through the background LMS: tracking walls, spur
penalty, mu selection rule — ex20), **named PVT corners, lock detection and
injection pulling** (`pllsim.corners` applies SS/FF/SF/FS without retuning
the loop, `blocks.lockdetect` is the asymmetric up/down counter real silicon
ships, `OscConfig.pull_*` is Adler — ex21), **Monte Carlo yield analysis**
(`pllsim.montecarlo` — multiprocess mismatch/corner sweeps with calibration
running per chip, ex11: 100 chips in ~77 s), a **Verilog-AMS export
bridge** (`pllsim.export`, ex13 — per config: bit-true synthesizable RTL for
the digital blocks verified with iverilog at zero tolerance, a cycle-true
wreal/RNM top with golden-CSV testbench for Cadence digital-top regressions,
and an electrical VAMS netlist for block-level AMS verification), and a
**clock phase-noise profile export** (`pllsim.export.clock_profile`, ex22 —
the total L(f) on a log-uniform 100 Hz–f0/2 grid plus the spur table as a
small YAML file, the one thing a SerDes link simulator needs to run on a
pllsim clock instead of on white jitter; `pllsim export ... --clock-profile`
writes it from the shell, and `--multiply-by N` writes the clock after an
integer ×N multiplier, with the multiplier's floor and harmonic rejection
as required inputs rather than invented defaults).

Coverage targets: fref = 19.2–500 MHz, fout up to 12 GHz, integrated jitter
50–200 fs (1 kHz–100 MHz band, configurable).

## Install & run

```bash
pip install -e .          # numpy, scipy, matplotlib
pip install -e .[fast]    # + numba: the time-domain loops compile, 10-50x faster
pytest tests/             # 2025 tests: closed-form math + architecture behavior
python examples/ex01_cppll_intn_19p2m_4p8g.py   # plots land in examples/out/
```

**GUI** — every capability behind a workbench, in two flavors:

```bash
pip install -e .[gui]     # browser (streamlit), bilingual zh/EN
pllsim-web

pip install -e .[guiqt]   # native desktop (PySide6), bilingual zh/EN
pllsim-gui                # or: python -m pllsim.guiqt

pllsim presets                                   # no GUI at all: the library from a shell
pllsim analyze sspll_19p2m_4p8g --set osc.pn_dbchz=-118 --set fll_i=1u
pllsim simulate cppll_frac_38p4m_6g --cycles 200k --start-offset=-5M --json
pllsim sweep spll_100m_8g --field cp.icp --values 0.5m,1m,2m
pllsim corners adpll_100m_10p05g       # PVT report;  pllsim export ... --out dir
pllsim config sspll_19p2m_4p8g --set fll_i=1u --out my.pllsim.json   # then --config my.pllsim.json anywhere
```

**Speed.**  Every time-domain loop is a *kernel* (`core/jit.py`): with the
`[fast]` extra installed, numba compiles it on first use and caches the
machine code; without it the very same function runs as Python, so there is
no second implementation.  Measured on 40k cycles: 15–33× on the
once-per-edge loops, ~70× with `fine_oversample=64`, 3–6× where the FFT
post-processing already dominated (ILCM, MDLL, the counter ADPLL).  The
two paths are held bit-identical for every preset by `tests/test_kernels.py`;
`PLLSIM_JIT=0` forces the Python path.

Every field takes the forms' notation — `19.2M`, `680p`, `2ms`, `100k` — in
the GUIs, in `--set`, and in the sensitivity gate that drives them.  A
**config file** is a preset name plus the edited fields, stored as JSON
numbers so it round-trips bit-exactly; the web workbench downloads and
uploads it, the Qt one has Save/Load buttons, the phone passes it through a
text box (copy out, paste in), and `pllsim config --check` says whether a
file still loads against this version — a field the code no longer has is
refused with its name, never dropped.

Pages (both flavors): architecture workbench (preset -> edit every Config
field -> analyze/simulate with plots), loop synthesis, architecture
selector, spur prediction, measured-PN fitting, two-point modulation, hop
settling, drift tracking, Monte Carlo, VAMS export, benchmarks, and a
phase-noise unit converter (degrees / RMS jitter / integrated dBc at a
carrier — showing both dBc conventions, which sit 3.0103 dB apart) and a
figure-of-merit calculator (PLL jitter FoM and VCO FoM; power is an input,
because this package does not model it).

**Windows executables** (no Python needed): two GitHub Actions workflows
build ONEFILE exes for both GUIs and smoke-test them on the runner before
upload — `windows-exe` (PyInstaller: fast build, self-extracting) and
`windows-exe-nuitka` (Nuitka: real C compilation via MSVC — much slower
build, faster startup; qt and web build as independent jobs).  Trigger
either from Actions -> Run workflow and pick `target` = `qt`, `web` or
`both` — these are Windows runners and the web compile is the long one,
so both is opt-in.  Download `pllsim-gui-qt[-nuitka].exe`
(desktop, windowed) and `pllsim-gui-web[-nuitka].exe` (starts the local
server and opens your browser; its console window is the server log) from
the run's artifacts, or pass an existing release tag to attach them as
release assets.  Expect large files (Python + numpy/scipy/matplotlib
bundled; the web exes also carry streamlit).

**Android app** (fully offline; workbench, spur prediction, hop settling,
architecture selector with candidate handoff, loop synthesis, two-point
modulation, drift tracking, literature benchmarks, phase-noise unit
conversion and figures of merit): `android/` is a
Gradle project embedding CPython via Chaquopy —
a WebView front end over `pllsim.appbridge`, with the parameter form
generated from the same `guiutil.FIELD_INFO` as both desktop GUIs.  Build a sideload APK from
Actions -> Android APK -> Run workflow (manual only; it is not a release
gate), or locally with Android Studio opened on `android/` — after first
running `python -m build --sdist --outdir android/app/pysrc .` from the
repo root, which produces the pllsim archive the app embeds (the Gradle
config refuses to guess and says exactly this if it is missing).

Navigation is a left drawer: entries listed vertically, opened by an edge
swipe or the hamburger, closed by choosing one.  A horizontal tab bar was
carried alongside it for one release so the two could be compared on a real
device; that is settled.

Each CI run produces **two APKs** from the same source.  The *interpreted*
one ships pllsim as `.py`, from an sdist — the plain build.  The *compiled*
one has the modelling packages (`core`, `arch`, `blocks`, `calibration`)
Cython-compiled to `.so` and installed from per-ABI wheels built by
`packaging/android_wheel.py`; `strings` on the interpreted build prints back
function names, line numbers and whole docstrings, and this one gives machine
code instead.  Behaviour is identical — the full suite passes against the
compiled package with every `.py` deleted, and `analyze()` is bit-identical.
It protects the formulas only: `assets/www/app.js` stays plain text and preset
values are one `fields()` call away at runtime.  Locally,
`gradle -p android :app:assembleDebug` builds whichever of the two `pysrc/`
holds.  The app pins
Python 3.10 because Chaquopy's package repository has no scipy wheel for
anything newer — the pyproject dependency floors are verified against that
stack, and `cairn/android-app.md` records the constraints before you change
any of this.

Quick start:

```python
from pllsim import presets

pll = presets.sspll_19p2m_4p8g()
ar = pll.analyze()                 # linear model: PN breakdown, PM/UGB, jitter
print(pll.design_report(ar))
sim = pll.simulate(300_000, seed=1, f_start_offset=-25e6)   # time domain
from pllsim.plotting import plot_pn_breakdown
plot_pn_breakdown(ar, sim, save="pn.png")   # overlay: model vs periodogram
```

Every architecture follows the same contract (`pllsim.arch.base.PLLBase`):
`analyze()` returns an `AnalysisResult` (per-source PSD breakdown, loop
metrics, analytic spurs, RMS jitter), `simulate()` returns a `SimResult`
(phase/frequency/control trajectories, calibration traces, periodogram,
FFT-extracted spurs).

## Conventions

* Internal phase PSDs are **double-sideband** S_phi(f) in rad²/Hz; plots and
  spot numbers are L(f) = S_phi/2 in dBc/Hz.  Locked down by unit tests.
* RMS jitter: sigma_t = sqrt(∫S_phi df) / (2π f_out), default band 1 kHz–100 MHz.
* Frequency responses are **grid-evaluated** complex responses
  (`core.freqresp.FreqResponse`), not polynomial TFs — s-domain, z-domain,
  pure delay and ZOH elements mix freely and 12 GHz/100 kHz dynamic range
  causes no numerical trouble.
* Time domain runs **one step per reference cycle** (phase accumulation,
  closed-form divider edges, exact `expm`-based loop-filter updates) — no
  nanosecond time stepping at 12 GHz.
* Cross-domain regression: for every dual-domain architecture the settled
  time-domain periodogram must match the linear model within 2–3 dB
  band-averaged (test-enforced).

## Architecture notes

### CPPLL (`arch/cppll.py`)
Open loop `G(s) = Icp·Kvco·Z(s)/(N·s)` with 2nd/3rd-order passive filter
(state-space, exact discrete updates verified against `solve_ivp`).
Noise: reference & divider (×N·H), CP current (duty-cycled, ×2πN/Icp·H),
filter resistors (×2πKvco/s·E), VCO (×E), MASH-m ΔΣ quantization
(shaped, ×H; after DTC cancellation scaled by the gain error no LMS removes, and INL).
Reference spur analytic: mismatch/leakage charge → control ripple V1 →
`20·log10(Kvco·V1/2fref)`.  Time domain models the PFD/CP with cycle-slip
clamp, acquisition, fractional spurs and LMS/LUT DTC calibration transients.

### SSPLL (`arch/sspll.py`)
No divider in the loop; PD gain `A [V/rad]` is referred to **output** phase,
so CP/LF noise is not N-multiplied (reference noise still is — inherent to
×N multiplication).  Because SSPLLs run aggressive UGB/fref, `analyze()` uses
the **exact discrete loop**: the transfer from a cycle's charge to the control
voltage's *mean over that cycle* (`LoopFilter.charge_mean_tf_z`, the simulated
update law, sampling-pulse width included) — an oscillator integrates its
control voltage, so the mean is what advances the phase.  Loop-injected noise
images are ZOH-attenuated and the continuous VCO keeps E→1 beyond fref/2.  The
SSPD sine nonlinearity false-locks at any integer multiple of fref — the
hysteretic counter-FLL (proportional taper inside the release band) acquires
and hands off, provided its current's step through the filter resistor stays
inside that band (`Kvco·i_fll·R2 < fll_release`, checked with the slew bound
by `settling.fll_stability`); both behaviors are demonstrated and
test-enforced.

### SPLL (`arch/spll.py`)
Reference-sampling dual: a divided VCO edge samples the reference sine, PD
gain referred to **reference** phase ⇒ sampler kT/C and gm noise are
×N at the output.  Same front-end as the SSPLL — ex03 vs ex04 is the honest
architecture comparison.

### ADPLL (`arch/adpll.py`)
Counter-assisted (Staszewski) mode: FCW accumulator vs counter+TDC, DLF
`L(z) = α + ρ/(1−z⁻¹)` (+IIR stages), normalized DCO, 1st-order dithered DCO
quantization.  Exact z-domain `G(z) = L(z)·(Kdco/K̂dco)·z⁻¹/(1−z⁻¹)` including
the update delay.  Calibrations: **KDCO FCAL** (open-loop two-point — a
closed-loop two-point measurement is information-free because the integrator
absorbs the perturbation), **TDC period normalization** (codes-per-period
EMA cancels TDC gain error exactly).  DTC+BBPD mode: MASH+DTC alignment,
bang-bang PD with self-consistent linearization `Kbb = sqrt(2/π)/σt`
(fixed-point iteration), sign-sign LMS DTC gain calibration.

A sampled loop has two spectra and `analyze()` gives both.  `pn_breakdown`
and `jitter_fs` are the **output**: the loop moves the DCO once per reference
period and its frequency holds in between, so every term that reaches the
output through the tuning word is its reference-rate sequence times
`sinc²(f/fref)`, and the DCO's own noise passes directly above the loop's
reach.  `pn_sampled` is the phase **at the reference instants** — periodic in
fref, valid to fref/2, what the detector sees and what `simulate()`'s
once-per-edge record holds.  They are one curve inside the loop's reach and
3 dB apart at 0.45 fref on the stock loop; `compare_domains` and the overlay
plot pick the one that matches the record they are given.

DCO nonlinearity (`osc.nl1/nl2`) and, in `dtc_bbpd` mode, `kdco_est_error`
are refused rather than modelled: the DCO word is an integer in LSB that a
per-volt coefficient cannot describe, and the BBPD loop filter drives that
word directly with no Kdco estimate in the path.  Both were found by the
field-sensitivity gate — one computed NaN, the other read correctly and did
nothing.

### ILCM (`arch/ilcm.py`)
Per-reference-cycle realignment `e⁺ = (1−β)·wrap(e + Δφ_drift + φ_osc) + β·φ_inj`.
Oscillator noise enters as per-cycle phase increments ⇒ phase-PSD NTF
`(1−β)(1−z⁻¹)/(1−(1−β)z⁻¹)` (highpass, injection bandwidth ≈ β·fref/2π);
reference/injection-path lowpass ×N.  The nearest-edge wrap gives the lock
range `β·fref/2` (Adler LC cross-check `f0·Iinj/(2Q·Iosc)` reported).
Injection spur = first Fourier coefficient of the drift sawtooth — matches
the time-domain FFT within 1 dB across a 0.25–8 MHz error sweep (ex06).
The bang-bang FTL keeps the free-running frequency aligned; its residual
sets the spur floor.

### MDLL (`arch/mdll.py`)
The ILCM's limiting case: once per reference period the ring's edge is not
pulled toward the reference but *replaced* by it, so accumulated oscillator
jitter resets to zero every Tref and only the intra-period accumulation
survives — oscillator noise sees `NTF = 1 − ZOH(f)` (|NTF| ≈ πf/fref at low
offset, a highpass far more aggressive than any realizable PLL bandwidth);
the reference path is a flat ×N up to Nyquist.  A bang-bang digital tuning
loop holds the free-running period at Tvco; its residual frequency error
makes the per-period phase ramp and hence the fref spur, by the same
sawtooth mechanism as the ILCM.  Time domain is exact per reference cycle
with the intra-period record oversampled by default (M = 4), which is where
its jitter figure lives.  Integer multiples only.

## Calibration library (`calibration/`)

| Algorithm | Used by | Notes |
|---|---|---|
| `LMSGainCal` / `SignSignLMS` | DTC gain (CPPLL/ADPLL) | error-DC removal built in — the loop's equilibrium phase error is nonzero (CP mismatch/leakage) and would saturate a raw sign correlator |
| `LUTCal` | DTC INL | piecewise LUT, visit-weighted mean/ramp projection restricted to visited bins |
| `KdcoCal` | ADPLL | open-loop two-point FCAL state machine |
| `TdcPeriodCal` | ADPLL | Staszewski period normalization |
| `FLLStateMachine` | SSPLL/SPLL | counter FD, hysteresis, proportional taper in the release band |
| `FTL` | ILCM | bang-bang free-running frequency tracking, gear-shift option |
| `InjTimingCal` | ILCM | sign-sign LMS on injection timing |

All calibrators record `.trace` for convergence plots
(`plotting.plot_cal_convergence`).

## Spur analysis

* **Reference spurs** (at fref and its harmonics): analytic ripple models per
  architecture, and measurable in the time domain with `fine_oversample`.
  In lock a type-II loop has already zeroed the *net* per-period charge, so
  what remains is a doublet of opposite-sign pulses that cancels in area; the
  fref component survives only through `2·sin(π·fref·Δt)`, which is 38 dB of
  suppression for a 200 ps reset at 19.2 MHz.  Leakage is exempt — a constant
  current has no fref component, so its whole fundamental comes from the
  narrow correction pulse.
* **Fractional spurs** (< fref/2): expected offsets from `frac_spur_offsets`
  (k·frac folded), measured by noise-floor-subtracted integration of the
  full-length periodogram (`core.spectrum.find_spurs`); NaN = below floor.
* **Injection spurs** (fref offset): ILCM records the intra-period phase ramp
  analytically at M× oversampling so the spur is visible in the FFT, plus the
  sawtooth analytic estimate.

## Repository layout

```
src/pllsim/
  core/        freqresp, noise, jitter, fom, spectrum, colored, deltasigma,
               engine, results, dtcspurs, tdcspurs, boundaries, jit
  blocks/      loopfilter, oscillator, chargepump, dtc, tdc, sampler, lockdetect
  calibration/ lms, gain_cal, ftl
  arch/        base, cppll, sspll, spll, adpll, ilcm, mdll
  export/      RTL + RNM + electrical-VAMS emitters, golden engine, manifest,
               clock_profile (L(f) + spurs as YAML for a SerDes link simulator)
  guiqt/       PySide6 desktop GUI      webgui/  Streamlit web GUI
  corners.py  fit.py  modulation.py  montecarlo.py  selector.py
  settling.py  synth.py  validation.py
  guiutil.py   GUI-support introspection (no GUI dependency), config files
  appbridge.py JSON bridge for embedded hosts (the Android app)
  cli.py       the `pllsim` command: analyze / simulate / sweep / corners / export / config
  plotting.py  presets.py
examples/      ex01..ex22 (plots into examples/out/)
tests/         closed-form core math + architecture-level regressions
```

## What CI enforces

`ruff` on `src tests examples packaging`; `mypy` on the whole package
(`files = ["src/pllsim"]` in `pyproject.toml` — `export/` and `webgui/` were
the last two paths outside, fixed rather than silenced); the full test suite
three ways: on 3.11 with the kernels interpreted (this leg carries the
coverage floor), on 3.12 with them compiled, and on the declared floor
(3.10, numpy 1.24) where numba is absent entirely.  The split is not
cosmetic — a compiled function never executes its Python lines, so
measuring coverage with the kernels compiled reads 84 % against a real
92 %.

Two things the coverage number does not say.  The Streamlit pages are driven
by 23 tests through `AppTest`, which execs each file rather than importing it,
so coverage attributes none of it — `webgui/Home.py` reads 0% while its test
passes.  And a covered line is a line that ran, not a line whose answer was
checked; the physics is pinned by cross-domain comparison, not by that
percentage.

## Known modeling limits

* CPPLL/SPLL `analyze()` uses the continuous-time approximation (warned when
  UGB > fref/10); the SSPLL and ADPLL use exact discrete models (the ADPLL's
  then carried to the continuous-time output, see its section).  Cross-domain
  tests bound the residual CT-vs-DT deviation: 1.7 dB at the deepest loop the
  synthesizer will build, in the band nearest fref/4.
* A record taken once per reference edge cannot show spurs at ≥ fref/2 — the
  control node's ripple lives inside one reference period, so one sample per
  edge sees a single point on it.  Pass `fine_oversample=M` and the analog
  loops record M control-voltage samples per period from the charge pump's
  actual current waveform, which puts the reference spur in the FFT
  (`simulate()` then reports it in `spurs_fft`; 0.02 dB against the analytic
  model at M = 512).  M must resolve `cp.t_reset` or the reading comes back
  low, and all three surfaces say so next to the knob.  ILCM and MDLL oversample by
  default because their jitter figure is defined inside the period.
* TDC/DTC quantization in-band noise is treated as white in the linear model;
  the deterministic (tonal) component appears in the time domain only.
* BBPD linearization is conservative when the loop is quantization-dominated;
  the time-domain result is the reference.
* `simulate()` integrates its jitter figure only to 0.45·fref (a
  reference-edge record shows nothing above); `analyze()` integrates the
  full `int_band`.  Whenever the band reaches past 0.45·fref the two
  headline numbers cover different bands — the simulation now says so in a
  note, and `pllsim.validation.compare_domains` returns a pair integrated
  over the same band.
* Synthesized flicker is faithful only above max(fref/n_settled,
  fref/65536): below the record's own floor nothing exists, and the 1/f
  generator's chunked synthesis decorrelates across 65536-sample refills.
  `simulate()` says so in a note whenever its integration band reaches below
  that floor — only long records get there, since the Welch resolution must
  first drop under fref/65536.
* A configured `fout` the oscillator cannot reach (ILCM/MDLL digital tuning
  ranges are finite; a ring railed against its word is still "running") used
  to come back as an ordinary result gigahertz off target.  `simulate()` now
  compares the tail of the frequency record against `fout` — the same
  fref/1000 criterion `compare_domains` uses to refuse an unlocked loop — and
  says so in a note that every GUI shows.
* The full register of cross-domain boundaries and pinned gaps — each with
  its runtime warning, measured allowance and the sweep that re-measures it
  on every push — is in [`docs/roadmap.md`](docs/roadmap.md);
  `pllsim.validation.compare_domains` is the comparator everything shares.
