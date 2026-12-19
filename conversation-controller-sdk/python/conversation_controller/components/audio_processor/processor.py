"""Pure-Python baseline AudioPreprocessor for 16-bit PCM frames (Design Section 11)."""

from __future__ import annotations

from array import array
from collections import deque
import math
from typing import Sequence

from pydantic import BaseModel, ConfigDict, Field


class AudioFormat(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    sample_rate: int = Field(default=16000, ge=8000, le=48000)
    channels: int = Field(default=1, ge=1, le=2)
    encoding: str = Field(default="int16", pattern="^int16$")
    frame_duration_ms: int = Field(default=20, ge=5, le=100)


class AudioFeatures(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    rms: float = Field(ge=0.0, le=1.0)
    peak: float = Field(ge=0.0, le=1.0)
    clipping_rate: float = Field(ge=0.0, le=1.0)
    zero_crossing_rate: float = Field(ge=0.0, le=1.0)
    energy_delta: float
    is_low_volume: bool
    frame_dropped_before: bool
    sample_count: int = Field(ge=0)
    presentation_ts_ms: int = Field(ge=0)


class AudioPreprocessor:
    """Extracts time-domain & quality features over a bounded ring buffer of PCM frames."""

    def __init__(
        self,
        *,
        audio_format: AudioFormat | None = None,
        ring_buffer_frames: int = 50,
        low_volume_rms_threshold: float = 0.01,
        clipping_sample_threshold: int = 32700,
    ) -> None:
        self.format = audio_format or AudioFormat()
        self._rms_history: deque[float] = deque(maxlen=ring_buffer_frames)
        self._last_pts_ms: int | None = None
        self._low_volume_threshold = low_volume_rms_threshold
        self._clipping_threshold = clipping_sample_threshold
        self.dropped_frame_count: int = 0

    def process_pcm_bytes(self, pcm_bytes: bytes, *, presentation_ts_ms: int) -> AudioFeatures:
        if len(pcm_bytes) % 2 != 0:
            raise ValueError("int16 PCM byte buffer length must be even")
        samples = array("h")
        samples.frombytes(pcm_bytes)
        return self.process_samples(samples, presentation_ts_ms=presentation_ts_ms)

    def process_samples(
        self,
        samples: Sequence[int],
        *,
        presentation_ts_ms: int,
    ) -> AudioFeatures:
        n = len(samples)
        frame_dropped = False
        if self._last_pts_ms is not None:
            gap = presentation_ts_ms - self._last_pts_ms
            if gap > int(self.format.frame_duration_ms * 1.5):
                frame_dropped = True
                self.dropped_frame_count += 1
        self._last_pts_ms = presentation_ts_ms

        if n == 0:
            return AudioFeatures(
                rms=0.0,
                peak=0.0,
                clipping_rate=0.0,
                zero_crossing_rate=0.0,
                energy_delta=0.0,
                is_low_volume=True,
                frame_dropped_before=frame_dropped,
                sample_count=0,
                presentation_ts_ms=presentation_ts_ms,
            )

        energy_sum = 0.0
        peak_abs = 0
        clipped = 0
        zero_crossings = 0
        prev = samples[0]

        for i, s in enumerate(samples):
            abs_s = abs(s)
            if abs_s > peak_abs:
                peak_abs = abs_s
            if abs_s >= self._clipping_threshold:
                clipped += 1
            norm = s / 32768.0
            energy_sum += norm * norm
            if i > 0 and ((prev < 0 <= s) or (prev >= 0 > s)):
                zero_crossings += 1
            prev = s

        rms = min(1.0, math.sqrt(energy_sum / n))
        peak = min(1.0, peak_abs / 32768.0)
        clipping_rate = clipped / n
        zcr = zero_crossings / max(1, n - 1)

        prev_mean = (
            sum(self._rms_history) / len(self._rms_history)
            if self._rms_history
            else rms
        )
        energy_delta = rms - prev_mean
        self._rms_history.append(rms)

        return AudioFeatures(
            rms=round(rms, 6),
            peak=round(peak, 6),
            clipping_rate=round(clipping_rate, 6),
            zero_crossing_rate=round(zcr, 6),
            energy_delta=round(energy_delta, 6),
            is_low_volume=(rms < self._low_volume_threshold),
            frame_dropped_before=frame_dropped,
            sample_count=n,
            presentation_ts_ms=presentation_ts_ms,
        )
