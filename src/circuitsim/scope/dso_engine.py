"""Qt-free Voltcraft DSO-1062D signal processing, trigger, math, FFT, and cursor engine."""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
import json
import math
from typing import Any

import numpy as np

from circuitsim.scope.measurements import measure_channel
from circuitsim.scope.trigger import find_rising_midpoint_crossings

DSO_HORIZONTAL_DIVS: int = 12
DSO_VERTICAL_DIVS: int = 8

DSO_VOLTS_PER_DIV: tuple[float, ...] = (
    0.002,
    0.005,
    0.01,
    0.02,
    0.05,
    0.1,
    0.2,
    0.5,
    1.0,
    2.0,
    5.0,
    10.0,
    20.0,
    50.0,
)

DSO_SEC_PER_DIV: tuple[float, ...] = (
    2e-9,
    5e-9,
    1e-8,
    2e-8,
    5e-8,
    1e-7,
    2e-7,
    5e-7,
    1e-6,
    2e-6,
    5e-6,
    1e-5,
    2e-5,
    5e-5,
    1e-4,
    2e-4,
    5e-4,
    1e-3,
    2e-3,
    5e-3,
    1e-2,
    2e-2,
    5e-2,
    0.1,
    0.2,
    0.5,
    1.0,
    2.0,
    5.0,
    10.0,
    20.0,
    50.0,
)

DSO_AVG_COUNTS: tuple[int, ...] = (4, 16, 64, 128)
DSO_MEM_DEPTHS: tuple[int, ...] = (4000, 40000, 512000, 1000000)


@dataclass
class DSOChannelState:
    """Vertical channel settings matching DSO-1062D CH1/CH2 menus."""

    enabled: bool = True
    volts_per_div: float = 2.0
    position_div: float = 0.0
    coupling: str = "DC"  # "DC", "AC", "GND"
    probe_atten: float = 1.0  # 1.0 or 10.0
    invert: bool = False
    bw_limit: bool = False


@dataclass
class DSOMathState:
    """MATH & FFT subsystem state."""

    enabled: bool = False
    operation: str = "CH1-CH2"  # "CH1+CH2", "CH1-CH2", "CH1*CH2", "CH1/CH2", "FFT"
    fft_source: str = "CH1"  # "CH1", "CH2"
    scale: float = 2.0
    position_div: float = 0.0
    fft_window: str = "HANNING"


@dataclass
class DSOHorizontalState:
    """Horizontal timebase state."""

    sec_per_div: float = 5e-3
    position_s: float = 0.0
    format_mode: str = "YT"  # "YT", "XY"
    zoom_enabled: bool = False
    zoom_sec_per_div: float = 200e-6


@dataclass
class DSOTriggerState:
    """Edge/auto/normal/single trigger configuration."""

    source: str = "CH1"  # "CH1", "CH2", "EXT"
    slope: str = "RISING"  # "RISING", "FALLING", "EITHER"
    level_v: float = 0.0
    mode: str = "AUTO"  # "AUTO", "NORMAL", "SINGLE"
    coupling: str = "DC"  # "DC", "AC"
    holdoff_s: float = 0.0
    single_armed: bool = False
    forced: bool = False


@dataclass
class DSOAcquireState:
    """Acquisition mode & depth settings."""

    acq_type: str = "REAL_TIME"  # "REAL_TIME", "EQU_TIME"
    acq_mode: str = "NORMAL"  # "NORMAL", "PEAK", "AVERAGE"
    avg_count: int = 4
    mem_depth: int = 4000


@dataclass
class DSODisplayState:
    """LCD display rendering options."""

    render_style: str = "VECTORS"  # "VECTORS", "DOTS"
    persistence: bool = False
    grid_brightness: float = 0.8


@dataclass
class DSOCursorState:
    """Manual measurement cursor state."""

    cursor_mode: str = "OFF"  # "OFF", "VOLTAGE", "TIME"
    cursor_source: str = "CH1"  # "CH1", "CH2"
    v1: float = -2.0
    v2: float = 2.0
    t1: float = -1e-3
    t2: float = 1e-3


@dataclass
class DSOState:
    """Complete mutable state of one DSO-1062D oscilloscope instance."""

    ch1: DSOChannelState = field(default_factory=DSOChannelState)
    ch2: DSOChannelState = field(default_factory=DSOChannelState)
    math: DSOMathState = field(default_factory=DSOMathState)
    horizontal: DSOHorizontalState = field(default_factory=DSOHorizontalState)
    trigger: DSOTriggerState = field(default_factory=DSOTriggerState)
    acquire: DSOAcquireState = field(default_factory=DSOAcquireState)
    display: DSODisplayState = field(default_factory=DSODisplayState)
    cursors: DSOCursorState = field(default_factory=DSOCursorState)
    running: bool = True
    auto_measure_enabled: bool = True

    @property
    def sec_per_div(self) -> float:
        return self.horizontal.sec_per_div

    @sec_per_div.setter
    def sec_per_div(self, value: float) -> None:
        self.horizontal.sec_per_div = float(value)


@dataclass(frozen=True)
class DSOCursorReadout:
    """Computed delta values for manual voltage/time cursors."""

    mode: str
    source: str
    v1: float
    v2: float
    t1: float
    t2: float
    delta_v: float
    delta_t: float
    inv_delta_t_hz: float | None


@dataclass(frozen=True)
class DSOChannelMeasurements:
    """Single-channel IEEE-style waveform measurements."""

    v_pp: float
    v_max: float
    v_min: float
    v_avg: float
    v_rms: float
    freq_hz: float | None
    period_s: float | None
    duty_cycle_pct: float | None


@dataclass(frozen=True)
class DSOFFTResult:
    """Real-time DSO FFT spectrum and Total Harmonic Distortion (THD) metrics."""

    freqs_hz: np.ndarray
    mag_dbv: np.ndarray
    fundamental_hz: float
    fundamental_dbv: float
    thd_percent: float
    harmonics_dbv: dict[int, float]
    rbw_hz: float
    nyquist_hz: float


@dataclass(frozen=True)
class DSOFrame:
    """Processed DSO-1062D frame ready for screen rendering & CSV export."""

    times_rel_s: np.ndarray
    ch1_v: np.ndarray
    ch2_v: np.ndarray
    math_v: np.ndarray
    fft_freqs_hz: np.ndarray
    fft_mag_db: np.ndarray
    fft_peak_hz: float | None
    triggered: bool
    trigger_status: str  # "Trig'd", "Auto", "Wait", "Stop"
    trigger_time_s: float | None
    trig_freq_hz: float | None
    captured_single: bool
    ch1_meas: DSOChannelMeasurements
    ch2_meas: DSOChannelMeasurements
    cursor_readout: DSOCursorReadout
    persistence_traces: tuple[tuple[np.ndarray, np.ndarray], ...] = ()
    t_left_s: float = 0.0
    t_right_s: float = 0.06
    span_s: float = 0.06
    x_norm: np.ndarray = field(default_factory=lambda: np.empty(0, dtype=np.float64))
    roll_mode: bool = False
    fft: DSOFFTResult | None = None

    @property
    def ch1_measurements(self) -> DSOChannelMeasurements:
        return self.ch1_meas

    @property
    def ch2_measurements(self) -> DSOChannelMeasurements:
        return self.ch2_meas

    @property
    def ch1_x_norm(self) -> np.ndarray:
        return self.x_norm

    @property
    def ch2_x_norm(self) -> np.ndarray:
        return self.x_norm

    @property
    def hw_freq_counter_hz(self) -> float | None:
        return self.trig_freq_hz

    @property
    def hw_freq_hz(self) -> float | None:
        return self.trig_freq_hz


def _order_bucket_channel_values(
    vmin: float,
    vmax: float,
    idx_min: int,
    idx_max: int,
    c_first: float,
    c_last: float,
) -> tuple[float, float]:
    if idx_min < idx_max:
        return vmin, vmax
    if idx_max < idx_min:
        return vmax, vmin
    return c_first, c_last


def _strict_increasing_mask(t_arr: np.ndarray) -> np.ndarray:
    """Return boolean mask preserving only strictly increasing timestamps."""
    n = len(t_arr)
    mask = np.empty(n, dtype=bool)
    mask[0] = True
    running_max = np.maximum.accumulate(t_arr)
    mask[1:] = t_arr[1:] > (running_max[:-1] + 1e-15)
    return mask


class DSORingBuffer:
    """Pre-allocated circular NumPy buffer with timebase-adaptive peak-detect ingestion."""

    def __init__(self, capacity: int = 65536, sec_per_div: float | None = None) -> None:
        if capacity < 1:
            raise ValueError(f"DSORingBuffer capacity must be >= 1, got {capacity}.")
        self.capacity: int = int(capacity)
        self._times = np.zeros(self.capacity, dtype=np.float64)
        self._ch1 = np.zeros(self.capacity, dtype=np.float64)
        self._ch2 = np.zeros(self.capacity, dtype=np.float64)
        self._ext = np.zeros(self.capacity, dtype=np.float64)
        self._out_times = np.zeros(self.capacity + 2, dtype=np.float64)
        self._out_ch1 = np.zeros(self.capacity + 2, dtype=np.float64)
        self._out_ch2 = np.zeros(self.capacity + 2, dtype=np.float64)
        self._out_ext = np.zeros(self.capacity + 2, dtype=np.float64)
        self._head: int = 0
        self._size: int = 0

        self._sec_per_div: float | None = None
        self._bucket_dt: float = 0.0
        self._bucket_origin_t: float | None = None

        self._open_active: bool = False
        self._open_bucket_id: int = 0
        self._open_count: int = 0
        self._open_t_first: float = 0.0
        self._open_t_last: float = 0.0
        self._open_c1_first: float = 0.0
        self._open_c1_last: float = 0.0
        self._open_c2_first: float = 0.0
        self._open_c2_last: float = 0.0
        self._open_ext_first: float = 0.0
        self._open_ext_last: float = 0.0

        self._open_c1_min: float = 0.0
        self._open_c1_max: float = 0.0
        self._open_c1_t_min: float = 0.0
        self._open_c1_t_max: float = 0.0
        self._open_c1_s_min: int = 0
        self._open_c1_s_max: int = 0

        self._open_c2_min: float = 0.0
        self._open_c2_max: float = 0.0
        self._open_c2_t_min: float = 0.0
        self._open_c2_t_max: float = 0.0
        self._open_c2_s_min: int = 0
        self._open_c2_s_max: int = 0

        self._open_ext_min: float = 0.0
        self._open_ext_max: float = 0.0
        self._open_ext_t_min: float = 0.0
        self._open_ext_t_max: float = 0.0
        self._open_ext_s_min: int = 0
        self._open_ext_s_max: int = 0

        if sec_per_div is not None:
            self.set_timebase(sec_per_div)

    def _reset_open_bucket(self) -> None:
        self._open_active = False
        self._open_bucket_id = 0
        self._open_count = 0

    def set_timebase(self, sec_per_div: float | None) -> None:
        """Update peak-detect decimation bucket width for `sec_per_div` without clearing history."""
        self._flush_open_bucket()
        self._bucket_origin_t = None
        if sec_per_div is None or float(sec_per_div) <= 0.0:
            self._sec_per_div = None
            self._bucket_dt = 0.0
            return
        sd = float(sec_per_div)
        span_s = max(float(DSO_HORIZONTAL_DIVS) * sd, 0.0)
        target_history_s = max(24.0 * sd, 0.0)
        max_buckets = max(1024, self.capacity // 4)
        self._sec_per_div = sd
        self._bucket_dt = min(target_history_s / float(max_buckets), span_s / 1000.0)

    def _estimate_recent_dt(self, t_arr: np.ndarray | None = None) -> float:
        if t_arr is not None and len(t_arr) >= 2:
            diffs = np.diff(t_arr)
            pos = diffs[diffs > 1e-15]
            if len(pos) > 0:
                return float(np.median(pos))
        if self._open_active and self._open_count >= 2 and self._open_t_last > self._open_t_first:
            return float(self._open_t_last - self._open_t_first) / float(self._open_count - 1)
        if self._size >= 2:
            t1 = float(self._times[(self._head - 1) % self.capacity])
            t0 = float(self._times[(self._head - 2) % self.capacity])
            if t1 > t0:
                return t1 - t0
        return float(self._bucket_dt) if self._bucket_dt > 0.0 else 0.0

    def _commit_raw_sample(self, t: float, ch1: float, ch2: float, ext: float) -> None:
        t_f = float(t)
        if self._size > 0:
            last_t = float(self._times[(self._head - 1) % self.capacity])
            if t_f <= last_t + 1e-15:
                return
        idx = self._head
        self._times[idx] = t_f
        self._ch1[idx] = float(ch1)
        self._ch2[idx] = float(ch2)
        self._ext[idx] = float(ext)
        self._head = (idx + 1) % self.capacity
        if self._size < self.capacity:
            self._size += 1

    def _commit_raw_chunk(
        self,
        t_arr: np.ndarray,
        c1_arr: np.ndarray,
        c2_arr: np.ndarray,
        e_arr: np.ndarray,
    ) -> None:
        n = min(len(t_arr), len(c1_arr), len(c2_arr), len(e_arr))
        if n <= 0:
            return
        if n >= self.capacity:
            tail = slice(n - self.capacity, n)
            self._times[:] = t_arr[tail]
            self._ch1[:] = c1_arr[tail]
            self._ch2[:] = c2_arr[tail]
            self._ext[:] = e_arr[tail]
            self._head = 0
            self._size = self.capacity
            return
        first = min(n, self.capacity - self._head)
        h = self._head
        self._times[h : h + first] = t_arr[:first]
        self._ch1[h : h + first] = c1_arr[:first]
        self._ch2[h : h + first] = c2_arr[:first]
        self._ext[h : h + first] = e_arr[:first]
        rem = n - first
        if rem > 0:
            self._times[:rem] = t_arr[first:n]
            self._ch1[:rem] = c1_arr[first:n]
            self._ch2[:rem] = c2_arr[first:n]
            self._ext[:rem] = e_arr[first:n]
        self._head = (h + n) % self.capacity
        self._size = min(self.capacity, self._size + n)

    def _open_bucket_points(
        self,
    ) -> list[tuple[float, float, float, float]]:
        if not self._open_active or self._open_count <= 0:
            return []
        if self._open_count == 1 or self._open_t_last <= self._open_t_first + 1e-15:
            return [
                (
                    self._open_t_last,
                    self._open_c1_last,
                    self._open_c2_last,
                    self._open_ext_last,
                )
            ]

        c1_span = self._open_c1_max - self._open_c1_min
        c2_span = self._open_c2_max - self._open_c2_min
        e_span = self._open_ext_max - self._open_ext_min

        if c1_span > 1e-12:
            if self._open_c1_s_min < self._open_c1_s_max:
                ta, tb = self._open_c1_t_min, self._open_c1_t_max
            else:
                ta, tb = self._open_c1_t_max, self._open_c1_t_min
        elif c2_span > 1e-12:
            if self._open_c2_s_min < self._open_c2_s_max:
                ta, tb = self._open_c2_t_min, self._open_c2_t_max
            else:
                ta, tb = self._open_c2_t_max, self._open_c2_t_min
        elif e_span > 1e-12:
            if self._open_ext_s_min < self._open_ext_s_max:
                ta, tb = self._open_ext_t_min, self._open_ext_t_max
            else:
                ta, tb = self._open_ext_t_max, self._open_ext_t_min
        else:
            ta, tb = self._open_t_first, self._open_t_last

        if tb <= ta + 1e-15:
            ta, tb = self._open_t_first, self._open_t_last
        if tb <= ta + 1e-15:
            return [
                (
                    self._open_t_last,
                    self._open_c1_last,
                    self._open_c2_last,
                    self._open_ext_last,
                )
            ]

        c1_a, c1_b = _order_bucket_channel_values(
            self._open_c1_min,
            self._open_c1_max,
            self._open_c1_s_min,
            self._open_c1_s_max,
            self._open_c1_first,
            self._open_c1_last,
        )
        c2_a, c2_b = _order_bucket_channel_values(
            self._open_c2_min,
            self._open_c2_max,
            self._open_c2_s_min,
            self._open_c2_s_max,
            self._open_c2_first,
            self._open_c2_last,
        )
        ea, eb = _order_bucket_channel_values(
            self._open_ext_min,
            self._open_ext_max,
            self._open_ext_s_min,
            self._open_ext_s_max,
            self._open_ext_first,
            self._open_ext_last,
        )
        return [(ta, c1_a, c2_a, ea), (tb, c1_b, c2_b, eb)]

    def _flush_open_bucket(self) -> None:
        pts = self._open_bucket_points()
        self._reset_open_bucket()
        for pt in pts:
            self._commit_raw_sample(pt[0], pt[1], pt[2], pt[3])

    def _start_open_bucket_from_arrays(
        self,
        bucket_id: int,
        t_arr: np.ndarray,
        c1_arr: np.ndarray,
        c2_arr: np.ndarray,
        e_arr: np.ndarray,
    ) -> None:
        n = len(t_arr)
        if n <= 0:
            self._reset_open_bucket()
            return
        self._open_active = True
        self._open_bucket_id = int(bucket_id)
        self._open_count = n
        self._open_t_first = float(t_arr[0])
        self._open_t_last = float(t_arr[-1])
        self._open_c1_first = float(c1_arr[0])
        self._open_c1_last = float(c1_arr[-1])
        self._open_c2_first = float(c2_arr[0])
        self._open_c2_last = float(c2_arr[-1])
        self._open_ext_first = float(e_arr[0])
        self._open_ext_last = float(e_arr[-1])

        i1_min = int(np.argmin(c1_arr))
        i1_max = int(np.argmax(c1_arr))
        self._open_c1_min = float(c1_arr[i1_min])
        self._open_c1_max = float(c1_arr[i1_max])
        self._open_c1_t_min = float(t_arr[i1_min])
        self._open_c1_t_max = float(t_arr[i1_max])
        self._open_c1_s_min = i1_min
        self._open_c1_s_max = i1_max

        i2_min = int(np.argmin(c2_arr))
        i2_max = int(np.argmax(c2_arr))
        self._open_c2_min = float(c2_arr[i2_min])
        self._open_c2_max = float(c2_arr[i2_max])
        self._open_c2_t_min = float(t_arr[i2_min])
        self._open_c2_t_max = float(t_arr[i2_max])
        self._open_c2_s_min = i2_min
        self._open_c2_s_max = i2_max

        ie_min = int(np.argmin(e_arr))
        ie_max = int(np.argmax(e_arr))
        self._open_ext_min = float(e_arr[ie_min])
        self._open_ext_max = float(e_arr[ie_max])
        self._open_ext_t_min = float(t_arr[ie_min])
        self._open_ext_t_max = float(t_arr[ie_max])
        self._open_ext_s_min = ie_min
        self._open_ext_s_max = ie_max

    def _merge_open_bucket_from_arrays(
        self,
        t_arr: np.ndarray,
        c1_arr: np.ndarray,
        c2_arr: np.ndarray,
        e_arr: np.ndarray,
    ) -> None:
        n = len(t_arr)
        if n <= 0:
            return
        if not self._open_active:
            return
        base_seq = self._open_count
        self._open_count += n
        self._open_t_last = float(t_arr[-1])
        self._open_c1_last = float(c1_arr[-1])
        self._open_c2_last = float(c2_arr[-1])
        self._open_ext_last = float(e_arr[-1])

        i1_min = int(np.argmin(c1_arr))
        v1_min = float(c1_arr[i1_min])
        if v1_min < self._open_c1_min:
            self._open_c1_min = v1_min
            self._open_c1_t_min = float(t_arr[i1_min])
            self._open_c1_s_min = base_seq + i1_min
        i1_max = int(np.argmax(c1_arr))
        v1_max = float(c1_arr[i1_max])
        if v1_max > self._open_c1_max:
            self._open_c1_max = v1_max
            self._open_c1_t_max = float(t_arr[i1_max])
            self._open_c1_s_max = base_seq + i1_max

        i2_min = int(np.argmin(c2_arr))
        v2_min = float(c2_arr[i2_min])
        if v2_min < self._open_c2_min:
            self._open_c2_min = v2_min
            self._open_c2_t_min = float(t_arr[i2_min])
            self._open_c2_s_min = base_seq + i2_min
        i2_max = int(np.argmax(c2_arr))
        v2_max = float(c2_arr[i2_max])
        if v2_max > self._open_c2_max:
            self._open_c2_max = v2_max
            self._open_c2_t_max = float(t_arr[i2_max])
            self._open_c2_s_max = base_seq + i2_max

        ie_min = int(np.argmin(e_arr))
        ve_min = float(e_arr[ie_min])
        if ve_min < self._open_ext_min:
            self._open_ext_min = ve_min
            self._open_ext_t_min = float(t_arr[ie_min])
            self._open_ext_s_min = base_seq + ie_min
        ie_max = int(np.argmax(e_arr))
        ve_max = float(e_arr[ie_max])
        if ve_max > self._open_ext_max:
            self._open_ext_max = ve_max
            self._open_ext_t_max = float(t_arr[ie_max])
            self._open_ext_s_max = base_seq + ie_max

    def _reduce_completed_buckets(
        self,
        b_ids: np.ndarray,
        t_c: np.ndarray,
        c1_c: np.ndarray,
        c2_c: np.ndarray,
        e_c: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        m = len(t_c)
        change = np.flatnonzero(b_ids[1:] != b_ids[:-1]) + 1
        b_starts = np.concatenate(([0], change))
        b_ends = np.concatenate((change, [m]))

        # Keep at most the most recent capacity buckets if one huge block spans > capacity buckets
        max_keep_buckets = self.capacity
        if len(b_starts) > max_keep_buckets:
            trim = int(b_starts[-max_keep_buckets])
            b_ids = b_ids[trim:]
            t_c = t_c[trim:]
            c1_c = c1_c[trim:]
            c2_c = c2_c[trim:]
            e_c = e_c[trim:]
            m = len(t_c)
            change = np.flatnonzero(b_ids[1:] != b_ids[:-1]) + 1
            b_starts = np.concatenate(([0], change))
            b_ends = np.concatenate((change, [m]))

        counts = b_ends - b_starts
        k_b = len(b_starts)
        arange_m = np.arange(m, dtype=np.int64)

        c1_min = np.minimum.reduceat(c1_c, b_starts)
        c1_max = np.maximum.reduceat(c1_c, b_starts)
        c2_min = np.minimum.reduceat(c2_c, b_starts)
        c2_max = np.maximum.reduceat(c2_c, b_starts)
        e_min = np.minimum.reduceat(e_c, b_starts)
        e_max = np.maximum.reduceat(e_c, b_starts)

        idx_c1_min = np.minimum.reduceat(
            np.where(c1_c == np.repeat(c1_min, counts), arange_m, m), b_starts
        )
        idx_c1_max = np.minimum.reduceat(
            np.where(c1_c == np.repeat(c1_max, counts), arange_m, m), b_starts
        )
        idx_c2_min = np.minimum.reduceat(
            np.where(c2_c == np.repeat(c2_min, counts), arange_m, m), b_starts
        )
        idx_c2_max = np.minimum.reduceat(
            np.where(c2_c == np.repeat(c2_max, counts), arange_m, m), b_starts
        )
        idx_e_min = np.minimum.reduceat(
            np.where(e_c == np.repeat(e_min, counts), arange_m, m), b_starts
        )
        idx_e_max = np.minimum.reduceat(
            np.where(e_c == np.repeat(e_max, counts), arange_m, m), b_starts
        )

        c1_active = (c1_max - c1_min) > 1e-12
        c2_active = (c2_max - c2_min) > 1e-12
        e_active = (e_max - e_min) > 1e-12

        t_first = t_c[b_starts]
        t_last = t_c[b_ends - 1]
        c1_min_first = idx_c1_min < idx_c1_max
        c2_min_first = idx_c2_min < idx_c2_max
        e_min_first = idx_e_min < idx_e_max

        ia = np.where(
            c1_active,
            np.minimum(idx_c1_min, idx_c1_max),
            np.where(
                c2_active,
                np.minimum(idx_c2_min, idx_c2_max),
                np.where(e_active, np.minimum(idx_e_min, idx_e_max), b_starts),
            ),
        )
        ib = np.where(
            c1_active,
            np.maximum(idx_c1_min, idx_c1_max),
            np.where(
                c2_active,
                np.maximum(idx_c2_min, idx_c2_max),
                np.where(e_active, np.maximum(idx_e_min, idx_e_max), b_ends - 1),
            ),
        )
        ta = t_c[ia]
        tb = t_c[ib]
        bad_pair = tb <= ta
        ta = np.where(bad_pair, t_first, ta)
        tb = np.where(bad_pair, t_last, tb)

        c1_a = np.where(c1_active, np.where(c1_min_first, c1_min, c1_max), c1_c[b_starts])
        c1_b = np.where(c1_active, np.where(c1_min_first, c1_max, c1_min), c1_c[b_ends - 1])
        c2_a = np.where(c2_active, np.where(c2_min_first, c2_min, c2_max), c2_c[b_starts])
        c2_b = np.where(c2_active, np.where(c2_min_first, c2_max, c2_min), c2_c[b_ends - 1])
        e_a = np.where(e_active, np.where(e_min_first, e_min, e_max), e_c[b_starts])
        e_b = np.where(e_active, np.where(e_min_first, e_max, e_min), e_c[b_ends - 1])

        t_out = np.empty(2 * k_b, dtype=np.float64)
        c1_out = np.empty(2 * k_b, dtype=np.float64)
        c2_out = np.empty(2 * k_b, dtype=np.float64)
        e_out = np.empty(2 * k_b, dtype=np.float64)

        t_out[0::2] = ta
        t_out[1::2] = tb
        c1_out[0::2] = c1_a
        c1_out[1::2] = c1_b
        c2_out[0::2] = c2_a
        c2_out[1::2] = c2_b
        e_out[0::2] = e_a
        e_out[1::2] = e_b

        keep = np.ones(2 * k_b, dtype=bool)
        keep[1::2] = (counts >= 2) & (tb > ta + 1e-15)
        if not bool(np.all(keep)):
            t_out = t_out[keep]
            c1_out = c1_out[keep]
            c2_out = c2_out[keep]
            e_out = e_out[keep]
        if len(t_out) > 1 and bool(np.any(np.diff(t_out) <= 1e-15)):
            strict = _strict_increasing_mask(t_out)
            return t_out[strict], c1_out[strict], c2_out[strict], e_out[strict]
        return t_out, c1_out, c2_out, e_out

    def __len__(self) -> int:
        extra = 2 if (self._open_active and self._open_count >= 2 and self._open_t_last > self._open_t_first + 1e-15) else (1 if self._open_active and self._open_count >= 1 else 0)
        return min(self.capacity, self._size) + extra

    def clear(self) -> None:
        self._head = 0
        self._size = 0
        self._bucket_origin_t = None
        self._reset_open_bucket()

    def last_time(self) -> float | None:
        if self._open_active and self._open_count > 0:
            return float(self._open_t_last)
        if self._size == 0:
            return None
        return float(self._times[(self._head - 1) % self.capacity])

    def last_sample(self) -> tuple[float, float, float, float] | None:
        if self._open_active and self._open_count > 0:
            return (
                float(self._open_t_last),
                float(self._open_c1_last),
                float(self._open_c2_last),
                float(self._open_ext_last),
            )
        if self._size == 0:
            return None
        idx = (self._head - 1) % self.capacity
        return (
            float(self._times[idx]),
            float(self._ch1[idx]),
            float(self._ch2[idx]),
            float(self._ext[idx]),
        )

    def append_sample(
        self, t: float, ch1: float, ch2: float = 0.0, ext: float = 0.0
    ) -> None:
        t_val = float(t)
        prev_t = self.last_time()
        if prev_t is not None:
            if t_val < prev_t - 1e-12:
                self.clear()
                prev_t = None
            elif t_val <= prev_t + 1e-15:
                return
            elif self._size >= 2 or (self._open_active and self._open_count >= 2):
                recent_dt = self._estimate_recent_dt(None)
                span_s = (
                    float(DSO_HORIZONTAL_DIVS) * self._sec_per_div
                    if (self._sec_per_div is not None and self._sec_per_div > 0.0)
                    else 0.0
                )
                gap_thresh = max(20.0 * recent_dt, 0.25 * span_s)
                if gap_thresh > 0.0 and (t_val - prev_t) > gap_thresh:
                    self.clear()
                    prev_t = None
        if self._bucket_dt <= 0.0:
            self._flush_open_bucket()
            self._commit_raw_sample(t_val, float(ch1), float(ch2), float(ext))
            return
        if not self._open_active and (
            prev_t is None or (t_val - prev_t) >= self._bucket_dt * 0.999
        ):
            self._commit_raw_sample(t_val, float(ch1), float(ch2), float(ext))
            return
        self.append_block(
            np.array([t_val], dtype=np.float64),
            np.array([float(ch1)], dtype=np.float64),
            np.array([float(ch2)], dtype=np.float64),
            np.array([float(ext)], dtype=np.float64),
        )

    def append_block(
        self,
        times: np.ndarray,
        ch1: np.ndarray,
        ch2: np.ndarray | None = None,
        ext: np.ndarray | None = None,
    ) -> None:
        t_arr = np.asarray(times, dtype=np.float64)
        c1_arr = np.asarray(ch1, dtype=np.float64)
        c2_arr = (
            np.asarray(ch2, dtype=np.float64)
            if ch2 is not None
            else np.zeros_like(c1_arr)
        )
        e_arr = (
            np.asarray(ext, dtype=np.float64)
            if ext is not None
            else np.zeros_like(c1_arr)
        )
        n = min(len(t_arr), len(c1_arr), len(c2_arr), len(e_arr))
        if n <= 0:
            return
        if len(t_arr) != n:
            t_arr = t_arr[:n]
        if len(c1_arr) != n:
            c1_arr = c1_arr[:n]
        if len(c2_arr) != n:
            c2_arr = c2_arr[:n]
        if len(e_arr) != n:
            e_arr = e_arr[:n]

        # Check internal backward reset inside the incoming block itself
        if n > 1:
            in_diffs = np.diff(t_arr)
            neg_resets = np.flatnonzero(in_diffs < -1e-12)
            if len(neg_resets) > 0:
                cut = int(neg_resets[-1]) + 1
                t_arr = t_arr[cut:]
                c1_arr = c1_arr[cut:]
                c2_arr = c2_arr[cut:]
                e_arr = e_arr[cut:]
                n = len(t_arr)
                self.clear()
                if n <= 0:
                    return

        prev_t = self.last_time()
        has_history = len(self) > 0
        is_restart = prev_t is not None and float(t_arr[0]) < prev_t - 1e-12
        if is_restart:
            self.clear()
            prev_t = None
        elif prev_t is not None and has_history:
            recent_dt = self._estimate_recent_dt(t_arr)
            span_s = (
                float(DSO_HORIZONTAL_DIVS) * self._sec_per_div
                if (self._sec_per_div is not None and self._sec_per_div > 0.0)
                else 0.0
            )
            has_reliable_dt = (n >= 2) or (self._size >= 2) or (self._open_active and self._open_count >= 2)
            if has_reliable_dt:
                gap_thresh = max(20.0 * recent_dt, 0.25 * span_s)
                if gap_thresh > 0.0 and (float(t_arr[0]) - prev_t) > gap_thresh:
                    self.clear()
                    prev_t = None
                    is_restart = True

        # Strip duplicates/non-advancing samples BEFORE any raw bypass or bucket commit
        if prev_t is not None and float(t_arr[0]) <= prev_t + 1e-15:
            keep_mask = t_arr > (prev_t + 1e-15)
            if not bool(np.any(keep_mask)):
                return
            t_arr = t_arr[keep_mask]
            c1_arr = c1_arr[keep_mask]
            c2_arr = c2_arr[keep_mask]
            e_arr = e_arr[keep_mask]
            n = len(t_arr)

        if n > 1 and bool(np.any(np.diff(t_arr) <= 1e-15)):
            strict_mask = _strict_increasing_mask(t_arr)
            t_arr = t_arr[strict_mask]
            c1_arr = c1_arr[strict_mask]
            c2_arr = c2_arr[strict_mask]
            e_arr = e_arr[strict_mask]
            n = len(t_arr)
            if n <= 0:
                return

        if self._bucket_dt <= 0.0:
            self._flush_open_bucket()
            self._commit_raw_chunk(t_arr, c1_arr, c2_arr, e_arr)
            return

        # Bypass bucketing cleanly when incoming sample spacing >= _bucket_dt
        dt_est = (
            (float(t_arr[-1] - t_arr[0]) / float(n - 1))
            if n >= 2
            else (
                (float(t_arr[0]) - prev_t)
                if (not is_restart and prev_t is not None)
                else self._bucket_dt
            )
        )
        if not self._open_active and dt_est >= self._bucket_dt * 0.999:
            self._commit_raw_chunk(t_arr, c1_arr, c2_arr, e_arr)
            return

        if self._bucket_origin_t is None:
            self._bucket_origin_t = float(t_arr[0])
        b_ids = np.floor((t_arr - self._bucket_origin_t) / self._bucket_dt).astype(
            np.int64
        )
        # Force non-decreasing bucket IDs if floating-point rounding causes an edge flip
        if len(b_ids) > 1 and bool(np.any(b_ids[1:] < b_ids[:-1])):
            b_ids = np.maximum.accumulate(b_ids)

        pos = 0
        if self._open_active:
            if int(b_ids[0]) <= self._open_bucket_id:
                split_cur = int(np.searchsorted(b_ids, self._open_bucket_id, side="right"))
                self._merge_open_bucket_from_arrays(
                    t_arr[:split_cur],
                    c1_arr[:split_cur],
                    c2_arr[:split_cur],
                    e_arr[:split_cur],
                )
                pos = split_cur
                if pos >= n:
                    return
            self._flush_open_bucket()

        t_rem = t_arr[pos:]
        c1_rem = c1_arr[pos:]
        c2_rem = c2_arr[pos:]
        e_rem = e_arr[pos:]
        b_rem = b_ids[pos:]
        last_bid = int(b_rem[-1])
        split_open = int(np.searchsorted(b_rem, last_bid, side="left"))

        if split_open > 0:
            t_comp, c1_comp, c2_comp, e_comp = self._reduce_completed_buckets(
                b_rem[:split_open],
                t_rem[:split_open],
                c1_rem[:split_open],
                c2_rem[:split_open],
                e_rem[:split_open],
            )
            if len(t_comp) > 0:
                if self._size > 0 and not is_restart:
                    last_committed = float(
                        self._times[(self._head - 1) % self.capacity]
                    )
                    if float(t_comp[0]) <= last_committed + 1e-15:
                        valid_t = t_comp > last_committed + 1e-15
                        if bool(np.any(valid_t)):
                            t_comp = t_comp[valid_t]
                            c1_comp = c1_comp[valid_t]
                            c2_comp = c2_comp[valid_t]
                            e_comp = e_comp[valid_t]
                        else:
                            t_comp = t_comp[:0]
                if len(t_comp) > 0:
                    self._commit_raw_chunk(t_comp, c1_comp, c2_comp, e_comp)

        self._start_open_bucket_from_arrays(
            last_bid,
            t_rem[split_open:],
            c1_rem[split_open:],
            c2_rem[split_open:],
            e_rem[split_open:],
        )

    def append_chunk(
        self,
        t: np.ndarray,
        ch1: np.ndarray,
        ch2: np.ndarray | None = None,
        ext: np.ndarray | None = None,
    ) -> None:
        self.append_block(t, ch1, ch2, ext)

    def set_arrays(
        self,
        t: np.ndarray,
        ch1: np.ndarray,
        ch2: np.ndarray | None = None,
        ext: np.ndarray | None = None,
    ) -> None:
        self.clear()
        t_arr = np.asarray(t, dtype=np.float64)
        c1_arr = np.asarray(ch1, dtype=np.float64)
        c2_arr = (
            np.asarray(ch2, dtype=np.float64)
            if ch2 is not None
            else np.zeros_like(c1_arr)
        )
        e_arr = (
            np.asarray(ext, dtype=np.float64)
            if ext is not None
            else np.zeros_like(c1_arr)
        )
        self._commit_raw_chunk(t_arr, c1_arr, c2_arr, e_arr)

    def ordered_arrays(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        extra_pts = self._open_bucket_points() if self._open_active else []
        n_comm = self._size
        if n_comm == 0 and not extra_pts:
            return (
                self._out_times[:0],
                self._out_ch1[:0],
                self._out_ch2[:0],
                self._out_ext[:0],
            )
        start = (self._head - n_comm) % self.capacity if n_comm > 0 else 0
        if n_comm > 0 and start + n_comm <= self.capacity and not extra_pts:
            end = start + n_comm
            return (
                self._times[start:end],
                self._ch1[start:end],
                self._ch2[start:end],
                self._ext[start:end],
            )
        if n_comm > 0:
            if start + n_comm <= self.capacity:
                end = start + n_comm
                self._out_times[:n_comm] = self._times[start:end]
                self._out_ch1[:n_comm] = self._ch1[start:end]
                self._out_ch2[:n_comm] = self._ch2[start:end]
                self._out_ext[:n_comm] = self._ext[start:end]
            else:
                first = self.capacity - start
                second = n_comm - first
                for src, dst in (
                    (self._times, self._out_times),
                    (self._ch1, self._out_ch1),
                    (self._ch2, self._out_ch2),
                    (self._ext, self._out_ext),
                ):
                    dst[:first] = src[start:]
                    dst[first:n_comm] = src[:second]
        total = n_comm
        for pt in extra_pts:
            if total > 0 and pt[0] <= self._out_times[total - 1] + 1e-15:
                continue
            self._out_times[total] = pt[0]
            self._out_ch1[total] = pt[1]
            self._out_ch2[total] = pt[2]
            self._out_ext[total] = pt[3]
            total += 1
        return (
            self._out_times[:total],
            self._out_ch1[:total],
            self._out_ch2[:total],
            self._out_ext[:total],
        )

    def snapshot(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Return contiguous chronological `(times, ch1, ch2, ext)` including open bucket."""
        return self.ordered_arrays()


def decimate_xy_minmax(
    x_norm: np.ndarray,
    y: np.ndarray,
    max_bins: int | None = None,
    *,
    max_columns: int = 600,
) -> tuple[np.ndarray, np.ndarray]:
    """Strip non-finite points and compute vectorized pixel-width min/max envelopes."""
    n = min(len(x_norm), len(y))
    if n <= 0:
        empty = np.empty(0, dtype=np.float64)
        return empty, empty
    xv = np.asarray(x_norm[:n], dtype=np.float64)
    yv = np.asarray(y[:n], dtype=np.float64)
    valid = np.isfinite(xv) & np.isfinite(yv)
    if not bool(np.all(valid)):
        xv = xv[valid]
        yv = yv[valid]
    m = len(xv)
    bins = max(1, int(max_bins) if max_bins is not None else int(max_columns))
    if m <= 2 * bins:
        return xv, yv
    n_cols = min(bins, m // 2)
    edges = np.linspace(0, m, n_cols + 1, dtype=np.int64)
    starts = edges[:-1]
    ends = np.maximum(edges[1:] - 1, starts)
    y_mins = np.minimum.reduceat(yv, starts)
    y_maxs = np.maximum.reduceat(yv, starts)
    rising = yv[ends] >= yv[starts]
    x_out = np.empty(2 * n_cols, dtype=np.float64)
    y_out = np.empty(2 * n_cols, dtype=np.float64)
    x_out[0::2] = xv[starts]
    x_out[1::2] = xv[ends]
    y_out[0::2] = np.where(rising, y_mins, y_maxs)
    y_out[1::2] = np.where(rising, y_maxs, y_mins)
    return x_out, y_out


def snap_dso_step(value: float, steps: tuple[float, ...]) -> float:
    """Snap a positive value to the nearest 1-2-5 table step."""
    val = max(float(value), steps[0])
    return min(steps, key=lambda s: abs(math.log10(s) - math.log10(val)))


def _estimate_dc_offset(times: np.ndarray, sig: np.ndarray) -> float:
    """Estimate accurate DC offset using integer periods when >= 2 crossings exist."""
    if len(sig) == 0:
        return 0.0
    if len(times) == len(sig) and len(times) >= 4:
        rises, vpp = find_rising_midpoint_crossings(times, sig)
        if vpp > 1e-12 and len(rises) >= 2:
            t0, t1 = float(rises[0]), float(rises[-1])
            dur = t1 - t0
            if dur > 1e-15:
                v0 = float(np.interp(t0, times, sig))
                v1 = float(np.interp(t1, times, sig))
                i0 = int(np.searchsorted(times, t0, side="right"))
                i1 = int(np.searchsorted(times, t1, side="left"))
                t_seg = np.concatenate(([t0], times[i0:i1], [t1]))
                v_seg = np.concatenate(([v0], sig[i0:i1], [v1]))
                integ = (
                    float(np.trapezoid(v_seg, t_seg))
                    if hasattr(np, "trapezoid")
                    else float(np.trapz(v_seg, t_seg))
                )
                return integ / dur
    return float(np.mean(sig))


def _condition_channel(
    times: np.ndarray, raw: np.ndarray, cfg: DSOChannelState
) -> np.ndarray:
    """Apply coupling (`DC`, `AC`, `GND`), invert, and 20 MHz BW smoothing."""
    arr = np.asarray(raw, dtype=np.float64)
    coupling = cfg.coupling.upper()
    if coupling == "GND":
        out = np.zeros_like(arr)
    elif coupling == "AC":
        out = arr - _estimate_dc_offset(times, arr)
    else:
        out = arr.copy()
    if cfg.invert:
        out = -out
    if cfg.bw_limit and len(out) >= 5:
        padded = np.pad(out, 2, mode="edge")
        kernel = np.array([0.1, 0.2, 0.4, 0.2, 0.1], dtype=np.float64)
        out = np.convolve(padded, kernel, mode="valid")
    return out


def _latest_contiguous_slice(
    times: np.ndarray,
    span_s: float | None = None,
) -> slice:
    """Isolate the most recent contiguous run after a restart or large pause gap."""
    n = len(times)
    if n < 2:
        return slice(0, n)
    diffs = np.diff(times)
    break_mask = diffs < -1e-12
    pos_diffs = diffs[diffs > 1e-15]
    if len(pos_diffs) > 0:
        recent_pos = pos_diffs[-min(len(pos_diffs), 256):]
        med_dt = float(np.median(recent_pos))
        span_limit = 0.5 * float(span_s) if (span_s is not None and float(span_s) > 0.0) else 0.0
        gap_limit = max(50.0 * med_dt, span_limit)
        if gap_limit > 0.0:
            break_mask = break_mask | (diffs > gap_limit)
    reset_idxs = np.flatnonzero(break_mask)
    if len(reset_idxs) == 0:
        return slice(0, n)
    return slice(int(reset_idxs[-1]) + 1, n)


def _find_edge_crossings(
    times: np.ndarray,
    trig_sig: np.ndarray,
    level_v: float,
    slope: str,
    holdoff_s: float = 0.0,
    _hyst_frac: float = 0.05,
) -> np.ndarray:
    """Return linearly interpolated crossing timestamps with noise hysteresis."""
    if len(times) < 2 or len(times) != len(trig_sig):
        return np.empty(0, dtype=np.float64)
    v_min = float(np.min(trig_sig))
    v_max = float(np.max(trig_sig))
    v_pp = v_max - v_min
    v_mid = 0.5 * (v_max + v_min)
    if v_pp < max(1e-4, 1e-5 * abs(v_mid)):
        return np.empty(0, dtype=np.float64)

    hyst = min(max(float(_hyst_frac) * v_pp, 1e-4), 0.25 * v_pp)
    low_arm = max(level_v - hyst, 0.5 * (level_v + v_min)) if level_v > v_min else level_v
    high_arm = min(level_v + hyst, 0.5 * (level_v + v_max)) if level_v < v_max else level_v

    slope_u = slope.upper()
    want_rise = slope_u in ("RISING", "EITHER")
    want_fall = slope_u in ("FALLING", "EITHER")

    a = trig_sig[:-1]
    b = trig_sig[1:]
    cand_parts: list[np.ndarray] = []
    if want_rise:
        cand_parts.append(np.flatnonzero((a < level_v) & (b >= level_v)))
    if want_fall:
        cand_parts.append(np.flatnonzero((a > level_v) & (b <= level_v)))
    if not cand_parts:
        return np.empty(0, dtype=np.float64)
    cands = cand_parts[0] if len(cand_parts) == 1 else np.sort(np.concatenate(cand_parts))
    if len(cands) == 0:
        return np.empty(0, dtype=np.float64)

    idx_arange = np.arange(len(trig_sig), dtype=np.int64)
    low_seen = (
        np.maximum.accumulate(np.where(trig_sig <= low_arm, idx_arange, -1))
        if want_rise
        else None
    )
    high_seen = (
        np.maximum.accumulate(np.where(trig_sig >= high_arm, idx_arange, -1))
        if want_fall
        else None
    )

    v0 = float(trig_sig[0])
    # Vectorized fast path for clean signals without holdoff
    if holdoff_s <= 0.0 and want_rise != want_fall:
        if want_rise and low_seen is not None:
            c0 = int(cands[0])
            armed0 = (v0 <= low_arm or v0 < level_v - 0.1 * hyst) or (int(low_seen[c0]) >= 0)
            if armed0 and (len(cands) == 1 or bool(np.all(low_seen[cands[1:]] > cands[:-1]))):
                av_arr = trig_sig[cands]
                bv_arr = trig_sig[cands + 1]
                denom_arr = bv_arr - av_arr
                with np.errstate(divide="ignore", invalid="ignore"):
                    frac_arr = np.where(
                        np.abs(denom_arr) >= 1e-15, (level_v - av_arr) / denom_arr, 0.0
                    )
                frac_arr = np.clip(frac_arr, 0.0, 1.0)
                return times[cands] + frac_arr * (times[cands + 1] - times[cands])
        elif want_fall and high_seen is not None:
            c0 = int(cands[0])
            armed0 = (v0 >= high_arm or v0 > level_v + 0.1 * hyst) or (int(high_seen[c0]) >= 0)
            if armed0 and (len(cands) == 1 or bool(np.all(high_seen[cands[1:]] > cands[:-1]))):
                av_arr = trig_sig[cands]
                bv_arr = trig_sig[cands + 1]
                denom_arr = bv_arr - av_arr
                with np.errstate(divide="ignore", invalid="ignore"):
                    frac_arr = np.where(
                        np.abs(denom_arr) >= 1e-15, (level_v - av_arr) / denom_arr, 0.0
                    )
                frac_arr = np.clip(frac_arr, 0.0, 1.0)
                return times[cands] + frac_arr * (times[cands + 1] - times[cands])

    crossings: list[float] = []
    last_t = -math.inf
    last_rise_idx: int | None = None
    last_fall_idx: int | None = None
    for idx_np in cands:
        i = int(idx_np)
        av = float(trig_sig[i])
        bv = float(trig_sig[i + 1])
        ta = float(times[i])
        tb = float(times[i + 1])
        if want_rise and av < level_v <= bv:
            ls = int(low_seen[i])  # type: ignore[index]
            if last_rise_idx is None:
                armed = (v0 <= low_arm or v0 < level_v - 0.1 * hyst) or (ls >= 0)
            else:
                armed = (i > last_rise_idx) and (ls > last_rise_idx)
            if armed:
                denom = bv - av
                frac = (
                    float(np.clip((level_v - av) / denom, 0.0, 1.0))
                    if abs(denom) >= 1e-15
                    else 0.0
                )
                tc = ta + frac * (tb - ta)
                if holdoff_s <= 0.0 or (tc - last_t) >= holdoff_s:
                    crossings.append(tc)
                    last_t = tc
                last_rise_idx = i
        if want_fall and av > level_v >= bv:
            hs = int(high_seen[i])  # type: ignore[index]
            if last_fall_idx is None:
                armed = (v0 >= high_arm or v0 > level_v + 0.1 * hyst) or (hs >= 0)
            else:
                armed = (i > last_fall_idx) and (hs > last_fall_idx)
            if armed:
                denom = bv - av
                frac = (
                    float(np.clip((level_v - av) / denom, 0.0, 1.0))
                    if abs(denom) >= 1e-15
                    else 0.0
                )
                tc = ta + frac * (tb - ta)
                if holdoff_s <= 0.0 or (tc - last_t) >= holdoff_s:
                    crossings.append(tc)
                    last_t = tc
                last_fall_idx = i

    return np.array(crossings, dtype=np.float64) if crossings else np.empty(0, dtype=np.float64)


def _estimate_freq_cascade(t_sub: np.ndarray, v_sub: np.ndarray) -> float | None:
    """Run the 3-tier Qt-free frequency cascade on a sanitized monotonic segment."""
    if len(t_sub) < 4 or len(v_sub) != len(t_sub):
        return None
    v_min = float(np.min(v_sub))
    v_max = float(np.max(v_sub))
    v_pp = v_max - v_min
    v_mid = 0.5 * (v_max + v_min)
    if v_pp < max(1e-4, 1e-4 * abs(v_mid)):
        return None
    span = float(t_sub[-1] - t_sub[0])
    if span <= 1e-15:
        return None

    # Tier 1: Hysteresis rising-edge (then falling-edge) crossings across midpoint
    rises = _find_edge_crossings(t_sub, v_sub, v_mid, "RISING", 0.0, _hyst_frac=0.15)
    if len(rises) >= 2:
        diffs = np.diff(rises)
        pos = diffs[diffs > 1e-15]
        if len(pos) > 0:
            med_p = float(np.median(pos))
            consistent = len(pos) == 1 or float(np.std(pos)) <= 0.35 * med_p
            if consistent and med_p > 1e-15 and (1.0 / med_p) >= 0.1:
                return 1.0 / med_p

    falls = _find_edge_crossings(t_sub, v_sub, v_mid, "FALLING", 0.0, _hyst_frac=0.15)
    if len(falls) >= 2:
        diffs = np.diff(falls)
        pos = diffs[diffs > 1e-15]
        if len(pos) > 0:
            med_p = float(np.median(pos))
            consistent = len(pos) == 1 or float(np.std(pos)) <= 0.35 * med_p
            if consistent and med_p > 1e-15 and (1.0 / med_p) >= 0.1:
                return 1.0 / med_p

    # Tier 2: Half-period / alternating-crossing or interior peak-to-trough fallback (~0.6-1.9 cycles)
    if len(rises) == 1 and len(falls) == 1:
        dt_half = abs(float(falls[0]) - float(rises[0]))
        if dt_half > 1e-15:
            freq = 1.0 / (2.0 * dt_half)
            if freq >= 0.1 and math.isfinite(freq):
                return freq

    total_var = float(np.sum(np.abs(np.diff(v_sub))))
    if 1.08 * v_pp <= total_var <= 2.8 * v_pp and len(rises) <= 1 and len(falls) <= 1:
        i_max = int(np.argmax(v_sub))
        i_min = int(np.argmin(v_sub))
        min_exc = 0.05 * v_pp
        max_interior = (
            0 < i_max < (len(v_sub) - 1)
            and (float(v_sub[i_max]) - float(np.min(v_sub[: i_max + 1]))) >= min_exc
            and (float(v_sub[i_max]) - float(np.min(v_sub[i_max:]))) >= min_exc
        )
        min_interior = (
            0 < i_min < (len(v_sub) - 1)
            and (float(np.max(v_sub[: i_min + 1])) - float(v_sub[i_min])) >= min_exc
            and (float(np.max(v_sub[i_min:])) - float(v_sub[i_min])) >= min_exc
        )
        if max_interior or min_interior:
            dt_half = abs(float(t_sub[i_max]) - float(t_sub[i_min]))
            if dt_half > 1e-15:
                freq = 1.0 / (2.0 * dt_half)
                if freq >= 0.1 and math.isfinite(freq):
                    return freq

    # Tier 3: Hann-windowed FFT dominant peak fallback (non-monotonic periodic waveforms)
    if len(t_sub) >= 16 and total_var >= 1.5 * v_pp:
        n_fft = min(len(t_sub), 4096)
        dt_uni = span / max(1, n_fft - 1)
        if dt_uni > 1e-15:
            diffs = np.diff(t_sub)
            if n_fft == len(t_sub) and float(np.max(np.abs(diffs - dt_uni))) <= 1e-3 * dt_uni:
                v_uni = v_sub
            else:
                t_uni = np.linspace(float(t_sub[0]), float(t_sub[-1]), n_fft, dtype=np.float64)
                v_uni = np.interp(t_uni, t_sub, v_sub)
            ac = v_uni - float(np.mean(v_uni))
            win = np.hanning(n_fft)
            mag = np.abs(np.fft.rfft(ac * win))
            if len(mag) > 5:
                freqs = np.fft.rfftfreq(n_fft, d=dt_uni)
                df = float(freqs[1] - freqs[0]) if len(freqs) > 1 else 0.0
                k = int(np.argmax(mag[2:])) + 2
                noise_floor = max(float(np.median(mag[2:])), 1e-15)
                if mag[k] > mag[k - 1] and mag[k] >= 4.0 * noise_floor and df > 0.0:
                    delta = 0.0
                    if 2 <= k < len(mag) - 1:
                        y0, y1, y2 = float(mag[k - 1]), float(mag[k]), float(mag[k + 1])
                        denom = y0 - 2.0 * y1 + y2
                        if abs(denom) > 1e-18:
                            delta = max(-0.5, min(0.5, 0.5 * (y0 - y2) / denom))
                    freq = float(freqs[k]) + delta * df
                    if freq >= 0.1 and math.isfinite(freq):
                        return freq
    return None


def estimate_signal_frequency(times: np.ndarray, values: np.ndarray) -> float | None:
    """Estimate waveform frequency (Hz) from full contiguous raw samples using a 3-tier cascade."""
    t_arr = np.asarray(times, dtype=np.float64)
    v_arr = np.asarray(values, dtype=np.float64)
    n = min(len(t_arr), len(v_arr))
    if n < 4:
        return None
    t_arr = t_arr[:n]
    v_arr = v_arr[:n]

    contig = _latest_contiguous_slice(t_arr)
    t_arr = t_arr[contig]
    v_arr = v_arr[contig]
    if len(t_arr) < 4:
        return None

    v_arr = np.clip(np.nan_to_num(v_arr, nan=0.0, posinf=1e6, neginf=-1e6), -1e6, 1e6)
    if len(t_arr) > 1 and bool(np.any(np.diff(t_arr) <= 1e-15)):
        keep = _strict_increasing_mask(t_arr)
        t_arr = t_arr[keep]
        v_arr = v_arr[keep]
        if len(t_arr) < 4:
            return None

    m = len(t_arr)
    if m > 8192:
        freq_tail = _estimate_freq_cascade(t_arr[-8192:], v_arr[-8192:])
        if freq_tail is not None:
            return freq_tail
        step = max(1, m // 8192)
        return _estimate_freq_cascade(t_arr[::step], v_arr[::step])
    return _estimate_freq_cascade(t_arr, v_arr)


def _measure_dso_channel(times: np.ndarray, sig: np.ndarray) -> DSOChannelMeasurements:
    if len(times) < 2 or len(sig) < 2:
        val = float(sig[0]) if len(sig) > 0 else 0.0
        return DSOChannelMeasurements(0.0, val, val, val, abs(val), None, None, None)
    n = min(len(times), len(sig))
    if n > 4096:
        step = (n // 4096) | 1
        t_m = times[:n:step]
        s_m = sig[:n:step]
        v_max_full = float(np.max(sig[:n]))
        v_min_full = float(np.min(sig[:n]))
    else:
        t_m = times[:n]
        s_m = sig[:n]
        v_max_full = None
        v_min_full = None
    m = measure_channel(t_m, s_m)
    v_max = v_max_full if v_max_full is not None else float(m.vmax)
    v_min = v_min_full if v_min_full is not None else float(m.vmin)
    vpp = max(0.0, v_max - v_min) if v_max_full is not None else float(m.vpp)
    vavg = float(m.vavg)
    freq = None if m.frequency_hz is None else float(m.frequency_hz)
    per = None if m.period_s is None else float(m.period_s)
    if vpp < max(1e-4, 1e-4 * abs(vavg)):
        freq = None
        per = None
    elif freq is None or freq < 1.0:
        est_f = estimate_signal_frequency(times[:n], sig[:n])
        if est_f is not None and est_f >= 0.1:
            freq = est_f
            per = 1.0 / est_f
        elif freq is not None and freq < 1.0:
            freq = None
            per = None
    return DSOChannelMeasurements(
        v_pp=vpp,
        v_max=v_max,
        v_min=v_min,
        v_avg=vavg,
        v_rms=float(m.vrms),
        freq_hz=freq,
        period_s=per,
        duty_cycle_pct=None if m.duty_cycle_pct is None else float(m.duty_cycle_pct),
    )


compute_channel_measurements = _measure_dso_channel


def compute_dso_fft(
    times: np.ndarray,
    values: np.ndarray,
    window: str = "HANN",
) -> DSOFFTResult:
    """Compute AC-coupled windowed RMS spectrum (dBV), fundamental f0, harmonics (2..5), and THD %."""
    t_arr = np.asarray(times, dtype=np.float64)
    v_arr = np.asarray(values, dtype=np.float64)
    n = len(v_arr)
    if n < 8 or len(t_arr) != n:
        empty = np.empty(0, dtype=np.float64)
        return DSOFFTResult(
            freqs_hz=empty,
            mag_dbv=empty,
            fundamental_hz=0.0,
            fundamental_dbv=-120.0,
            thd_percent=0.0,
            harmonics_dbv={},
            rbw_hz=0.0,
            nyquist_hz=0.0,
        )

    span = float(t_arr[-1] - t_arr[0])
    dt = span / max(1, n - 1)
    if dt <= 0.0:
        empty = np.empty(0, dtype=np.float64)
        return DSOFFTResult(
            freqs_hz=empty,
            mag_dbv=empty,
            fundamental_hz=0.0,
            fundamental_dbv=-120.0,
            thd_percent=0.0,
            harmonics_dbv={},
            rbw_hz=0.0,
            nyquist_hz=0.0,
        )

    # Resample onto an exact uniform grid if input times come from variable-step integration
    diffs = np.diff(t_arr)
    if np.any(diffs <= 0.0) or float(np.max(np.abs(diffs - dt))) > 1e-3 * dt:
        t_uni = np.linspace(float(t_arr[0]), float(t_arr[-1]), n, dtype=np.float64)
        v_uni = np.interp(t_uni, t_arr, v_arr)
    else:
        v_uni = v_arr

    ac = v_uni - float(np.mean(v_uni))
    w_u = str(window or "HANN").strip().upper()
    if w_u == "HAMMING":
        win = np.hamming(n)
        lobe_r = 2
    elif w_u == "BLACKMAN":
        win = np.blackman(n)
        lobe_r = 3
    elif w_u in ("RECT", "RECTANGLE"):
        win = np.ones(n, dtype=np.float64)
        lobe_r = 1
    else:
        win = np.hanning(n)
        lobe_r = 2

    w_sum = max(float(np.sum(win)), 1e-12)
    w_sq_sum = max(float(np.sum(win * win)), 1e-12)
    spec = np.fft.rfft(ac * win)
    mag_vrms = np.abs(spec) * (math.sqrt(2.0) / w_sum)
    if len(mag_vrms) > 0:
        mag_vrms[0] *= 0.5
    mag_dbv = 20.0 * np.log10(np.maximum(mag_vrms, 1e-6))
    freqs = np.fft.rfftfreq(n, d=dt)
    nyquist_hz = 0.5 / dt
    df = float(freqs[1] - freqs[0]) if len(freqs) > 1 else 0.0
    enbw_bins = (float(n) * w_sq_sum) / (w_sum * w_sum)
    rbw_hz = enbw_bins * df

    if len(mag_vrms) <= 2:
        return DSOFFTResult(
            freqs_hz=freqs,
            mag_dbv=mag_dbv,
            fundamental_hz=0.0,
            fundamental_dbv=-120.0,
            thd_percent=0.0,
            harmonics_dbv={},
            rbw_hz=rbw_hz,
            nyquist_hz=nyquist_hz,
        )

    peak_idx = int(np.argmax(mag_vrms[1:]) + 1)
    if mag_vrms[peak_idx] <= 1e-8:
        return DSOFFTResult(
            freqs_hz=freqs,
            mag_dbv=mag_dbv,
            fundamental_hz=0.0,
            fundamental_dbv=-120.0,
            thd_percent=0.0,
            harmonics_dbv={},
            rbw_hz=rbw_hz,
            nyquist_hz=nyquist_hz,
        )

    delta = 0.0
    if 1 <= peak_idx < len(mag_vrms) - 1:
        y0 = float(mag_vrms[peak_idx - 1])
        y1 = float(mag_vrms[peak_idx])
        y2 = float(mag_vrms[peak_idx + 1])
        denom = y0 - 2.0 * y1 + y2
        if abs(denom) > 1e-18:
            delta = max(-0.5, min(0.5, 0.5 * (y0 - y2) / denom))
    fundamental_hz = max(0.0, float(freqs[peak_idx]) + delta * df)

    def _band_vrms(center_idx: int, min_bin: int = 1) -> float:
        lo = max(min_bin, center_idx - lobe_r)
        hi = min(len(spec) - 1, center_idx + lobe_r)
        if lo > hi:
            return 0.0
        p_sum = 0.0
        for b in range(lo, hi + 1):
            weight = 1.0 if (b == len(spec) - 1 and (n % 2 == 0)) else 2.0
            p_sum += weight * float(abs(spec[b]) ** 2)
        return math.sqrt(max(p_sum / (float(n) * w_sq_sum), 0.0))

    v1_rms = _band_vrms(peak_idx, min_bin=1)
    fundamental_dbv = 20.0 * math.log10(max(v1_rms, 1e-6))

    harmonics_dbv: dict[int, float] = {}
    harm_sq_sum = 0.0
    fund_hi = peak_idx + lobe_r
    for h in (2, 3, 4, 5):
        f_h = h * fundamental_hz
        if f_h <= 0.0 or f_h >= nyquist_hz or df <= 0.0:
            continue
        k_guess = int(round(f_h / df))
        lo_s = max(fund_hi + 1, k_guess - 2)
        hi_s = min(len(mag_vrms) - 1, k_guess + 2)
        if lo_s > hi_s:
            continue
        rel = int(np.argmax(mag_vrms[lo_s : hi_s + 1]))
        kh = lo_s + rel
        vh_rms = _band_vrms(kh, min_bin=fund_hi + 1)
        harmonics_dbv[h] = 20.0 * math.log10(max(vh_rms, 1e-6))
        harm_sq_sum += vh_rms * vh_rms

    thd_percent = (100.0 * math.sqrt(harm_sq_sum) / max(v1_rms, 1e-12)) if v1_rms > 1e-8 else 0.0
    return DSOFFTResult(
        freqs_hz=freqs,
        mag_dbv=mag_dbv,
        fundamental_hz=fundamental_hz,
        fundamental_dbv=fundamental_dbv,
        thd_percent=thd_percent,
        harmonics_dbv=harmonics_dbv,
        rbw_hz=rbw_hz,
        nyquist_hz=nyquist_hz,
    )


def _compute_fft_trace(
    times: np.ndarray, sig: np.ndarray, window_name: str = "HANNING"
) -> tuple[np.ndarray, np.ndarray, float | None]:
    """Compute AC-coupled windowed magnitude spectrum in dBV and parabolic peak frequency."""
    res = compute_dso_fft(times, sig, window=window_name)
    peak_hz = res.fundamental_hz if res.fundamental_hz > 0.0 else None
    return res.freqs_hz, res.mag_dbv, peak_hz


def _build_cursor_readout(cursors: DSOCursorState) -> DSOCursorReadout:
    dv = float(cursors.v2 - cursors.v1)
    dt = float(cursors.t2 - cursors.t1)
    inv_dt = (1.0 / abs(dt)) if abs(dt) > 1e-15 else None
    return DSOCursorReadout(
        mode=cursors.cursor_mode.upper(),
        source=cursors.cursor_source.upper(),
        v1=float(cursors.v1),
        v2=float(cursors.v2),
        t1=float(cursors.t1),
        t2=float(cursors.t2),
        delta_v=dv,
        delta_t=dt,
        inv_delta_t_hz=inv_dt,
    )


def compute_set_to_50_percent(signal: np.ndarray) -> float:
    """Return 50% midpoint `(max + min) / 2.0` of `signal`."""
    arr = np.asarray(signal, dtype=np.float64)
    if len(arr) == 0:
        return 0.0
    mid = 0.5 * (float(np.max(arr)) + float(np.min(arr)))
    return 0.0 if abs(mid) < 1e-12 else mid


def reset_default_setup() -> DSOState:
    """Restore factory default DSO-1062D configuration."""
    return DSOState()


def save_setup_json(state: DSOState) -> str:
    """Serialize `DSOState` cleanly to JSON for setup Save / `.circ` persistence."""
    return json.dumps(asdict(state), sort_keys=True, indent=2)


def recall_setup_json(text: str) -> DSOState:
    """Deserialize JSON produced by `save_setup_json` back into a `DSOState`."""
    if not text or not str(text).strip():
        return DSOState()
    raw: dict[str, Any] = json.loads(text)
    if not isinstance(raw, dict):
        raise ValueError("DSO setup JSON must decode to an object.")

    def _merge(cls: type[Any], payload: Any) -> Any:
        inst = cls()
        if isinstance(payload, dict):
            for k, v in payload.items():
                if hasattr(inst, k):
                    setattr(inst, k, v)
        return inst

    return DSOState(
        ch1=_merge(DSOChannelState, raw.get("ch1")),
        ch2=_merge(DSOChannelState, raw.get("ch2")),
        math=_merge(DSOMathState, raw.get("math")),
        horizontal=_merge(DSOHorizontalState, raw.get("horizontal")),
        trigger=_merge(DSOTriggerState, raw.get("trigger")),
        acquire=_merge(DSOAcquireState, raw.get("acquire")),
        display=_merge(DSODisplayState, raw.get("display")),
        cursors=_merge(DSOCursorState, raw.get("cursors")),
        running=bool(raw.get("running", True)),
        auto_measure_enabled=bool(raw.get("auto_measure_enabled", True)),
    )


def _auto_scale_channel(raw: np.ndarray, cfg: DSOChannelState) -> DSOChannelState:
    updated = copy.deepcopy(cfg)
    arr = np.asarray(raw, dtype=np.float64)
    if len(arr) == 0:
        return updated
    v_min = float(np.min(arr))
    v_max = float(np.max(arr))
    v_pp = v_max - v_min
    v_mid = 0.5 * (v_max + v_min)
    if v_pp <= 1e-6:
        v_div = 2.0
        for cand in DSO_VOLTS_PER_DIV:
            if abs(v_mid) / cand <= 3.5:
                v_div = cand
                break
        updated.volts_per_div = v_div
        updated.position_div = max(-4.0, min(4.0, -v_mid / v_div))
        return updated

    chosen = DSO_VOLTS_PER_DIV[-1]
    for cand in DSO_VOLTS_PER_DIV:
        span_ok = (v_pp / cand) <= 6.05
        center_ok = abs(v_mid / cand) <= 3.8
        if span_ok and center_ok:
            chosen = cand
            break
    updated.volts_per_div = chosen
    if abs(v_mid) <= 0.1 * max(v_pp, 1e-6):
        updated.position_div = 0.0
    else:
        pos = -v_mid / chosen
        updated.position_div = max(-4.0, min(4.0, round(pos * 20.0) / 20.0))
    return updated


def format_dso_scale_value(value: float, unit: str = "") -> str:
    """Format a DSO scale/step value in clean engineering units with zero scientific notation."""
    if not np.isfinite(value):
        return f"{value} {unit}".strip()
    if abs(value) < 1e-12:
        return f"0 {unit}".strip() if unit else "0"
    sign = "-" if value < 0 else ""
    mag = abs(float(value))
    prefixes: tuple[tuple[float, str], ...] = (
        (1e9, "G"),
        (1e6, "M"),
        (1e3, "k"),
        (1.0, ""),
        (1e-3, "m"),
        (1e-6, "u"),
        (1e-9, "n"),
        (1e-12, "p"),
    )
    chosen_scale = 1e-12
    chosen_prefix = "p"
    for scale, prefix in prefixes:
        if mag >= scale * (1.0 - 1e-9):
            chosen_scale = scale
            chosen_prefix = prefix
            break
    scaled = mag / chosen_scale
    if abs(scaled - round(scaled)) < 1e-6:
        num_str = str(int(round(scaled)))
    else:
        num_str = f"{scaled:.3f}".rstrip("0").rstrip(".")
    unit_str = f"{chosen_prefix}{unit}".strip()
    return f"{sign}{num_str} {unit_str}" if unit_str else f"{sign}{num_str}"


def _choose_optimal_sec_per_div(freq_hz: float) -> float:
    """Pick the standard 1-2-5 SEC/DIV step showing ~3 full cycles across 12 divisions."""
    f = float(freq_hz)
    if not math.isfinite(f) or f <= 0.0:
        return 5e-3
    target_sec_div = 3.0 / (float(DSO_HORIZONTAL_DIVS) * f)
    best_ideal = [
        s for s in DSO_SEC_PER_DIV if 2.0 <= float(DSO_HORIZONTAL_DIVS) * s * f <= 5.0
    ]
    if best_ideal:
        return min(
            best_ideal,
            key=lambda s: abs(math.log10((float(DSO_HORIZONTAL_DIVS) * s * f) / 3.0)),
        )
    wider = [
        s for s in DSO_SEC_PER_DIV if 1.5 <= float(DSO_HORIZONTAL_DIVS) * s * f <= 6.0
    ]
    if wider:
        return min(
            wider,
            key=lambda s: abs(math.log10((float(DSO_HORIZONTAL_DIVS) * s * f) / 3.0)),
        )
    return snap_dso_step(target_sec_div, DSO_SEC_PER_DIV)


def auto_set_dso(
    times: np.ndarray,
    ch1_raw: np.ndarray,
    ch2_raw: np.ndarray,
    state: DSOState,
    *,
    source_freq_hint_hz: float | None = None,
) -> DSOState:
    """Compute ideal V/div, vertical centering, optimal 1-2-5 sec/div (2-5 cycles), and 50% trigger."""
    t_arr = np.asarray(times, dtype=np.float64)
    c1 = np.asarray(ch1_raw, dtype=np.float64)
    c2 = np.asarray(ch2_raw, dtype=np.float64)
    if len(t_arr) >= 2:
        contig = _latest_contiguous_slice(t_arr)
        t_arr = t_arr[contig]
        c1 = c1[contig] if len(c1) >= contig.stop else c1
        c2 = c2[contig] if len(c2) >= contig.stop else c2

    new_state = copy.deepcopy(state)
    new_state.ch1 = _auto_scale_channel(c1, new_state.ch1)
    new_state.ch2 = _auto_scale_channel(c2, new_state.ch2)

    active = c1 if (new_state.ch1.enabled and (len(c1) > 0 and np.ptp(c1) > 1e-6)) else c2
    active_name = "CH1" if active is c1 else "CH2"
    if len(active) == 0:
        active = c1
        active_name = "CH1"

    new_state.trigger.source = active_name
    new_state.trigger.slope = "RISING"
    new_state.trigger.mode = "AUTO"
    v_pp_active = float(np.ptp(active)) if len(active) > 0 else 0.0
    mid = compute_set_to_50_percent(active)
    if v_pp_active > 0.0 and abs(mid) < 0.02 * v_pp_active:
        mid = 0.0
    new_state.trigger.level_v = mid

    detected_freq: float | None = None
    if len(t_arr) >= 4 and len(active) == len(t_arr) and v_pp_active > 1e-6:
        detected_freq = estimate_signal_frequency(t_arr, active)
    if (
        detected_freq is None
        and source_freq_hint_hz is not None
        and math.isfinite(float(source_freq_hint_hz))
        and float(source_freq_hint_hz) > 0.0
    ):
        detected_freq = float(source_freq_hint_hz)

    if detected_freq is not None and detected_freq > 0.0:
        new_state.horizontal.sec_per_div = _choose_optimal_sec_per_div(detected_freq)
    elif len(t_arr) >= 4 and len(active) == len(t_arr) and v_pp_active > 1e-6:
        # Never shrink into microseconds on an unmeasured startup ramp
        new_state.horizontal.sec_per_div = max(float(state.horizontal.sec_per_div), 5e-3)
    new_state.horizontal.position_s = 0.0
    new_state.running = True
    return new_state


compute_auto_set = auto_set_dso


def _hold_prev_frame(
    prev_frame: DSOFrame,
    cursor_ro: DSOCursorReadout,
    *,
    triggered: bool,
    trigger_status: str,
    trig_freq_hz: float | None = None,
) -> DSOFrame:
    """Return a copy of `prev_frame` with updated live status and cursor readout."""
    return DSOFrame(
        times_rel_s=prev_frame.times_rel_s,
        ch1_v=prev_frame.ch1_v,
        ch2_v=prev_frame.ch2_v,
        math_v=prev_frame.math_v,
        fft_freqs_hz=prev_frame.fft_freqs_hz,
        fft_mag_db=prev_frame.fft_mag_db,
        fft_peak_hz=prev_frame.fft_peak_hz,
        triggered=triggered,
        trigger_status=trigger_status,
        trigger_time_s=prev_frame.trigger_time_s,
        trig_freq_hz=prev_frame.trig_freq_hz if trig_freq_hz is None else trig_freq_hz,
        captured_single=False,
        ch1_meas=prev_frame.ch1_meas,
        ch2_meas=prev_frame.ch2_meas,
        cursor_readout=cursor_ro,
        persistence_traces=prev_frame.persistence_traces,
        t_left_s=prev_frame.t_left_s,
        t_right_s=prev_frame.t_right_s,
        span_s=prev_frame.span_s,
        x_norm=prev_frame.x_norm,
        roll_mode=prev_frame.roll_mode,
        fft=prev_frame.fft,
    )


def process_dso_capture(
    times: np.ndarray,
    ch1_raw: np.ndarray,
    ch2_raw: np.ndarray,
    ext_raw: np.ndarray | None,
    state: DSOState,
    *,
    prev_frame: DSOFrame | None = None,
    live_streaming: bool = False,
    compute_measurements: bool = True,
    compute_fft: bool = True,
) -> DSOFrame:
    """Process raw captured voltages into a full `DSOFrame` per current `DSOState`."""
    t_arr = np.asarray(times, dtype=np.float64)
    c1_in = np.asarray(ch1_raw, dtype=np.float64)
    c2_in = np.asarray(ch2_raw, dtype=np.float64)
    cursor_ro = _build_cursor_readout(state.cursors)

    # Hold existing trace when stopped and not manually forced
    forced = bool(state.trigger.forced)
    if forced:
        state.trigger.forced = False

    if not state.running and not forced and prev_frame is not None:
        if not state.trigger.single_armed:
            return _hold_prev_frame(
                prev_frame, cursor_ro, triggered=False, trigger_status="Stop"
            )

    # Guard against short/empty live buffers overwriting an existing valid waveform during rapid toggles
    if prev_frame is not None and len(prev_frame.ch1_v) >= 16 and len(t_arr) < 16:
        return _hold_prev_frame(
            prev_frame,
            cursor_ro,
            triggered=prev_frame.triggered,
            trigger_status="Stop" if not state.running else prev_frame.trigger_status,
        )

    eff_sec_div = (
        state.horizontal.zoom_sec_per_div
        if state.horizontal.zoom_enabled
        else state.horizontal.sec_per_div
    )
    span_s = max(float(eff_sec_div) * float(DSO_HORIZONTAL_DIVS), 1e-12)
    half_span = 0.5 * span_s
    pos_s = float(state.horizontal.position_s)
    pre_span = half_span + pos_s
    post_span = span_s - pre_span

    contig = _latest_contiguous_slice(t_arr, span_s=span_s)
    t_arr = t_arr[contig]
    c1_in = np.clip(np.nan_to_num(c1_in[contig], nan=0.0, posinf=1e6, neginf=-1e6), -1e6, 1e6)
    c2_in = np.clip(np.nan_to_num(c2_in[contig], nan=0.0, posinf=1e6, neginf=-1e6), -1e6, 1e6)
    ext_in_sliced = (
        np.asarray(ext_raw, dtype=np.float64)[contig]
        if ext_raw is not None
        else None
    )

    if len(t_arr) > 1 and bool(np.any(np.diff(t_arr) <= 1e-15)):
        keep_mono = _strict_increasing_mask(t_arr)
        t_arr = t_arr[keep_mono]
        c1_in = c1_in[keep_mono]
        c2_in = c2_in[keep_mono]
        if ext_in_sliced is not None:
            ext_in_sliced = ext_in_sliced[keep_mono]

    ch1_cond = _condition_channel(t_arr, c1_in, state.ch1)
    ch2_cond = _condition_channel(t_arr, c2_in, state.ch2)

    trig_src_name = state.trigger.source.upper()
    if trig_src_name == "CH2":
        trig_base = ch2_cond
    elif trig_src_name == "EXT":
        ext_in = (
            ext_in_sliced
            if ext_in_sliced is not None
            else np.zeros_like(c1_in)
        )
        trig_base = np.clip(
            np.nan_to_num(ext_in, nan=0.0, posinf=1e6, neginf=-1e6), -1e6, 1e6
        )
    else:
        trig_base = ch1_cond

    if state.trigger.coupling.upper() == "AC":
        trig_sig = trig_base - _estimate_dc_offset(t_arr, trig_base)
    else:
        trig_sig = trig_base

    crossings = _find_edge_crossings(
        t_arr,
        trig_sig,
        state.trigger.level_v,
        state.trigger.slope,
        state.trigger.holdoff_s,
    )

    need_meas = bool(compute_measurements or prev_frame is None)
    trig_freq_hz: float | None = None
    if need_meas and len(crossings) >= 2:
        diffs = np.diff(crossings)
        pos_diffs = diffs[diffs > 1e-15]
        if len(pos_diffs) > 0:
            med_p = float(np.median(pos_diffs))
            valid_p = pos_diffs[pos_diffs <= 2.5 * med_p]
            mean_p = float(np.mean(valid_p)) if len(valid_p) > 0 else med_p
            if mean_p > 1e-15 and (1.0 / mean_p) >= 1.0:
                trig_freq_hz = 1.0 / mean_p

    t0 = float(t_arr[0]) if len(t_arr) > 0 else 0.0
    t_end = float(t_arr[-1]) if len(t_arr) > 0 else 0.0
    t_mid = 0.5 * (t0 + t_end)

    trig_mode = state.trigger.mode.upper()
    has_crossing = len(crossings) > 0
    captured_single = False
    single_anchor_t: float | None = None

    if forced:
        triggered = True
        trigger_status = "Trig'd"
    elif trig_mode == "SINGLE":
        if not state.trigger.single_armed:
            if prev_frame is not None:
                return _hold_prev_frame(
                    prev_frame, cursor_ro, triggered=False, trigger_status="Stop"
                )
            triggered = False
            trigger_status = "Stop"
        elif has_crossing:
            single_anchor_t = float(crossings[0])
            cand_right = single_anchor_t + post_span
            triggered = True
            trigger_status = "Trig'd"
            if (not live_streaming) or (t_end >= cand_right - 1e-9):
                captured_single = True
                state.trigger.single_armed = False
                state.running = False
        else:
            triggered = False
            trigger_status = "Wait"
    elif trig_mode == "NORMAL":
        if has_crossing:
            triggered = True
            trigger_status = "Trig'd"
        else:
            if prev_frame is not None:
                return _hold_prev_frame(
                    prev_frame,
                    cursor_ro,
                    triggered=prev_frame.triggered,
                    trigger_status="Trig'd" if prev_frame.triggered else "Wait",
                    trig_freq_hz=prev_frame.trig_freq_hz if prev_frame.triggered else trig_freq_hz,
                )
            triggered = False
            trigger_status = "Wait"
    else:  # AUTO
        if has_crossing:
            triggered = True
            trigger_status = "Trig'd"
        else:
            triggered = False
            trigger_status = "Auto"

    if captured_single:
        need_meas = True

    # Roll mode applies ONLY in AUTO mode (slow >= 100 ms/div or free-run untriggered AUTO)
    is_roll_mode = (trig_mode == "AUTO") and (
        (eff_sec_div >= 0.1 and not forced) or (not has_crossing and not forced)
    )

    if is_roll_mode:
        if (
            live_streaming
            and not forced
            and trig_mode == "AUTO"
            and eff_sec_div < 0.1
            and prev_frame is not None
            and prev_frame.triggered
            and (t_end - t0) < min(span_s, 0.05)
        ):
            return _hold_prev_frame(
                prev_frame, cursor_ro, triggered=True, trigger_status="Trig'd"
            )
        trigger_time_s: float | None = float(crossings[-1]) if has_crossing else None
        t_right = t_end
        t_left = t_right - span_s
        t_ref = 0.5 * (t_left + t_right)
    else:
        if single_anchor_t is not None:
            trigger_time_s = single_anchor_t
        elif has_crossing:
            latest_ok: float | None = None
            has_complete_post = False
            for cand_t in reversed(crossings):
                c_val = float(cand_t)
                if (c_val - pre_span) >= (t0 - 1e-12) and (c_val + post_span) <= (t_end + 1e-12):
                    latest_ok = c_val
                    has_complete_post = True
                    break
            if latest_ok is None:
                for cand_t in reversed(crossings):
                    c_val = float(cand_t)
                    if (c_val + post_span) <= (t_end + 1e-12):
                        latest_ok = c_val
                        has_complete_post = True
                        break
            if latest_ok is None:
                if (
                    live_streaming
                    and not forced
                    and trig_mode == "AUTO"
                    and eff_sec_div < 0.1
                    and prev_frame is not None
                    and prev_frame.triggered
                    and (t_end - t0) < min(span_s, 0.05)
                    and not has_complete_post
                ):
                    return _hold_prev_frame(
                        prev_frame, cursor_ro, triggered=True, trigger_status="Trig'd"
                    )
                latest_ok = float(crossings[-1])
            trigger_time_s = latest_ok
        elif forced:
            trigger_time_s = (
                max(t0 + half_span, t_end - half_span)
                if (t_end - t0) >= span_s
                else t_mid
            )
        else:
            trigger_time_s = None

        if (
            trig_mode == "NORMAL"
            and trigger_time_s is not None
            and prev_frame is not None
            and prev_frame.triggered
            and prev_frame.trigger_time_s is not None
            and trigger_time_s <= prev_frame.trigger_time_s + 1e-9
            and len(prev_frame.x_norm) > 0
            and float(prev_frame.x_norm[-1]) >= 1.0 - 1e-3
            and t0 > prev_frame.t_left_s + 1e-9
        ):
            return _hold_prev_frame(
                prev_frame, cursor_ro, triggered=True, trigger_status="Trig'd"
            )

        if trigger_time_s is not None:
            t_ref = trigger_time_s - pos_s
            t_left = t_ref - half_span
            t_right = t_left + span_s
        else:
            # Waiting for NORMAL/SINGLE trigger -> show trailing edge without stretching
            t_right = t_end
            t_left = t_right - span_s
            t_ref = 0.5 * (t_left + t_right)

    if len(t_arr) > 0:
        i_start = int(np.searchsorted(t_arr, t_left - 1e-12, side="left"))
        i_end = int(np.searchsorted(t_arr, t_right + 1e-12, side="right"))
        if i_end > i_start:
            t_win = t_arr[i_start:i_end]
            ch1_win = ch1_cond[i_start:i_end]
            ch2_win = ch2_cond[i_start:i_end]
            if (
                i_start > 0
                and len(t_win) > 0
                and t_arr[0] < t_left
                and t_win[0] > t_left + 1e-12
            ):
                ta_b, tb_b = float(t_arr[i_start - 1]), float(t_win[0])
                frac_b = (t_left - ta_b) / max(tb_b - ta_b, 1e-18)
                c1_b = float(ch1_cond[i_start - 1]) + frac_b * (
                    float(ch1_win[0]) - float(ch1_cond[i_start - 1])
                )
                c2_b = float(ch2_cond[i_start - 1]) + frac_b * (
                    float(ch2_win[0]) - float(ch2_cond[i_start - 1])
                )
                t_win = np.concatenate(([t_left], t_win))
                ch1_win = np.concatenate(([c1_b], ch1_win))
                ch2_win = np.concatenate(([c2_b], ch2_win))
            if (
                i_end < len(t_arr)
                and len(t_win) > 0
                and t_arr[-1] > t_right
                and t_win[-1] < t_right - 1e-12
            ):
                ta_e, tb_e = float(t_win[-1]), float(t_arr[i_end])
                frac_e = (t_right - ta_e) / max(tb_e - ta_e, 1e-18)
                c1_e = float(ch1_win[-1]) + frac_e * (
                    float(ch1_cond[i_end]) - float(ch1_win[-1])
                )
                c2_e = float(ch2_win[-1]) + frac_e * (
                    float(ch2_cond[i_end]) - float(ch2_win[-1])
                )
                t_win = np.concatenate((t_win, [t_right]))
                ch1_win = np.concatenate((ch1_win, [c1_e]))
                ch2_win = np.concatenate((ch2_win, [c2_e]))
        else:
            t_win = t_arr
            ch1_win = ch1_cond
            ch2_win = ch2_cond
    else:
        t_win = t_arr
        ch1_win = ch1_cond
        ch2_win = ch2_cond

    # Exponential / cumulative running average in AVERAGE acquisition mode
    if (
        state.acquire.acq_mode.upper() == "AVERAGE"
        and prev_frame is not None
        and len(prev_frame.ch1_v) == len(ch1_win)
        and len(ch1_win) > 0
    ):
        alpha = 1.0 / max(1, int(state.acquire.avg_count))
        ch1_win = (1.0 - alpha) * prev_frame.ch1_v + alpha * ch1_win
        ch2_win = (1.0 - alpha) * prev_frame.ch2_v + alpha * ch2_win

    times_rel = t_win - t_ref
    x_norm = (
        np.clip((t_win - t_left) / span_s, 0.0, 1.0)
        if len(t_win) > 0
        else np.empty(0, dtype=np.float64)
    )

    # Math trace
    op = state.math.operation.upper()
    if op == "CH1+CH2":
        math_v = ch1_win + ch2_win
    elif op == "CH1*CH2":
        math_v = ch1_win * ch2_win
    elif op == "CH1/CH2":
        denom = np.where(np.abs(ch2_win) > 1e-6, ch2_win, np.where(ch2_win >= 0.0, 1e-6, -1e-6))
        math_v = ch1_win / denom
    else:
        math_v = ch1_win - ch2_win

    if state.math.enabled:
        if not compute_fft and prev_frame is not None and prev_frame.fft is not None:
            fft_res = prev_frame.fft
            fft_freqs = prev_frame.fft_freqs_hz
            fft_db = prev_frame.fft_mag_db
            fft_peak = prev_frame.fft_peak_hz
        else:
            fft_sig = ch2_cond if state.math.fft_source.upper() == "CH2" else ch1_cond
            if len(t_arr) > 8192:
                fft_t = t_arr[-8192:]
                fft_sig = fft_sig[-8192:]
            else:
                fft_t = t_arr
            fft_res = compute_dso_fft(
                fft_t, fft_sig, window=state.math.fft_window
            )
            fft_freqs = fft_res.freqs_hz
            fft_db = fft_res.mag_dbv
            fft_peak = fft_res.fundamental_hz if fft_res.fundamental_hz > 0.0 else None
    else:
        empty_fft = np.empty(0, dtype=np.float64)
        fft_res = None
        fft_freqs, fft_db, fft_peak = empty_fft, empty_fft, None

    if not need_meas and prev_frame is not None:
        ch1_meas = prev_frame.ch1_meas
        ch2_meas = prev_frame.ch2_meas
        trig_freq_hz = prev_frame.trig_freq_hz
    else:
        ch1_meas = _measure_dso_channel(t_win, ch1_win)
        ch2_meas = _measure_dso_channel(t_win, ch2_win)
        if ch1_meas.freq_hz is None and len(t_arr) >= 8:
            f1_full = estimate_signal_frequency(t_arr, ch1_cond)
            if f1_full is not None and f1_full > 0.0:
                ch1_meas = DSOChannelMeasurements(
                    v_pp=ch1_meas.v_pp,
                    v_max=ch1_meas.v_max,
                    v_min=ch1_meas.v_min,
                    v_avg=ch1_meas.v_avg,
                    v_rms=ch1_meas.v_rms,
                    freq_hz=f1_full,
                    period_s=1.0 / f1_full,
                    duty_cycle_pct=ch1_meas.duty_cycle_pct,
                )
        if ch2_meas.freq_hz is None and len(t_arr) >= 8:
            f2_full = estimate_signal_frequency(t_arr, ch2_cond)
            if f2_full is not None and f2_full > 0.0:
                ch2_meas = DSOChannelMeasurements(
                    v_pp=ch2_meas.v_pp,
                    v_max=ch2_meas.v_max,
                    v_min=ch2_meas.v_min,
                    v_avg=ch2_meas.v_avg,
                    v_rms=ch2_meas.v_rms,
                    freq_hz=f2_full,
                    period_s=1.0 / f2_full,
                    duty_cycle_pct=ch2_meas.duty_cycle_pct,
                )

        win_crossings = (
            crossings[(crossings >= t_left - 1e-12) & (crossings <= t_right + 1e-12)]
            if len(crossings) >= 2
            else np.empty(0, dtype=np.float64)
        )
        if len(win_crossings) >= 2:
            w_diffs = np.diff(win_crossings)
            w_pos = w_diffs[w_diffs > 1e-15]
            if len(w_pos) > 0:
                mean_wp = float(np.mean(w_pos))
                if mean_wp > 1e-15 and (1.0 / mean_wp) >= 1.0:
                    trig_freq_hz = 1.0 / mean_wp

        if trig_src_name == "CH1" and ch1_meas.freq_hz is not None and (trig_freq_hz is None or len(win_crossings) < 3):
            trig_freq_hz = ch1_meas.freq_hz
        elif trig_src_name == "CH2" and ch2_meas.freq_hz is not None and (trig_freq_hz is None or len(win_crossings) < 3):
            trig_freq_hz = ch2_meas.freq_hz
        elif trig_src_name == "EXT" and trig_freq_hz is None and len(t_arr) >= 8:
            trig_freq_hz = estimate_signal_frequency(t_arr, trig_sig)
        elif trig_freq_hz is None:
            trig_freq_hz = (
                ch2_meas.freq_hz if trig_src_name == "CH2" else ch1_meas.freq_hz
            )

    pers_traces: tuple[tuple[np.ndarray, np.ndarray], ...] = ()
    if state.display.persistence:
        hist = list(prev_frame.persistence_traces) if prev_frame is not None else []
        hist.append((ch1_win.copy(), ch2_win.copy()))
        pers_traces = tuple(hist[-5:])

    return DSOFrame(
        times_rel_s=times_rel,
        ch1_v=ch1_win,
        ch2_v=ch2_win,
        math_v=math_v,
        fft_freqs_hz=fft_freqs,
        fft_mag_db=fft_db,
        fft_peak_hz=fft_peak,
        fft=fft_res,
        triggered=triggered,
        trigger_status=trigger_status,
        trigger_time_s=trigger_time_s,
        trig_freq_hz=trig_freq_hz,
        captured_single=captured_single,
        ch1_meas=ch1_meas,
        ch2_meas=ch2_meas,
        cursor_readout=cursor_ro,
        persistence_traces=pers_traces,
        t_left_s=t_left,
        t_right_s=t_right,
        span_s=span_s,
        x_norm=x_norm,
        roll_mode=is_roll_mode,
    )
