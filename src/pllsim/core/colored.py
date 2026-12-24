"""Time-domain colored-noise synthesis matched to target PSDs.

synth_from_psd() produces a real sequence whose one-sided PSD (as measured by
Welch) matches psd_func(f) [unit^2/Hz].  Used to inject reference flicker,
oscillator flicker-FM and any tabulated profile into time-domain simulations.

OscPhaseNoiseGen decomposes a Leeson profile into per-cycle contributions:
  * 1/f^2 (white FM)  -> i.i.d. Gaussian phase-increment random walk
  * 1/f^3 (flicker FM)-> pre-synthesized 1/f frequency-noise sequence, accumulated
  * floor (white PM)  -> additive, non-accumulated phase
"""
from __future__ import annotations

import numpy as np

TWOPI = 2.0 * np.pi


def synth_from_psd(psd_func, fs: float, n: int, rng: np.random.Generator) -> np.ndarray:
    """Synthesize n samples at rate fs with one-sided PSD psd_func(f) [u^2/Hz].

    FFT-domain shaping of complex white Gaussian noise; Hermitian symmetry
    enforced by irfft.  The DC bin is zeroed (no information below fs/n).
    """
    nf = n // 2 + 1
    f = np.arange(nf) * (fs / n)
    amp = np.zeros(nf)
    if nf > 1:
        s = np.asarray(psd_func(f[1:]), dtype=float)
        s = np.maximum(s, 0.0)
        # X_k drawn so that E|X_k|^2 * 2/(fs*n) = S(f_k)  (one-sided Welch scaling)
        amp[1:] = np.sqrt(s * fs * n / 2.0)
    x = amp * (rng.standard_normal(nf) + 1j * rng.standard_normal(nf)) / np.sqrt(2.0)
    x[0] = 0.0
    if n % 2 == 0:
        x[-1] = np.real(x[-1]) * np.sqrt(2.0)
    return np.fft.irfft(x, n=n)


class OscPhaseNoiseGen:
    """Per-cycle oscillator phase-noise generator for a Leeson profile.

    Called once per engine step (rate fs = step rate, usually fref).  Returns
    (d_phi_accum, phi_add):
      d_phi_accum : phase increment to ADD to the accumulated (random-walk) phase
      phi_add     : additive white PM (not accumulated)

    Profile: S_phi(f) = k2/f^2 * (1 + f_1f3/f) + floor    [rad^2/Hz DSB]

    White-FM part: S_phi = k2/f^2 corresponds to independent per-step phase
    increments with variance sigma^2 = k2 * (2*pi^2)/fs... derivation:
    a random walk phi[n] = sum(w[k]), w iid with var sw, has
    S_phi(f) = sw / (fs * |2 sin(pi f/fs)|^2) * ... -> low-f asymptote
    S_phi(f) ≈ sw * fs / (2*pi*f)^2 * (2/fs)^... : with our one-sided DSB
    convention S_phi(f) = 2*sw/(fs*(2*pi f/fs)^2) = sw*fs/(2*pi^2 f^2)
    => sw = 2*pi^2 * k2 / fs.
    """

    def __init__(self, profile, fs: float, rng: np.random.Generator,
                 chunk: int = 1 << 16):
        self.fs = fs
        self.rng = rng
        self.k2 = getattr(profile, "k2", 0.0)
        self.f_1f3 = getattr(profile, "f_1f3", 0.0)
        self.floor = getattr(profile, "floor", 0.0)
        self.sw = 2.0 * np.pi**2 * self.k2 / fs          # white-FM increment var [rad^2]
        self.s_pm = self.floor * fs / 2.0                # white-PM var [rad^2]
        self.chunk = chunk
        self._flick_buf = np.zeros(0)
        self._idx = 0

    def _refill_flicker(self):
        """1/f^3 phase region == 1/f frequency noise; synthesize df sequence."""
        if self.k2 <= 0 or self.f_1f3 <= 0:
            self._flick_buf = np.zeros(self.chunk)
        else:
            # target: S_phi_flick(f) = k2*f_1f3/f^3 = (2*pi)^2 S_df(f) / (2*pi f)^2 ...
            # phase increment per step dphi = 2*pi*df/fs; want S_dphi_walk low-f
            # asymptote to match: random walk of increments w[n] with PSD S_w(f)
            # gives S_phi ≈ S_w(f)*fs^2/(2*pi f)^2 ... simpler: synthesize w with
            # S_w(f) = k2*f_1f3*(2*pi)^2/(fs^2 * f) ... then S_phi = S_w*(fs/(2 pi f))^2
            c = self.k2 * self.f_1f3 * (TWOPI / self.fs) ** 2
            self._flick_buf = synth_from_psd(lambda f: c / f, self.fs, self.chunk, self.rng)
        self._idx = 0

    def step(self) -> tuple[float, float]:
        if self._idx >= self._flick_buf.size:
            self._refill_flicker()
        w_flick = self._flick_buf[self._idx]
        self._idx += 1
        d_phi = 0.0
        if self.sw > 0:
            d_phi += self.rng.normal(0.0, np.sqrt(self.sw))
        d_phi += w_flick
        phi_add = self.rng.normal(0.0, np.sqrt(self.s_pm)) if self.s_pm > 0 else 0.0
        return d_phi, phi_add

    def steps(self, n: int) -> tuple[np.ndarray, np.ndarray]:
        """Vectorized: n per-cycle (d_phi_accum, phi_add) samples."""
        d = np.zeros(n)
        if self.sw > 0:
            d += self.rng.normal(0.0, np.sqrt(self.sw), n)
        if self.k2 > 0 and self.f_1f3 > 0:
            need = n
            pos = 0
            out = np.empty(n)
            while need > 0:
                if self._idx >= self._flick_buf.size:
                    self._refill_flicker()
                take = min(need, self._flick_buf.size - self._idx)
                out[pos:pos + take] = self._flick_buf[self._idx:self._idx + take]
                self._idx += take
                pos += take
                need -= take
            d += out
        add = self.rng.normal(0.0, np.sqrt(self.s_pm), n) if self.s_pm > 0 else np.zeros(n)
        return d, add



#: The image term of a tabulated profile is smooth across the band (the
#: nearest image is fs/2 away), so it is summed on this many points and
#: interpolated; and a tail that never ends -- a table still falling at
#: 20 dB/decade or more -- is summed this many images out and integrated
#: beyond.
_FOLD_GRID = 2049
_FOLD_IMAGES_MIN = 64

#: TablePhaseNoiseGen synthesizes a whole record in one piece up to this many
#: samples, so the record holds the table down to fs/n -- unlike the Leeson
#: generator's flicker, which is drawn 65536 samples at a time and is not
#: faithful below fs/65536 however long the run.  A longer record is drawn
#: in pieces of this size (one transform of 2^24 samples is ~0.5 GB at its
#: peak; of 10^8, 3 GB), which decorrelate at the joins: beyond it the table
#: is not in the record below fs/TABLE_BLOCK, and simulate() says so.
TABLE_BLOCK = 1 << 24


class TablePhaseNoiseGen:
    """Per-cycle oscillator phase noise for a tabulated profile.

    The same interface as OscPhaseNoiseGen: ``steps(n)`` returns the phase
    increments to accumulate and an additive part, which is zero here: the
    table is synthesized as one process.  The increments get the PSD
    S_rec(f) |1 - e^{-j 2 pi f/fs}|^2, whose running sum has S_rec.

    S_rec is what a record of the phase at rate fs holds, by the rule the
    Leeson generator follows: a walk read once per period carries all its
    images, a floor is held to one band.

        S_rec(f) = S(f) + sum_{k != 0} R(|f - k fs|),   R = max(S - floor, 0)

    with ``floor`` the part of the table's last point that is not still
    falling (``TabulatedPhase.floor``).  The images are not a correction to
    taste: the phase a realigned loop accumulates over one period is
    int S(f) 4 sin^2(pi f/fs) df over *all* f, and 23 % of that lies above
    fs/2 for white FM.  Without them an MDLL read 10 % low in jitter on a
    table sampled from its own triple.

    ``steps(n)`` synthesizes the whole record at once (up to TABLE_BLOCK
    samples), so its lowest frequency is fs/n; ``step()`` works from blocks
    of ``chunk``.
    """

    def __init__(self, profile, fs: float, rng: np.random.Generator,
                 chunk: int = 1 << 16):
        self.profile = profile
        self.fs = fs
        self.rng = rng
        self.chunk = chunk
        self._buf = np.zeros(0)
        self._idx = 0
        self._x = np.linspace(0.0, fs / 2.0, _FOLD_GRID)
        self._img = self._images(self._x)

    def _images(self, x: np.ndarray) -> np.ndarray:
        """sum_{k != 0} R(|x - k fs|) for x in [0, fs/2]."""
        pr, fs = self.profile, self.fs
        floor = float(pr.floor)

        def rest(f: np.ndarray) -> np.ndarray:
            return np.maximum(pr.psd(f) - floor, 0.0)
        top = float(pr.psd(np.array([pr.f_hi]))[0])
        tail = np.zeros_like(x)
        if top - floor <= 0.0:
            # the table ends flat (or is held): nothing of it is above f_hi
            k_max = int(np.ceil(pr.f_hi / fs + 0.5))
        else:
            # what is left above the table is the power law f^-a, a >= 2:
            # summed image by image this far, and beyond it the sum over
            # images is the integral over 1/fs
            k_max = max(int(np.ceil(8.0 * pr.f_hi / fs)), _FOLD_IMAGES_MIN)
            a = -min(float(pr.slope_hi), -20.0) / 10.0
            for edge in ((k_max + 0.5) * fs - x, (k_max + 0.5) * fs + x):
                tail += rest(edge) * edge / (a - 1.0) / fs
        img = tail
        for k in range(1, k_max + 1):
            img = img + rest(k * fs - x) + rest(k * fs + x)
        return img

    def record_psd(self, f: np.ndarray) -> np.ndarray:
        """S_rec(f) [rad^2/Hz] for 0 < f <= fs/2: the table and its images."""
        f = np.asarray(f, dtype=float)
        return self.profile.psd(f) + np.interp(f, self._x, self._img)

    def _increment_psd(self, f: np.ndarray) -> np.ndarray:
        return self.record_psd(f) * 4.0 * np.sin(np.pi * f / self.fs) ** 2

    def steps(self, n: int) -> tuple[np.ndarray, np.ndarray]:
        if n < 2:
            return np.zeros(n), np.zeros(n)
        if n <= TABLE_BLOCK:
            return synth_from_psd(self._increment_psd, self.fs, n, self.rng), np.zeros(n)
        d = np.empty(n)
        for i in range(0, n, TABLE_BLOCK):
            m = min(TABLE_BLOCK, n - i)
            # a last piece of one sample cannot be synthesized: borrow one
            d[i:i + m] = synth_from_psd(self._increment_psd, self.fs, max(m, 2),
                                        self.rng)[:m]
        return d, np.zeros(n)

    def step(self) -> tuple[float, float]:
        if self._idx >= self._buf.size:
            self._buf, _ = self.steps(self.chunk)
            self._idx = 0
        d = float(self._buf[self._idx])
        self._idx += 1
        return d, 0.0
