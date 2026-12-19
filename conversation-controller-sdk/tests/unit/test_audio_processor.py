"""Unit tests for AudioPreprocessor time-domain features, clipping, and frame drop detection."""

from __future__ import annotations

from array import array
import math

import pytest

from conversation_controller import AudioFormat, AudioPreprocessor


def test_audio_preprocessor_silence_sine_clipping_and_frame_drop():
    proc = AudioPreprocessor(audio_format=AudioFormat(sample_rate=16000, frame_duration_ms=20))

    # 1) Silent 20ms frame (320 samples at 16kHz)
    silence = [0] * 320
    f0 = proc.process_samples(silence, presentation_ts_ms=0)
    assert f0.rms == 0.0
    assert f0.peak == 0.0
    assert f0.is_low_volume is True
    assert f0.frame_dropped_before is False

    # 2) Half-amplitude 440Hz sine wave -> RMS ~ 0.5 / sqrt(2) ~= 0.3535
    sine = [int(16384 * math.sin(2.0 * math.pi * 440.0 * i / 16000.0)) for i in range(320)]
    pcm_bytes = array("h", sine).tobytes()
    f1 = proc.process_pcm_bytes(pcm_bytes, presentation_ts_ms=20)
    assert 0.34 <= f1.rms <= 0.37
    assert f1.is_low_volume is False
    assert f1.clipping_rate == 0.0
    assert f1.energy_delta > 0.3
    assert f1.frame_dropped_before is False

    # 3) Clipped frame after a 60ms PTS gap -> frame_dropped_before=True & clipping_rate=1.0
    clipped = [32767] * 320
    f2 = proc.process_samples(clipped, presentation_ts_ms=80)
    assert f2.frame_dropped_before is True
    assert proc.dropped_frame_count == 1
    assert f2.clipping_rate == 1.0

    # Odd byte buffer length rejected
    with pytest.raises(ValueError):
        proc.process_pcm_bytes(b"\x00\x01\x02", presentation_ts_ms=100)
