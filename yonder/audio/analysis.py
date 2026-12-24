import numpy as np
import pyo


class BarEqualizer:
    """
    Splits a signal into n log-spaced bands, tracks each band's amplitude.

    Remember Winamp?
    """

    def __init__(
        self,
        source: pyo.PyoObject,
        n_bands: int = 16,
        fmin: float = 20.0,
        fmax: float = 20000.0,
    ):
        self.freqs = self._log_bands(fmin, fmax, n_bands)
        self.filters = [pyo.ButBP(source, freq=f, q=1) for f in self.freqs]
        self.followers = [
            pyo.Follower2(bp, risetime=0.01, falltime=0.25) for bp in self.filters
        ]

    @staticmethod
    def _log_bands(fmin: float, fmax: float, n: int) -> list[float]:
        # log spacing so bars represent equal musical intervals, not equal hz
        ratio = (fmax / fmin) ** (1 / (n - 1))
        return [fmin * ratio**i for i in range(n)]

    def get_levels(self) -> list[float]:
        """Current amplitude per band, same order as self.freqs."""
        return [f.get() for f in self.followers]


class SpectrumAnalyzer:
    """Full-resolution fft magnitude spectrum of the most recent `size` samples."""

    def __init__(self, source: pyo.PyoObject, sr: float, size: int = 1024):
        # Upper half of bins mirrors the lower half for real input
        self.n_bins = size // 2
        self.freqs = [i * sr / size for i in range(self.n_bins)]
        # Keeps overwriting the table, so it always holds the latest samples
        self._table = pyo.DataTable(size)
        # Average the channels, mixing them down would add them up
        self._mono = pyo.Mix(source, voices=1, mul=1 / len(source))
        self._fill = pyo.TableFill(self._mono, self._table)

    def get_spectrum(self) -> list[float]:
        """Current magnitude per fft bin, same order as self.freqs."""
        # Oldest sample first, the write head wraps around the table
        samples = np.roll(self._table.getTable(), -self._fill.getCurrentPos())
        window = np.hanning(len(samples))
        spectrum = np.abs(np.fft.rfft(samples * window))
        # A full scale sine peaks at sum(window) / 2, normalize that to 1
        return (spectrum[: self.n_bins] * 2 / window.sum()).tolist()
