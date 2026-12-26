"""Passive loop-filter state-space model with exact discrete-time updates.

Topologies (charge-pump drives node 1, vctrl taken at node 1):
  2nd order:  C2 from node1 to gnd, series (R2 + C1) from node1 to gnd
  3rd order:  2nd order + series R3 to node2 with C3 to gnd (vctrl at node2)

States are capacitor voltages.  Four exact steps over one period T:

* update_impulse -- the charge dq arrives at the start of the step:
  x(t+T) = e^{AT} (x(t) + b dq), an instantaneous jump distributed by the
  input vector and then free evolution;
* update_pulse   -- a constant current for t_on from the start of the step,
  then free evolution, at whatever width the pulse has;
* drive_fine     -- a piecewise-constant current, sampled inside the step;
* pulse_step     -- a pulse whose start and width are the same every period,
  only its charge changing: the step is then linear in (state, charge) with
  constant coefficients, built once and applied by lf_fixed_pulse at the
  cost of the impulse.  This is what a sampling loop's gm pulse is.

None of them decides for the caller that a pulse is narrow enough to be an
impulse.  update_pulse did, below 2 % of the step, until 2026-12; which of
the two a loop takes near lock is now written where the loop is
(arch/cppll.py takes the impulse and says why; the sampling loops take the
pulse).

The per-cycle updates are kernels (core.jit) over the state vector and
the precomputed matrices, shared with the analog engines' compiled loops.
They are written element by element on purpose: ``ad @ x`` goes to BLAS,
whose fused multiply-add differs from the explicit sum in the last bit for
about half of all 2x2 products, and the compiled and interpreted paths have
to agree bit for bit.
"""
from __future__ import annotations

import cmath
import math
from dataclasses import dataclass

import numpy as np
from scipy.linalg import expm
from scipy.signal import lfilter

from ..core.freqresp import FreqResponse
from ..core.jit import kernel
from ..core.noise import KB, NoisePath, ResistorNoise

RESISTOR_STREAM = 0x4C46
"""Second word of the seed the resistors' draws come from: their own stream,
so a run's other draws are the ones it made before the resistors were in it."""


@dataclass
class FilterDesign:
    """Component values; c3/r3 = 0 disables the third pole."""
    c1: float
    r2: float
    c2: float
    r3: float = 0.0
    c3: float = 0.0

    def __post_init__(self):
        if not self.c1 > 0 or not self.c2 > 0:
            raise ValueError(f"FilterDesign c1 and c2 must be positive, got c1={self.c1}, c2={self.c2}")
        if self.r2 < 0:
            raise ValueError(f"FilterDesign r2 cannot be negative, got {self.r2}")
        if (self.r3 > 0) != (self.c3 > 0) or self.r3 < 0 or self.c3 < 0:
            # order() reads "third pole present" as both positive; one of the
            # two set is a filter that reads as third-order and is not
            raise ValueError("FilterDesign r3 and c3 must both be positive (a "
                             f"third pole) or both zero, got r3={self.r3}, c3={self.c3}")

    @property
    def order(self) -> int:
        return 3 if (self.c3 > 0 and self.r3 > 0) else 2


@kernel
def cdiv(a: complex, b: complex) -> complex:
    """a / b in real arithmetic, CPython's algorithm (_Py_c_quot).

    Written out because the interpreted path reads the eigenvalues out of a
    numpy array, and numpy's complex division multiplies by a reciprocal
    where CPython and numba divide: one bit apart once in a few thousand
    cycles, which is enough to fail the bit-identity test.  Float ops on
    numpy scalars are IEEE-identical; complex division is the exception.
    """
    ar, ai, br, bi = a.real, a.imag, b.real, b.imag
    if abs(br) >= abs(bi):
        if br == 0.0:
            return complex(math.nan, math.nan)
        ratio = bi / br
        denom = br + bi * ratio
        return complex((ar + ai * ratio) / denom, (ai - ar * ratio) / denom)
    ratio = br / bi
    denom = br * ratio + bi
    return complex((ar * ratio + ai) / denom, (ai * ratio - ar) / denom)


@kernel
def cmag(z: complex) -> float:
    """|z| in real arithmetic, for a branch threshold.

    Not `abs(z)`: Cython lowers that to `cabs()`, and the NDK's clang -- unlike
    the host compiler, which only warns -- rejects the implicit declaration,
    so the Android APK's compiled half failed to build while everything else
    was green.  A plain sqrt is also the one form all three lowerings
    (CPython, numba, Cython) agree on: CPython's `abs(complex)` is libm
    `hypot`, `math.hypot` is CPython's own correctly-rounded version, and
    they differ in 48 of 100 000 draws.

    Only ever compared against a threshold here, so the last bit does not
    reach a result; the two branches it selects agree to 1e-16 where they
    meet (test_seg_integral_branches_agree_where_they_meet).  It would
    overflow above |z| ~ 1e154, which a passive RC filter's eigenvalues
    cannot reach.
    """
    return math.sqrt(z.real * z.real + z.imag * z.imag)


@kernel
def cexpm1(z: complex) -> complex:
    """expm1 of a complex number, computed the way numpy computes it."""
    s = math.sin(z.imag / 2.0)
    return complex(math.expm1(z.real) * math.cos(z.imag) - 2.0 * s * s,
                   math.exp(z.real) * math.sin(z.imag))


@kernel
def cphi1(z: complex) -> complex:
    """(e^z - 1) / z, the integral of e^{zs} over [0, 1].

    The integrator mode sits at z = 0, where the quotient is 0/0; expm1
    carries every other argument without cancellation.
    """
    if cmag(z) < 1e-8:
        return 1.0 + 0.5 * z + cdiv(z * z, complex(6.0, 0.0))
    return cdiv(cexpm1(z), z)


@kernel
def cphi2(z: complex) -> complex:
    """(e^z - 1 - z) / z^2, the integral of (1 - s) e^{zs} over [0, 1].

    What the *time integral* of a driven mode needs.  Below |z| = 0.5 the
    numerator is mostly cancellation (at 1e-4 it keeps eight digits of
    sixteen), so the series is used there: twenty terms leave 0.5^20/22!,
    far under one ulp.

    The series multiplies by 1/k rather than dividing by k: the interpreted
    path hands this a numpy complex scalar, and numpy's complex division is
    the one operation that is not bit-identical to CPython's and numba's
    (see cdiv).
    """
    if cmag(z) < 0.5:
        term = complex(0.5, 0.0)
        acc = term
        for k in range(3, 23):
            term = term * z * (1.0 / k)
            nxt = acc + term
            if nxt == acc:              # the integrator mode stops at once
                break
            acc = nxt
        return acc
    return cdiv(cexpm1(z) - z, z * z)


@kernel
def lf_impulse(x: np.ndarray, ad: np.ndarray, b: np.ndarray, dq: float,
               tmp: np.ndarray) -> None:
    """One tstep with the CP charge dq applied as an impulse at the start.

    Impulse response: state jump x += b * dq (b in 1/C units), then free
    evolution over tstep.  Valid when the CP on-time << tstep.  ``tmp`` is
    left holding the state just after the jump, which is what the step's
    mean output is a fixed row of (LoopFilter.cm).
    """
    n = x.shape[0]
    for i in range(n):
        tmp[i] = x[i] + b[i] * dq
    for i in range(n):
        s = 0.0
        for j in range(n):
            s += ad[i, j] * tmp[j]
        x[i] = s


@kernel
def lf_fixed_pulse(x: np.ndarray, pa: np.ndarray, pb: np.ndarray, pc: np.ndarray,
                   pm: float, dq: float, tmp: np.ndarray) -> float:
    """One tstep with the charge dq arriving as a pulse whose start and width
    were fixed when ``pa, pb, pc, pm`` were built (LoopFilter.pulse_step).
    Returns the control voltage's MEAN over the step.

    The filter is linear and the pulse's shape does not change from one
    period to the next, so the whole step is

        x(t+T) = pa x(t) + pb dq        mean = pc . x(t) + pm dq

    with nothing left to evaluate per period: no exponential, no complex
    arithmetic.  It is the step lf_pulse takes (start 0) and the one
    lf_drive_fine takes for a wait and a pulse, read once, to one unit in
    the last place of the state; tests/test_fixed_pulse.py holds it to both
    and to an integration that shares no code with either.
    """
    n = x.shape[0]
    mean = pm * dq
    for i in range(n):
        mean += pc[i] * x[i]
        s = pb[i] * dq
        for j in range(n):
            s += pa[i, j] * x[j]
        tmp[i] = s
    for i in range(n):
        x[i] = tmp[i]
    return mean


@kernel
def lf_pulse(x: np.ndarray, w: np.ndarray, v: np.ndarray, vinv: np.ndarray,
             vinv_b: np.ndarray, i_cp: float, t_on: float, tstep: float,
             xe: np.ndarray) -> float:
    """One tstep with constant current i_cp for t_on, then free evolution.
    Returns the control voltage's MEAN over the step.

    The mean is what an oscillator integrates: its phase advances by
    2 pi Kvco times the time integral of the control voltage, not by the
    value the step happens to end on.  It comes out of the same exact
    discretisation, per eigenvalue, in closed form below.

    For a mode with eigenvalue w, x' = w x + b i integrates to
    int x dt = (x(T) - x(0) - b Q) / w with Q the charge delivered: the
    integral comes free with the state.  That quotient is all cancellation
    when |w| T is small -- and 0/0 for the integrator -- so slow modes take
    the phi-functions instead.

    A is singular (the type-II integrator pole: total charge is conserved
    with zero input); the input integral is evaluated per eigenvalue with
    the d->0 limit handled explicitly.

    Every width takes this path.  A pulse under 2 % of the step used to be
    handed to lf_impulse -- its charge at t = 0, which is the pulse to
    O(t_on / tau) and no better: 2e-4 to 1e-3 of a pull-in transient on the
    stock sampling loops, and a jump in the run at the width where the
    branch switched.

    What is left is (e^{wt} - 1) / w, which gives up to cancellation the
    digits that |wt| is short of 1.  Against 50-digit arithmetic on the four
    test filters, per volt the pulse moves the output: 3e-15 V at a width
    of 1e-2 of the step, 5e-14 at 1e-4, 7e-11 at 1e-6, and a worst of
    1.3e-9 just above the |wt| = 1e-8 switch to the series (widths of 1e-8
    to 1e-7 of the step); exact again below it.  (This said "5e-14 at
    every width" until the widths between 1e-9 and 1e-6 were measured: the
    worst sits in the gap the first grid skipped.)  No stock pulse is
    narrower than 2.9e-3 of its period, and the sampling loops no longer
    come through here at all: LoopFilter.pulse_step uses phi1, which has
    no such loss -- 1e-15 V at every one of those widths.
    """
    t_on = min(abs(t_on), tstep)
    n = x.shape[0]
    # e^{A t_on} and gamma = int_0^t e^{As} ds b via the eigenbasis;
    # (e^{wt}-1)/w cancels catastrophically for the near-zero (type-II)
    # eigenvalue, so use the Taylor branch there
    rest = tstep - t_on
    mean = 0j
    for k in range(n):
        wk = complex(w[k])      # see lf_drive_fine
        wt = wk * t_on
        ew = cmath.exp(wt)
        if cmag(wt) < 1e-8:
            g = t_on * (1.0 + wt / 2.0 + cdiv(wt * wt, complex(6.0, 0.0)))
        else:
            g = cdiv(ew - 1.0, wk)
        s = 0j
        for j in range(n):
            s += complex(vinv[k, j]) * x[j]
        drive = complex(vinv_b[k]) * i_cp
        val = ew * s + g * drive
        slow = cmag(wk) * tstep < 0.5
        integ = 0j
        if slow:
            # the free response and the driven one over the pulse, then
            # what the pulse left decaying
            integ = s * t_on * cphi1(wt) + drive * t_on * t_on * cphi2(wt)
        if rest > 0:
            wr = wk * rest
            if slow:
                integ += val * rest * cphi1(wr)
            val = cmath.exp(wr) * val
        if not slow:
            integ = cdiv(val - s - drive * t_on, wk)
        xe[k] = val
        mean += complex(v[n - 1, k]) * integ
    for i in range(n):
        s = 0j
        for j in range(n):
            s += v[i, j] * xe[j]
        x[i] = s.real
    return mean.real / tstep


@kernel
def seg_integral(t: float, a: float, b: float, wk: complex, tstep: float) -> complex:
    """(e^{w(t-a)+} - e^{w(t-b)+}) / w for one eigenvalue.

    The convolution of e^{At} with a unit current over [a, b], written so
    that both exponents are of *clipped elapsed* time and therefore never
    positive: the algebraically equivalent e^{wt}(e^{-wa} - e^{-wb})/w
    overflows for a fast pole, since e^{-w*tstep} is the reciprocal of a
    number the stable dynamics have already made tiny.  Clipping at zero
    also makes the term vanish identically before the segment starts.

    The type-II integrator sits exactly at w = 0, where the expression is
    0/0; that branch is the elapsed duration itself, plus one correction
    term for the case where |w*t| is merely small rather than zero.  One
    term is enough and the next would be unreachable: at the 1e-8 switch
    point the linear correction is already only ~6e-9 of the answer, so
    the quadratic one lands at ~1e-17 -- under the double-precision floor,
    where no test could tell it from nothing.
    """
    p = max(t - a, 0.0)
    q = max(t - b, 0.0)
    if cmag(wk) * tstep < 1e-8:
        return (p - q) + 0.5 * wk * (p * p - q * q)
    # expm1 rather than exp: for a slow pole the two exponentials are both
    # near 1 and their difference is all cancellation
    return cdiv(cexpm1(wk * p) - cexpm1(wk * q), wk)


@kernel
def lf_drive_fine(x: np.ndarray, w: np.ndarray, v: np.ndarray, vinv: np.ndarray,
                  vinv_b: np.ndarray, tstep: float, seg_amp: np.ndarray,
                  seg_dur: np.ndarray, n_seg: int, m: int, i_bias: float,
                  dq_impulse: float, out: np.ndarray, vm: np.ndarray,
                  xe0: np.ndarray, xe: np.ndarray) -> None:
    """One tstep driven by a piecewise-constant current, sampled m times.

    ``seg_amp``/``seg_dur`` hold ``n_seg`` (amplitude [A], duration [s])
    segments applied back to back from the start of the step; ``i_bias``
    (leakage) flows for the whole step and ``dq_impulse`` (noise charge)
    lands at t=0.  Samples are written to ``out`` (length m) at the END of
    each of the m equal sub-intervals, so the last one is the state the
    step leaves behind.  ``vm`` (length m) gets the MEAN of the output over
    each sub-interval -- the quantity an oscillator integrates; its own
    mean is the whole step's, whatever m is.

    Sampling inside the step is what makes the reference spur visible: the
    control node's ripple lives entirely within one reference period, so a
    record taken once per reference edge sees one point on it and reports no
    ripple at all.  The segments matter for the same reason -- see
    ChargePump.segments.

    Evaluated in closed form at all m sample times rather than by stepping.
    The system is LTI and diagonal in the eigenbasis, so each segment's
    contribution at time t is a difference of two exponentials of *elapsed*
    time -- see seg_integral.
    """
    # clip the drive to one step and build sub-interval boundaries
    amp2 = np.empty(n_seg + 1)
    dur2 = np.empty(n_seg + 1)
    used = 0.0
    ns = 0
    for sg in range(n_seg):
        dur = min(max(seg_dur[sg], 0.0), tstep - used)
        if dur <= 0.0:
            break
        amp2[ns] = seg_amp[sg] + i_bias
        dur2[ns] = dur
        ns += 1
        used += dur
    if used < tstep:
        amp2[ns] = i_bias
        dur2[ns] = tstep - used
        ns += 1
    n = x.shape[0]
    for k in range(n):
        s = 0j
        for j in range(n):
            s += vinv[k, j] * x[j]
        xe0[k] = s + vinv_b[k] * dq_impulse
    theta_prev = 0.0
    for si in range(m):
        t = tstep * (si + 1) / m
        # charge delivered up to t (the impulse is already in xe0)
        qsum = 0.0
        start = 0.0
        for sg in range(ns):
            qsum += amp2[sg] * min(max(t - start, 0.0), dur2[sg])
            start += dur2[sg]
        theta = 0j              # time integral of the output from 0 to t
        for k in range(n):
            # plain complex, not numpy scalars: the same arithmetic (only
            # division differs, and that goes through cdiv) at a third of
            # the interpreter's cost; a no-op when compiled
            wk = complex(w[k])
            x0 = complex(xe0[k])
            bk = complex(vinv_b[k])
            acc = 0j
            start = 0.0
            for sg in range(ns):
                a = amp2[sg]
                if a != 0.0:
                    acc += a * seg_integral(t, start, start + dur2[sg], wk, tstep)
                start += dur2[sg]
            xk = cmath.exp(t * wk) * x0 + bk * acc
            xe[k] = xk
            z = wk * t
            if cmag(z) >= 0.5:
                # x' = w x + b i, so the integral comes with the state
                th = cdiv(xk - x0 - bk * qsum, wk)
            else:
                # ... except where that quotient is all cancellation.  Each
                # segment contributes F(t - its start) - F(t - its end) with
                # F(u) = u^2 phi2(w u), and one segment's end is the next
                # one's start, so the sum telescopes onto the steps in the
                # current
                iacc = 0j
                start = 0.0
                a_prev = 0.0
                for sg in range(ns):
                    p = t - start
                    if p <= 0.0:
                        break
                    a = amp2[sg]
                    if a != a_prev:
                        iacc += (a - a_prev) * (p * p * cphi2(wk * p))
                    a_prev = a
                    start += dur2[sg]
                th = x0 * t * cphi1(z) + bk * iacc
            theta += complex(v[n - 1, k]) * th
        s = 0j
        for j in range(n):
            s += v[n - 1, j] * xe[j]
        out[si] = s.real
        vm[si] = (theta.real - theta_prev) * m / tstep
        theta_prev = theta.real
    for i in range(n):
        s = 0j
        for j in range(n):
            s += v[i, j] * xe[j]
        x[i] = s.real


@kernel
def late_integral(lam: float, ewt: float, u: float, tstep: float) -> float:
    """e^{lam T} F(u) for one real mode, F(u) = u^2 phi2(-lam u) being the
    integral of (u - s) e^{-lam s} over [0, u]: what a unit step in the
    current at time u, instead of at 0, takes off the mode's integral over
    the period (lf_drive_once).

    Three ranges of z = -lam u, each for a reason.  In lock z is a few
    thousandths at most and six terms are all of it (the seventh is under
    1e-19 of the first).  Below 0.5 the closed form is mostly cancellation
    and the series is used, as in cphi2.  Above, expm1(z) - z -- until z is
    large enough that e^{lam T} and e^z could not be multiplied (a fast pole
    makes the first tiny and the second its reciprocal's size), where the
    product is taken as e^{lam (T - u)} and the other two terms no longer
    matter.  That last form is not used lower down because there it is a
    difference of two separately rounded exponentials: measured at z = 0.51
    it was |lam T| times less accurate (2e-14 for |lam T| = 20, 8e-14 for
    260) where this is 2e-15.
    """
    z = -lam * u
    if -4e-3 < z < 4e-3:
        return ewt * u * u * (0.5 + z * (1.0 / 6.0 + z * (1.0 / 24.0 + z * (
            1.0 / 120.0 + z * (1.0 / 720.0 + z * (1.0 / 5040.0))))))
    if abs(z) < 0.5:
        term = 0.5
        acc = 0.5
        for k in range(3, 23):
            term = term * z * (1.0 / k)
            nxt = acc + term
            if nxt == acc:
                break
            acc = nxt
        return ewt * u * u * acc
    if z < 30.0:
        return ewt * (math.expm1(z) - z) / (lam * lam)
    return (math.exp(lam * (tstep - u)) - ewt * (1.0 + z)) / (lam * lam)


@kernel
def lf_to_modes(x: np.ndarray, vri: np.ndarray, y: np.ndarray) -> None:
    """The state in the real mode coordinates lf_drive_once works in."""
    n = x.shape[0]
    for k in range(n):
        s = 0.0
        for j in range(n):
            s += vri[k, j] * x[j]
        y[k] = s


@kernel
def lf_from_modes(y: np.ndarray, vr: np.ndarray, x: np.ndarray) -> None:
    """And back: the capacitor voltages a mode-coordinate state stands for."""
    n = x.shape[0]
    for i in range(n):
        s = 0.0
        for k in range(n):
            s += vr[i, k] * y[k]
        x[i] = s


# What lf_drive_once keeps per mode, in the order it is packed (one flat
# array, MODE_N numbers per mode; the kernel indexes it by these positions).
MODE_FIELDS = ("beta", "ewt", "bl", "lam", "jt", "cmy", "smy", "vrow", "fa", "fb", "fe")
MODE_N = len(MODE_FIELDS)


@kernel
def lf_drive_once(y: np.ndarray, mc: np.ndarray, tstep: float, a1: float, d1: float,
                  a2: float, d2: float, i_bias: float, dq_impulse: float,
                  h_fix: float) -> tuple[float, float]:
    """One tstep driven by a current of at most two segments, read once.
    Returns (the mean of the output over the step, the output it ends on);
    the state is ``y``, in mode coordinates (lf_to_modes / lf_from_modes),
    and is left where the step ends.

    The same step as lf_drive_fine with m = 1: ``a1`` for ``d1`` from the
    start, then ``a2`` for ``d2``, clipped to the step the same way (and an
    empty first segment drops the second, as it does there), ``i_bias``
    throughout and ``dq_impulse`` at t = 0.  It costs what the impulse step
    cost, a seventeenth of that kernel in interpreted mode, which is what
    lets a reference-rate engine afford the pump's own waveform every
    period.

    How.  Put ALL the charge at the start of the step.  What is left is that
    the charge actually arrived later, and for one mode with eigenvalue lam
    that is a single number,

        J = sum over the segments of  a (F(start) - F(end)),

    F being late_integral's.  The mode ends the period lam e^{lam T} J above
    the all-at-the-start answer and its integral over the period e^{lam T} J
    above.  (One pulse of height a and width h from the start:
    J = -a h^2 phi2(-lam h), and 1 - lam h phi2(-lam h) = phi1(-lam h) turns
    the impulse into the pulse.)  For the integrator, lam = 0, the state
    correction vanishes -- charge is charge whenever it arrives -- and J is
    minus the charge times its mean arrival time.

    Real modes, and the state kept in them.  A passive RC ladder is similar
    to a symmetric matrix, so its modes are real and LoopFilter builds them
    from that symmetric form.  In those coordinates a step is a handful of
    multiplications per mode where the capacitor voltages need a matrix
    product each way; an engine converts once before its loop and once
    after.

    ``mc`` is LoopFilter.modal's: MODE_N numbers per mode, in MODE_FIELDS
    order --

        0 beta  what a unit charge does to the mode
        1 ewt   e^{lam T}
        2 bl    beta lam
        3 lam
        4 jt    the bias's J, per amp
        5 cmy   what the mode contributes to the mean output
        6 smy   what its J contributes to the mean output
        7 vrow  what the mode contributes to the output
        8 fa, 9 fb, 10 fe   a segment whose length is the same every period

    A segment of fixed length -- the pump's reset pulse -- costs no function
    evaluation: F(u + h) = F(h) + u G(h) + e^{-lam h} F(u), and those three
    are built once for h = ``h_fix`` (LoopFilter.fixed_segment; h_fix < 0
    for none).

    Two things here are for speed and change no value.  One flat array
    rather than eleven: a compiled kernel pays for every array it is handed
    (143 ns a call with thirteen of them, 40 with two -- less than
    lf_impulse).  And float() on every read: the interpreted path gets
    numpy scalars out of an array, whose arithmetic costs three times a
    Python float's; compiled code does not see the call.
    """
    n = y.shape[0]
    d1 = min(max(d1, 0.0), tstep)
    d2 = 0.0 if d1 <= 0.0 else min(max(d2, 0.0), tstep - d1)
    q = dq_impulse + i_bias * tstep + a1 * d1 + a2 * d2
    fix1 = d1 == h_fix
    fix2 = d2 == h_fix
    mean = 0.0
    vend = 0.0
    o = 0
    for k in range(n):
        ek = float(mc[o + 1])
        je = -i_bias * float(mc[o + 4])
        if d1 > 0.0:
            if fix1:
                f1 = float(mc[o + 8])
            else:
                f1 = late_integral(float(mc[o + 3]), ek, d1, tstep)
            je -= a1 * f1
            if d2 > 0.0:
                if fix2:
                    f2 = float(mc[o + 8]) + d1 * float(mc[o + 9]) + float(mc[o + 10]) * f1
                else:
                    f2 = late_integral(float(mc[o + 3]), ek, d1 + d2, tstep)
                je += a2 * (f1 - f2)
        yk = float(y[k]) + float(mc[o]) * q
        mean += float(mc[o + 5]) * yk + float(mc[o + 6]) * je
        yk = ek * yk + float(mc[o + 2]) * je
        y[k] = yk
        vend += float(mc[o + 7]) * yk
        o += 11
    return mean, vend


def pulse_response(f: np.ndarray, tau: float) -> np.ndarray:
    """(1 - e^{-s tau}) / (s tau) at s = j2πf: a unit charge delivered as a
    rectangular pulse of width tau instead of an impulse.  Unity at DC, a
    delay of tau/2 to first order."""
    x = 2j * np.pi * np.asarray(f, dtype=float) * max(float(tau), 0.0)
    out = np.ones(x.shape, dtype=complex)
    nz = np.abs(x) > 1e-12
    out[nz] = -np.expm1(-x[nz]) / x[nz]
    return out


def _phi1(z: float) -> float:
    """(e^z - 1) / z for a real argument, 1 at 0."""
    return math.expm1(z) / z if z != 0.0 else 1.0


def _psd_factor(q: np.ndarray) -> np.ndarray:
    """L with L L^T = q for a covariance that may be singular (the phase
    row is nearly dependent on the modes when a pole is far above 1/tstep,
    where Cholesky gives up)."""
    w, v = np.linalg.eigh(0.5 * (q + q.T))
    return v * np.sqrt(np.clip(w, 0.0, None))


class LoopFilter:
    """Exact discrete state-space integrator for the passive CP filter."""

    def __init__(self, design: FilterDesign, tstep: float):
        self.d = design
        self.tstep = tstep
        self._build()

    def _build(self):
        d = self.d
        if d.order == 2:
            # states: v1 (C1 voltage), v2 (C2 = node voltage)
            # node eq: i_in = C2 dv2/dt + (v2 - v1)/R2 ; C1 dv1/dt = (v2 - v1)/R2
            a = np.array([
                [-1.0 / (d.r2 * d.c1), 1.0 / (d.r2 * d.c1)],
                [1.0 / (d.r2 * d.c2), -1.0 / (d.r2 * d.c2)],
            ])
            b = np.array([0.0, 1.0 / d.c2])       # per amp of input current
            c = np.array([0.0, 1.0])              # vctrl = v2 (node voltage)
            caps = np.array([d.c1, d.c2])
        else:
            # states: v1 (C1), v2 (C2 node), v3 (C3 node = vctrl)
            a = np.array([
                [-1.0 / (d.r2 * d.c1), 1.0 / (d.r2 * d.c1), 0.0],
                [1.0 / (d.r2 * d.c2), -1.0 / d.c2 * (1.0 / d.r2 + 1.0 / d.r3), 1.0 / (d.r3 * d.c2)],
                [0.0, 1.0 / (d.r3 * d.c3), -1.0 / (d.r3 * d.c3)],
            ])
            b = np.array([0.0, 1.0 / d.c2, 0.0])
            c = np.array([0.0, 0.0, 1.0])
            caps = np.array([d.c1, d.c2, d.c3])
        self.a, self.b, self.c = a, b, c
        self.ad = expm(a * self.tstep)
        n = a.shape[0]
        self.x = np.zeros(n)
        # eigendecomposition for cheap per-cycle e^{At}: A = V diag(w) V^-1
        # (passive RC: distinct eigenvalues incl. the type-II zero eigenvalue);
        # kept complex whatever eig returns, so the kernels see one dtype
        w, v = np.linalg.eig(a)
        self._w = np.asarray(w, dtype=complex)
        self._v = np.asarray(v, dtype=complex)
        self._vinv = np.asarray(np.linalg.inv(v), dtype=complex)
        self._vinv_b = np.asarray(self._vinv @ b, dtype=complex)
        # the mean of the output over one free step, as a row on the state
        # the step starts from: (1/T) C int_0^T e^{As} ds
        phi = np.array([cphi1(complex(wk) * self.tstep) for wk in self._w])
        self.cm = np.ascontiguousarray(((self._v[n - 1] * phi) @ self._vinv).real)
        self.vmean = 0.0
        # The same dynamics in a real basis, for lf_drive_once.  A is
        # C^-1 (-G) with C the capacitors and G a conductance matrix, so
        # sqrt(C) A / sqrt(C) is symmetric: real modes, an orthogonal basis,
        # and no way for two close poles to come back from eig() as a
        # complex pair.  G's rows sum to zero -- charge has nowhere to go --
        # so one mode is exactly the integrator; eigh returns it as ~1e-10
        # and it is put back at 0.
        dsq = np.sqrt(caps)
        sym = a * dsq[:, None] / dsq[None, :]
        lam, u = np.linalg.eigh(0.5 * (sym + sym.T))
        lam[np.abs(lam) < 1e-12 * np.max(np.abs(lam))] = 0.0
        t = self.tstep
        self._lam = np.ascontiguousarray(lam)
        self._vr = np.ascontiguousarray(u / dsq[:, None])
        self._vri = np.ascontiguousarray(u.T * dsq[None, :])
        self._beta = np.ascontiguousarray(u.T @ (dsq * b))
        self._ewt = np.exp(lam * t)
        self._bl = self._beta * lam
        self._jt = np.array([late_integral(float(lam[k]), float(self._ewt[k]), t, t)
                             for k in range(n)])
        self._vrow = np.ascontiguousarray(self._vr[n - 1])
        self._cmy = self._vrow * np.array([_phi1(float(lk) * t) for lk in lam])
        self._smy = self._vrow * self._beta / t
        self._y = np.zeros(n)
        # scratch for the kernels
        self._tmp = np.empty(n)
        self._xe = np.empty(n, dtype=complex)
        self._xe0 = np.empty(n, dtype=complex)

    def reset(self, vctrl: float = 0.0):
        self.x[:] = vctrl
        self.vmean = float(vctrl)

    @property
    def vctrl(self) -> float:
        # both topologies take vctrl at the last state (C @ x == x[-1])
        return float(self.x[-1])

    def update_impulse(self, dq: float) -> float:
        """One tstep with the CP charge dq applied as an impulse at the start."""
        lf_impulse(self.x, self.ad, self.b, float(dq), self._tmp)
        self.vmean = float(self.cm @ self._tmp)
        return self.vctrl

    def update_pulse(self, i_cp: float, t_on: float) -> float:
        """One tstep with constant current i_cp for t_on, then free evolution.
        Returns the voltage the step ends on; its mean over the step is left
        in ``vmean``."""
        self.vmean = lf_pulse(self.x, self._w, self._v, self._vinv, self._vinv_b,
                              float(i_cp), float(t_on), self.tstep, self._xe)
        return self.vctrl

    def pulse_step(self, width: float, start: float = 0.0
                   ) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
        """The step for a pulse of fixed ``width`` starting ``start`` after
        the step does, per unit of charge: ``(pa, pb, pc, pm)`` for
        lf_fixed_pulse.

        Per eigenvalue w, with d the pulse's duration, r the time left after
        it and q = d / width the share of the charge that d delivers:

            state     e^{wT} x(0)  +  e^{wr} q phi1(wd) b
            integral  T phi1(wT) x(0)  +  q (d phi2(wd) + phi1(wd) r phi1(wr)) b

        phi1 and phi2 carry the integrator (w = 0) and every narrow width
        without the cancellation (e^{wd} - 1) / w has: this is built once, so
        it can afford the careful form everywhere.  Nothing divides by the
        width but q, so width = 0 is its own limit -- the charge as an
        impulse at ``start``, which at start = 0 is update_impulse's step.

        A pulse that would run past the end of the step delivers the part
        that fits, as lf_drive_fine has it.  (SamplerConfig.check_fits
        refuses such a pulse before an engine can meet one.)

        The reference-rate engines used to spell the pulse's current as
        ``dq / max(width, 1e-12)`` and so lost charge below a picosecond of
        width, where the oversampled engine (which guards at 1e-15) did not.
        No stock pulse is under 150 ps; this has no such guard to disagree
        about.
        """
        t = self.tstep
        t0 = min(max(float(start), 0.0), t)
        width = max(float(width), 0.0)
        d = min(width, t - t0)
        r = t - t0 - d
        q = d / width if width > 0.0 else float(t0 < t)
        n = self._w.shape[0]
        e_free = np.empty(n, dtype=complex)
        e_drv = np.empty(n, dtype=complex)
        i_drv = np.empty(n, dtype=complex)
        for k in range(n):
            wk = complex(self._w[k])
            kick = q * cphi1(wk * d)            # the mode as the pulse ends
            e_free[k] = cmath.exp(wk * t)
            e_drv[k] = cmath.exp(wk * r) * kick
            i_drv[k] = q * d * cphi2(wk * d) + kick * r * cphi1(wk * r)
        pa = np.ascontiguousarray(((self._v * e_free) @ self._vinv).real)
        pb = np.ascontiguousarray((self._v @ (e_drv * self._vinv_b)).real)
        pm = float((self._v[n - 1] @ (i_drv * self._vinv_b)).real / t)
        return pa, pb, self.cm, pm

    def drive_fine(self, segments, m: int, i_bias: float = 0.0,
                   dq_impulse: float = 0.0) -> np.ndarray:
        """One tstep driven by a piecewise-constant current, sampled m times;
        see lf_drive_fine.  Returns the m end-of-sub-interval samples; the m
        sub-interval means are left in ``vmean_fine``."""
        m = max(int(m), 1)
        segs = list(segments)
        amp = np.array([float(a) for a, _ in segs], dtype=float)
        dur = np.array([float(d) for _, d in segs], dtype=float)
        out = np.empty(m)
        self.vmean_fine = np.empty(m)
        lf_drive_fine(self.x, self._w, self._v, self._vinv, self._vinv_b,
                      self.tstep, amp, dur, len(segs), m, float(i_bias),
                      float(dq_impulse), out, self.vmean_fine, self._xe0, self._xe)
        self.vmean = float(np.mean(self.vmean_fine))
        return out

    def fixed_segment(self, h: float
                      ) -> tuple[float, np.ndarray, np.ndarray, np.ndarray]:
        """What lf_drive_once needs to take a segment of length ``h`` without
        evaluating anything: per mode, e^{lam T} F(h), e^{lam T} G(h) and
        e^{-lam h}, with F as in late_integral and G(h) = h phi1(-lam h) its
        derivative.  Returns (h, fa, fb, fe).

        h is returned as -1 -- "no such segment", every one is evaluated --
        when it is not inside the step, or when e^{-lam h} would be too
        large to carry (a pole a hundred times faster than 1/h, which leaves
        nothing of the segment by the end of the step anyway).
        """
        t = self.tstep
        h = float(h)
        n = self._lam.shape[0]
        fa, fb, fe = np.zeros(n), np.zeros(n), np.ones(n)
        if not 0.0 < h < t or float(np.max(-self._lam)) * h > 100.0:
            return -1.0, fa, fb, fe
        for k in range(n):
            lk, ek = float(self._lam[k]), float(self._ewt[k])
            fa[k] = late_integral(lk, ek, h, t)
            # e^{lam T} h phi1(z) = h e^{lam T} + z e^{lam T} h phi2(z), z = -lam h
            fb[k] = h * ek - lk * fa[k]
            fe[k] = math.exp(-lk * h)
        return h, fa, fb, fe

    def modal(self, h_fix: float = -1.0
              ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, float]:
        """What an engine needs to keep this filter's state in mode
        coordinates and step it with lf_drive_once: (y, vr, vri, mc, h).

        ``y`` is scratch for the state; ``vri`` takes capacitor voltages to
        modes and ``vr`` back (lf_to_modes, lf_from_modes); ``mc`` is the
        per-mode table the kernel reads, MODE_N numbers per mode in
        MODE_FIELDS order, built for a segment of fixed length ``h_fix``;
        ``h`` is that length as the kernel should be told it, -1 when there
        is none (see fixed_segment)."""
        h, fa, fb, fe = self.fixed_segment(h_fix)
        cols = {"beta": self._beta, "ewt": self._ewt, "bl": self._bl, "lam": self._lam,
                "jt": self._jt, "cmy": self._cmy, "smy": self._smy, "vrow": self._vrow,
                "fa": fa, "fb": fb, "fe": fe}
        mc = np.ascontiguousarray(np.column_stack([cols[f] for f in MODE_FIELDS]).ravel())
        return self._y, self._vr, self._vri, mc, h

    def drive_once(self, segments, i_bias: float = 0.0, dq_impulse: float = 0.0,
                   fixed: float | None = None) -> float:
        """One tstep driven by at most two back-to-back segments of constant
        current, read once; see lf_drive_once.  ``fixed`` names a segment
        length to take from fixed_segment.  Returns the voltage the step
        ends on; its mean over the step is left in ``vmean``."""
        segs = [(float(a), float(d)) for a, d in segments]
        if len(segs) > 2:
            raise ValueError("drive_once takes at most two segments; drive_fine takes any")
        segs += [(0.0, 0.0)] * (2 - len(segs))
        y, vr, vri, mc, h = self.modal(-1.0 if fixed is None else fixed)
        lf_to_modes(self.x, vri, y)
        mean, _ = lf_drive_once(y, mc, self.tstep, segs[0][0], segs[0][1], segs[1][0],
                                segs[1][1], float(i_bias), float(dq_impulse), h)
        lf_from_modes(y, vr, self.x)
        self.vmean = float(mean)
        return self.vctrl

    def _seg_integral(self, t: np.ndarray, a: float, b: float) -> np.ndarray:
        """seg_integral over a vector of sample times, one column per
        eigenvalue -- the array form the branch-agreement test drives."""
        t = np.asarray(t, dtype=float)
        out = np.empty((t.size, self._w.size), dtype=complex)
        for i, ti in enumerate(t):
            for k, wk in enumerate(self._w):
                out[i, k] = seg_integral(float(ti), float(a), float(b), complex(wk),
                                         self.tstep)
        return out

    # --------------------------------------------------------- resistor noise
    # One description of the resistors' thermal noise for both domains.  Each
    # resistor carries an EMF in series with it, white, 4kTR one-sided
    # (2kTR two-sided, which is what a time-domain intensity is).  It is a
    # *continuous* source: nothing samples it, so there is no per-cycle
    # charge convention to pick and no factor of 2 to get wrong.
    def resistor_inputs(self) -> tuple[list[str], np.ndarray, list[float]]:
        """(names, G, ohms): column k of G is how resistor k's EMF enters
        dx/dt.  R2's EMF drives the current through the R2-C1 branch, so it
        charges C1 and discharges the node by the same charge; R3's moves
        charge between the two nodes.  Either way the total charge is left
        alone -- every column is orthogonal to (C1, C2, C3), which is why
        the type-II integrator mode is never excited."""
        d = self.d
        if d.order == 2:
            return (["r2"], np.array([[1.0 / (d.r2 * d.c1)],
                                      [-1.0 / (d.r2 * d.c2)]]), [d.r2])
        return (["r2", "r3"],
                np.array([[1.0 / (d.r2 * d.c1), 0.0],
                          [-1.0 / (d.r2 * d.c2), -1.0 / (d.r3 * d.c2)],
                          [0.0, 1.0 / (d.r3 * d.c3)]]), [d.r2, d.r3])

    def resistor_tf(self, f: np.ndarray, which: str) -> np.ndarray:
        """Resistor EMF -> vctrl [V/V], exact: C (jwI - A)^-1 g.

        The whole filter loads the resistor here.  The expressions this
        replaces took R2's noise at node 1 of a filter with no third pole,
        and R3's as if node 1 were a short: 12 % high on the stock CPPLL's
        R2 term."""
        names, g, _ = self.resistor_inputs()
        gk = g[:, names.index(which)]
        w = 2j * np.pi * np.asarray(f, dtype=float)
        n = self.a.shape[0]
        lhs = w.reshape(-1, 1, 1) * np.eye(n) - self.a
        x = np.linalg.solve(lhs, np.broadcast_to(gk.reshape(1, n, 1), (w.size, n, 1)))
        return (x[:, :, 0] @ self.c).reshape(w.shape)

    def resistor_paths(self, f: np.ndarray, temp_k: float,
                       tail: FreqResponse) -> list[NoisePath]:
        """One linear path per resistor, ``lf_r2`` and (third order)
        ``lf_r3``: its 4kTR, the exact transfer to vctrl, then ``tail`` --
        whatever the loop does to a control-voltage disturbance."""
        names, _, ohms = self.resistor_inputs()
        return [NoisePath(ResistorNoise(name=f"lf_{nm}", unit="V^2/Hz", r_ohm=r,
                                        temp_k=temp_k),
                          FreqResponse(f, self.resistor_tf(f, nm)) * tail)
                for nm, r in zip(names, ohms, strict=True)]

    def _resistor_step(self, kvco_hz_v: float, temp_k: float
                       ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """The resistors' noise over one tstep, in the filter's own modes.

        With y the amplitudes of the decaying modes and theta the open-loop
        VCO phase the control-voltage noise integrates to (theta' = 2 pi K
        vctrl), one step is exactly

            y[k+1]   = decay * y[k] + w[k]
            dtheta[k] = carry . y[k] + u[k]

        with (w, u) jointly Gaussian, covariance ``qd``, independent from
        step to step.  ``p0`` is the stationary covariance of y.  Nothing is
        held or sampled inside the step: the phase is the integral of the
        continuous voltage, which is the point (adding the noise to the
        capacitor voltages once a cycle, where the engines read them, aliases
        R3's wideband part into the loop -- measured 61 fs for 45).
        """
        _, g, ohms = self.resistor_inputs()
        lam_all = self._w.real
        live = np.abs(lam_all) > 1e-9 * np.max(np.abs(lam_all))
        lam = lam_all[live]
        gam = self._vinv.real[live] @ g
        s = gam @ np.diag([2.0 * KB * temp_k * r for r in ohms]) @ gam.T
        t = self.tstep
        # kappa * (C V)_i / lambda_i: phase per unit of int (e^{lambda u} - 1)
        cg = (self.c @ self._v.real)[live] * (2.0 * np.pi * kvco_hz_v) / lam
        lsum = lam[:, None] + lam[None, :]
        m = lam.size
        qd = np.empty((m + 1, m + 1))
        qd[:m, :m] = s * (np.expm1(lsum * t) / lsum)
        # the two integrals with (e^{lambda u} - 1) in them cancel in closed
        # form when a mode is slow against the step, so they are done by
        # Gauss-Legendre on panels graded toward u = 0, with expm1: smooth on
        # every panel whatever |lambda| t is
        xg, wg = np.polynomial.legendre.leggauss(10)
        edges = np.concatenate([[0.0], np.geomspace(t * 1e-9, t, 240)])
        half = 0.5 * np.diff(edges)
        u = (half[:, None] * xg[None, :] + 0.5 * (edges[:-1] + edges[1:])[:, None]).ravel()
        wu = (half[:, None] * wg[None, :]).ravel()
        ex = np.exp(lam[:, None] * u[None, :])             # (m, nodes)
        em = np.expm1(lam[:, None] * u[None, :])
        j_cross = (ex * wu) @ em.T                         # int e^{li u}(e^{lj u}-1)
        j_var = (em * wu) @ em.T                           # int (e^{li u}-1)(e^{lj u}-1)
        qd[:m, m] = qd[m, :m] = (s * j_cross) @ cg
        qd[m, m] = cg @ (s * j_var) @ cg
        decay = np.exp(lam * t)
        return decay, cg * (decay - 1.0), qd, -s / lsum

    def resistor_phase(self, n_cycles: int, kvco_hz_v: float, temp_k: float,
                       rng: np.random.Generator) -> np.ndarray:
        """Open-loop VCO phase [rad] the resistors' noise has accumulated by
        the end of each cycle -- cumulative, the shape OscModel.noise_steps
        returns, so an engine adds the two and its kernel is untouched.

        ``kvco_hz_v`` is the tuning slope where the loop parks.  The noise is
        microvolts, so the law's curvature does not come into it; a run still
        acquiring sees the slope of its lock point, not of where it is.
        The filter starts in thermal equilibrium (a draw from ``p0``), not
        from rest, so there is no warm-up in the record."""
        decay, carry, qd, p0 = self._resistor_step(kvco_hz_v, temp_k)
        m = decay.size
        y0 = _psd_factor(p0) @ rng.standard_normal(m)
        xi = rng.standard_normal((n_cycles, m + 1)) @ _psd_factor(qd).T
        dtheta = xi[:, m].copy()
        drive = np.empty(n_cycles)
        for i in range(m):
            drive[0] = y0[i]
            drive[1:] = xi[:-1, i]
            dtheta += carry[i] * lfilter([1.0], [1.0, -decay[i]], drive)
        return np.cumsum(dtheta)

    # ------------------------------------------------------------ freq domain
    def transimpedance(self, f: np.ndarray) -> np.ndarray:
        """Z(f) = C (jwI - A)^-1 B  [V/A], vectorized over the grid."""
        w = 2j * np.pi * np.asarray(f, dtype=float)
        n = self.a.shape[0]
        z = np.empty(w.shape, dtype=complex)
        eye = np.eye(n)
        for i, wi in enumerate(w):
            z[i] = self.c @ np.linalg.solve(wi * eye - self.a, self.b)
        return z

    def charge_mean_tf_z(self, f: np.ndarray, tau: float = 0.0,
                         t0: float = 0.0) -> np.ndarray:
        """Exact discrete transfer [V/C] at z = e^{j2πf·tstep} from the charge
        of a cycle to the control voltage's MEAN over that cycle.

        The charge arrives as a rectangular pulse of width ``tau`` starting
        ``t0`` after the sample (tau = 0: an impulse; t0 = 0: at the sample).
        The mean is what the loop closes through: the oscillator's phase at
        the next sample is ahead by 2 pi Kvco tstep times it.  In the
        eigenbasis, per unit charge, with r = T - t0 what is left of the
        period when the pulse starts,

            s[n+1] = e^{wT} s[n] + vinv_b e^{w(r-tau)} phi1(w tau)
            mean[n] = sum_k V[-1,k] (phi1(wT) s[n] + vinv_b g_k)
            g_k = (r^2 phi2(wr) - (r-tau)^2 phi2(w(r-tau))) / (tau T)

        (a unit step in current from time a leaves the time integral
        (T-a)^2 phi2(w(T-a)) behind it at T; the pulse is two of them).  At
        t0 = 0 this is lf_pulse's arithmetic, and for a delayed pulse it is
        lf_drive_fine's, so the engine and the model cannot drift apart: a
        delay moves charge out of the mean of its own period and into the
        state the next one starts from, which is all a loop delay is here.
        Against charge_tf_z, which takes the voltage the cycle ENDS on: equal
        when every time constant is long against tstep, and up to tens of
        percent apart when the ripple pole (R2 C2) is about one period.
        """
        t = self.tstep
        t0 = min(max(float(t0), 0.0), t)
        r = t - t0
        tau = min(max(float(tau), 0.0), r)
        z = np.exp(2j * np.pi * np.asarray(f, dtype=float) * t)
        out = np.zeros(z.shape, dtype=complex)
        for k, wk in enumerate(self._w):
            wk = complex(wk)
            p1 = cphi1(wk * t)
            if tau > 0.0:
                beta = np.exp(wk * (r - tau)) * cphi1(wk * tau)
                g = (r * r * cphi2(wk * r)
                     - (r - tau) ** 2 * cphi2(wk * (r - tau))) / (tau * t)
            elif t0 > 0.0:
                beta = np.exp(wk * r)
                g = (r / t) * cphi1(wk * r)
            else:
                beta = np.exp(wk * t)
                g = p1
            out = out + self._v[-1, k] * self._vinv_b[k] * (
                p1 * beta / (z - np.exp(wk * t)) + g)
        return out

    def charge_tf_z(self, f: np.ndarray) -> np.ndarray:
        """Exact discrete charge -> vctrl transfer [V/C] at z = e^{j2πf·tstep}.

        Matches update_impulse exactly: x[n] = Ad (x[n-1] + b dq[n])
        => H(z) = C (I - Ad z^-1)^-1 Ad b.  Use this for loops with aggressive
        BW/fref ratios where the continuous 1/s approximation misses the
        sampled-loop rolloff.
        """
        zinv = np.exp(-2j * np.pi * np.asarray(f, dtype=float) * self.tstep)
        n = self.a.shape[0]
        adb = self.ad @ self.b
        eye = np.eye(n)
        out = np.empty(zinv.shape, dtype=complex)
        for i, zi in enumerate(zinv):
            out[i] = self.c @ np.linalg.solve(eye - self.ad * zi, adb)
        return out
