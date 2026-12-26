# Compiled kernels: the time-domain loops with and without numba

Current truth about how the six engines' per-cycle loops run, established
2026-09-10 (health-check plan item 21, P4).  Supersedes the "pure Python
per-cycle for loop" statement in the 2026-09-08 health check.

## What it is

- Every engine's loop and every block's per-cycle arithmetic is a *kernel*:
  a module-level function of scalars and arrays, decorated with
  `core.jit.kernel`.  With `pip install -e .[fast]` (numba) the decorator
  compiles it on first use and caches the machine code next to the module;
  without numba it returns the function unchanged.  `PLLSIM_JIT=0` forces
  the interpreted path.  `core.jit.backend()` says which one is running.
- Block objects (`LoopFilter`, `ChargePump`, `DTC`, `SamplingPD`, `TDC`,
  `BBPD`, the modulators, the calibrators, the FLL/FTL, the lock detector)
  are the *object view* of the same kernels: their methods pack state into
  the arrays the kernels take and unpack it after.  `arch/base.py` has one
  `*_kernel_args()` helper per block kind, so the engines spell the
  hand-off identically and mypy can count the arguments.
- Random draws: each kernel takes a standard-normal pool drawn before the
  loop and consumes it through a cursor in the order the block objects used
  to draw.  numpy's Generator gives the same stream one sample at a time or
  all at once (verified), so the realizations did not change.

## Measured (40k cycles, seed 1, this container, 2026-09-10)

| run | Python | numba | speed-up |
|---|---|---|---|
| cppll_19p2m_4p8g | 0.39 s | 0.032 s | 12x |
| cppll_frac_38p4m_6g | 0.83 s | 0.039 s | 21x |
| sspll_frac_19p2m_4p806g | 0.73 s | 0.036 s | 21x |
| spll_frac_52m_6p253g | 1.42 s | 0.035 s | 40x |
| adpll_100m_10p05g (tdc) | 0.16 s | 0.023 s | 7x |
| adpll_bb_100m_10p05g | 0.41 s | 0.034 s | 12x |
| ilcm_250m_12g | 0.19 s | 0.049 s | 4x |
| mdll_150m_2p4g | 0.16 s | 0.038 s | 4x |
| cppll_19p2m_4p8g, fine_oversample=64 | 122 s | 2.5 s | 49x |
| sspll_19p2m_4p8g, fine_oversample=64 | 52 s | 1.0 s | 53x |

Re-measured 2026-12-22, after the analog kernels began integrating the
control voltage (issue #96) -- same script, same container class, best of
2-3.  The table above is left as the record of that date:

| run | Python | numba | speed-up |
|---|---|---|---|
| cppll_19p2m_4p8g | 0.71 s | 0.033 s | 21x |
| cppll_frac_38p4m_6g | 0.73 s | 0.039 s | 19x |
| sspll_frac_19p2m_4p806g | 0.68 s | 0.040 s | 17x |
| spll_frac_52m_6p253g | 1.54 s | 0.047 s | 33x |
| adpll_100m_10p05g (tdc) | 0.14 s | 0.023 s | 6x |
| adpll_bb_100m_10p05g | 0.38 s | 0.025 s | 15x |
| ilcm_250m_12g | 0.22 s | 0.058 s | 4x |
| mdll_150m_2p4g | 0.17 s | 0.056 s | 3x |
| cppll_19p2m_4p8g, fine_oversample=64 | 215 s | 2.8 s | 78x |
| sspll_19p2m_4p8g, fine_oversample=64 | 124 s | 1.9 s | 66x |

Not all of the movement is #96: the CPPLL's interpreted 0.39 -> 0.71 s is
mostly what three months of kernel work added (main on the same day:
11.9 us/cycle at 100k, the tree 12.5).  What #96 itself costs, per cycle
at 100k, main -> tree: interpreted 11.9 -> 12.5 (CPPLL), 11.3 -> 11.8
(SSPLL), 23.5 -> 34.3 (SPLL), fine x8 about 1.6x; compiled 2.1-3.0 us.
The interpreted main CI job did not get longer: 69.7 CPU-min on main, 66.5
on the tree, same container, same day.

The floor at ~25-50 ms is the noise synthesis and the FFT post-processing,
which is why the loops that were already cheap (ILCM, MDLL, TDC-ADPLL)
gain least.  First call in a fresh process pays the compile (2-8 s per
kernel, then cached under `__pycache__`).

## Decisions

- **numba, not Cython, for the host.**  The plan suggested reusing the
  Android Cython flow.  Cython on the untyped object code gives ~1.5-2x;
  the 10-50x needs typed kernels, which in Cython means either a second
  implementation or Cython's pure-Python-mode annotations plus a C compiler
  on every user's machine and a per-platform wheel matrix.  numba is one
  pip install, and the interpreted twin *is the same function*
  (`jit.pure(f)`), so there is nothing to keep in step.  The phone keeps
  Cython (source protection) and runs the kernels interpreted.
- **Bit-identity between the two paths is a test**, not a hope:
  `tests/test_kernels.py` runs every preset both ways (subprocess with
  `PLLSIM_JIT=0`) and requires every record and calibration trace equal to
  the last bit.  Rules a kernel has to follow are in the `core/jit.py`
  docstring; each was found by breaking it (below).
- **Old-vs-new** (goldens of the 0.9.4 loops, 18 presets x 7-11 option
  combinations, 3000 cycles, seed 1; scratch only, not committed): ILCM,
  MDLL, both ADPLL modes bit-identical; CPPLL, SSPLL, SPLL at the 1e-16 to
  1e-9 relative level (the loop filter's `ad @ x` went from BLAS, whose FMA
  differs from an explicit sum in ~half of all 2x2 products, to an explicit
  sum; the SPLL's per-cycle eigen path likewise).  Jitter figures move by
  < 1e-8 relative; nothing in README/docs changed digit.  One deliberate
  realization change: the BBPD metastability coin flip is now the sign of
  the next pool draw instead of a uniform, so runs with
  `bb_meta_window_s > 0` differ from 0.9.4 after their first metastable
  cycle (statistically the same detector; `_extra/adpll_bb_meta` golden:
  6481 -> 6480 fs).

## Pitfalls (each cost a red test)

- `np.exp(scalar)`, `x ** 2`, `x ** 0.5` lower differently in numba (849,
  20, 17 of 20 000 draws differ); `math.exp`, `x * x`, `math.sqrt` do not.
  `np.sin` on a Python float is libm and matches.
- Matrix-vector products go through BLAS; write the 2x2/3x3 loops out.
- **numpy scalars in the interpreted path**: indexing a complex128 array
  yields `np.complex128`, whose division multiplies by a reciprocal where
  CPython and numba divide.  One bit apart at cycle 2195 of 3000 on
  `spll_frac_52m_6p253g`, found only by logging every `lf_pulse` call of
  the interpreted run and replaying it through the compiled kernel.
  `loopfilter.cdiv` spells the division out in real arithmetic.  Float ops
  on numpy scalars are IEEE-identical; complex division is the exception.
- `math.floor`/`round` return ints in a kernel; keep the quantizer outputs
  float (`float(math.floor(x))`) so the types stay what `np.floor` gave.
- A loop variable named `s` shadowed the complex accumulator `s` in
  `lf_drive_fine` -- numba unified the types and ran; mypy caught it.
- mypy counts every argument after a star-argument of *unknown* length as
  one too many; the engines' `cfg` is typed `Any` on the base class, so
  `*c.osc.law_params()` was unknown.  `osc_law_args()` gives it a fixed
  length, and the kernel calls take one `args: tuple[Any, ...]`.
- `KdcoCal` averaged its estimates with `np.mean` (pairwise summation above
  8 elements); the kernel sums serially.  Identical for the default 4
  rounds; a `rounds > 8` run would differ at the ULP.
- `LUTCal`'s projection used `w @ lut`; now a serial sum.  ULP-level on the
  one LUT test, inside its 20 % margin.
- **`abs()` on a complex breaks the Android build, and `--host` will not
  tell you.**  Cython lowers it to `cabs()` and includes `<complex.h>` only
  where `_Complex_I` is already defined -- glibc's headers do that
  transitively, bionic's do not, so the *identical* generated C compiled
  green on the host and failed the NDK cross build with "call to undeclared
  library function 'cabs'".  The APK's interpreted half had already built
  and uploaded when the compiled half died.  Fixed three ways: the kernels
  use `loopfilter.cmag` (an explicit `sqrt(re*re + im*im)`, which all three
  lowerings agree on -- `abs(complex)` is libm `hypot` while `math.hypot`
  is CPython's correctly-rounded one, and those differ in 48 of 100 000
  draws); the cross compile passes `-include complex.h`; and `compile_c`
  now sets `-Werror=implicit-function-declaration` like the NDK does.  That
  last flag does **not** reproduce this case on the host (measured: the
  build still passes), so do not treat `--host` as a full proxy.
- **Coverage cannot see inside a compiled kernel.**  Installing the `[fast]`
  extra in the coverage job dropped the reported total from 92.4 % to
  84.0 % and failed the 88 % floor while all 887 tests passed: numba never
  executes the Python lines, so `loopfilter` read 54 %, `lms` 54 %,
  `deltasigma` 59 %.  CI now runs 3.11 interpreted with the floor and 3.12
  compiled without it; `tests/test_kernels.py` drives both paths in its own
  subprocesses either way, so nothing is lost.
- **The mypy gate needs numba AND mypy 2.x in the same environment.**  The
  container ships mypy 1.19, where rebinding an imported `njit` to None is
  accepted; CI installs 2.3.1, where it is "None into an overloaded
  function".  The scratch `venv_ci` had 2.3.1 but no numba (no pip in it),
  so it inferred Any and passed too -- three environments, three answers,
  and only CI's was the gate.  Build one venv with `mypy==2.3.1` plus the
  `[fast]` extra and run the old code through it first: `_load_njit()`
  returns rather than rebinds precisely because that pattern goes red there
  and green here.
- **numba's on-disk cache is keyed to the kernel's own file.**  A kernel
  that calls another kernel in a different module (`cppll_kernel` ->
  `loopfilter.lf_drive_fine`) keeps the callee it was compiled with when
  only the callee's file changes: the cached machine code runs the old
  arithmetic while the interpreted path runs the new, and the
  bit-identity test fails for a reason that is not in either source.  Clear
  with `find src -name "*.nbi" -o -name "*.nbc" | xargs rm -f` after
  editing `blocks/loopfilter.py` or anything else a kernel calls.  Local
  only -- CI compiles from a clean checkout.  Not fixed: a cache directory
  keyed to a hash of the package source would be.
- **numpy divides complex scalars by multiplying with a reciprocal**, which
  is not bit-identical to CPython's or numba's division.  Complex division
  in kernel code goes through `cdiv`; a series term is `* (1.0 / k)`.


## Correction (2026-12-23): the interpreted CI leg did get longer

The line above -- "The interpreted main CI job did not get longer: 69.7
CPU-min on main, 66.5 on the tree" -- was true of what it measured and
wrong as a statement about CI.  It was a local run without coverage, and
it averaged a main path that got cheaper with a fine path that got 1.47x
dearer (1000 cycles x 256 sub-steps, interpreted: 11.1 s before #96, 16.3 s
after; `lf_drive_fine` now carries the period mean).  The fine-record tests
are the leg's long tail, and CI adds coverage tracing on top:

| run | pytest step of `test (3.11)` |
|---|---|
| run 325, before #96 (from the comment in ci.yml) | 31:39 |
| PR #99 head | 39:07, passed |
| main at 8eade94 (#99 merged), twice | cancelled at the 45-min limit |
| PR #100 head | cancelled at the 45-min limit (94 % at 29 min) |
| PR #101 head (this fix) | **27:33**, passed: 1511, coverage 93.05 % |

So main's `test (3.11)` was red from the #99 merge until this was fixed,
and #100 was merged on the owner's word with that leg cancelled (the other
three green; the same selection passed locally, 1520).

**What was done** (owner's choice of four): a marker, `fine_heavy`, on the
seventeen heaviest fine-record items (eleven functions).  Only the
interpreted + coverage leg deselects it; 3.12 runs them compiled and the
3.10 floor runs them interpreted without coverage.
`tests/test_ci_selection.py` reads the workflow and pins both the set of
marked functions and the one job that leaves them out.

Measured locally, the leg as CI runs it (PLLSIM_JIT=0, `--cov`, -n 4) with
twenty items deselected: 1504 passed, 18:00, 68.0 CPU-min, coverage 92.92 %
(last green CI run: 93.29 %, floor 88).  Per file against that CI run, what
went uncounted was appbridge 5 lines (the body of `spur_spectrum`),
`guiqt/page_analysis` 12, `guiqt/page_workbench` 7 and `arch/spll.py` 12 --
the SPLL kernel's fine branch.  That last one is engine code, so the test
that reaches it (`test_fine_record_carries_it_too`, 3 items, 178 s in one
interpreted process with coverage) was taken back out of the marker:
seventeen, not twenty.

On CI (PR #101, 87a7ca2): `test (3.11)` 29:03 in all, 27:33 of pytest,
1511 passed (the 1507 selected here plus the four Qt title tests that only
fail in this container), coverage 93.05 %; 3.12 ran the full 1528 in 13:10
and the 3.10 floor 1527 + 1 skipped in 17:51.

## Addition (2026-12-23, later): the floor leaves them out too

"The 3.10 floor runs them interpreted without coverage" stopped being true
the same day.  The floor has no tracer but it is interpreted, and its
pytest step, on one unchanged selection, read:

| run | `test-minimum` |
|---|---|
| PR #101 head | 17:51 |
| main at 32291c2 | about 23 min (job) |
| PR #102 head | **33:45** (job 34:40) |
| main at a32ddd4, two runs | job 35:02 and 25:51 |

against a limit of 40.  In the 33:45 run every tenth of the suite was
1.5-2x slower than in the 17:51 one -- the runner, not a test (#102 added
66 fit tests that take seconds).  Nothing failed; one slower runner would
have cancelled it the way `test (3.11)` was.

Owner's choice of two (deselect, or raise the limit to 50-60): deselect.
`fine_heavy` now runs on the compiled leg (3.12) **only**.  What that
leaves standing between the two kernel paths is `tests/test_kernels.py` --
every preset, per-edge and at `fine_oversample` 8, one subprocess per
path, bit for bit -- and the lighter fine-record tests, which both
interpreted jobs keep.  What no interpreted
job runs any more is the 24 lines listed above (the body of the bridge's
`spur_spectrum`, two Qt pages); on the floor that also means those lines
are not run against the oldest numpy/scipy/matplotlib.

`tests/test_ci_selection.py` now pins three things instead of two: the
marked set, the two jobs that leave it out, and that exactly one job still
runs it.  The last is the one that matters -- a marker on all three legs
is seventeen tests that run nowhere under four green checks.

Pitfall (contains: pitfall): **which job proves the two paths equal is
decided by whether numba is installed, not by the job's PLLSIM_JIT.**
`test_every_preset_runs_bit_identical_compiled_and_interpreted` starts one
subprocess with PLLSIM_JIT=1 and one with 0, whatever the job's own
setting; so it compares compiled with interpreted on both matrix legs
(3.11 and 3.12 install `[fast]`) and is a determinism check on the floor
(no numba).  The workflow comment was written wrong twice before the test
was read: first "both interpreted jobs keep the bit-identity tests", then
"proved on 3.12 and nowhere else".  Neither was what the file does.

Not done: making `lf_drive_fine` cheaper interpreted.  It evaluates every
sub-step in closed form (two complex expm1 per segment per mode); sharing
the boundary exponentials between adjacent segments is bit-identical but
saves well under the 1.5x that was lost.

Pitfall (contains: pitfall): **a total hides a tail.**  "CPU-minutes did
not rise" was measured over 1400 tests; the job's length is set by its
slowest dozen, on a different machine, under a tracer the local run did not
have.  When a change makes one path dearer, time the tests that live on
that path, and read the CI step's own duration before and after -- it is in
the check-run timestamps.

## Addition (2026-12-26): a kernel pays for each array it is handed

Measured on `lf_drive_once` (called once a reference period by the CPPLL
kernel): thirteen one-dimensional array arguments, 143 ns a call;
`inline='always'`, 126 ns; the same numbers in one flat array read at
literal offsets, 40 ns.  The impulse step it replaced (`lf_impulse` plus
the mean) is 51 ns.  Per-mode constants of the loop filter therefore
travel as one packed table (`loopfilter.MODE_FIELDS`, `MODE_N` numbers per
mode), built by `LoopFilter.modal()`.  In the interpreted path the same
kernel wants `float()` on every array read: numpy scalar arithmetic is
about three times a Python float's.  -> `cairn/cross-domain.md`, "The
charge pump takes its waveform at the reference rate".

