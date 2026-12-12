import json
import math
import shutil
import struct
import wave

import pytest
from sqlalchemy import inspect as sa_inspect

from app.core.config import BASE_DIR
from app.services.fft_service import FFTService
from app.services.song_service import SongService

_TEST_SONG_PATH = BASE_DIR / "data" / "music" / "test_song.mp3"
_HAS_TEST_FILE = _TEST_SONG_PATH.exists()
_HAS_FFMPEG = shutil.which("ffmpeg") is not None


def _write_sine_wav(path, duration_sec: float = 0.5, sample_rate: int = 22050, freq_hz: float = 440.0) -> None:
    """Write a small synthetic mono 16-bit PCM WAV file for deterministic FFT tests."""
    num_samples = int(duration_sec * sample_rate)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(num_samples):
            val = int(16000 * math.sin(2.0 * math.pi * freq_hz * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))


def test_to_json_and_get_fft_data_json_roundtrip():
    result = {
        "duration": 10.0,
        "sample_rate": 22050,
        "channels": 1,
        "bins": [0, 128, 255],
        "spectrogram": [[0, 128], [255, 0]],
        "bass_power": 50.0,
        "mid_power": 30.0,
        "treble_power": 20.0,
        "fft_size": 2048,
        "hop_size": 512,
        "nyquist": 11025,
        "bin_count": 3,
    }
    json_str = FFTService.to_json(result)
    parsed = json.loads(json_str)
    assert parsed["duration"] == 10.0
    assert parsed["bass_power"] == 50.0
    assert parsed["bin_count"] == 3


def test_get_fft_data_json_with_valid_json():
    data = '{"bass": 30.0, "mid": 40.0}'
    result = FFTService.get_fft_data_json(data)
    assert result == {"bass": 30.0, "mid": 40.0}


def test_get_fft_data_json_with_none():
    result = FFTService.get_fft_data_json(None)
    assert result is None


def test_get_fft_data_json_with_empty_string():
    result = FFTService.get_fft_data_json("")
    with pytest.raises(json.JSONDecodeError):
        json.loads("")
    assert result is None


def test_get_fft_data_json_with_invalid_json():
    result = FFTService.get_fft_data_json("{invalid}")
    assert result is None


def test_compute_fft_from_file_returns_none_for_nonexistent():
    result = FFTService.compute_fft_from_file("/nonexistent/file.mp3")
    assert result is None


@pytest.mark.skipif(not _HAS_TEST_FILE, reason="test_song.mp3 not found")
def test_fft_result_contains_all_expected_keys(test_song):
    file_path = str(_TEST_SONG_PATH)
    result = FFTService.compute_fft_from_file(file_path)
    assert result is not None
    expected_keys = {
        "duration",
        "sample_rate",
        "channels",
        "bins",
        "spectrogram",
        "bass_power",
        "mid_power",
        "treble_power",
        "fft_size",
        "hop_size",
        "nyquist",
        "bin_count",
    }
    assert expected_keys.issubset(result.keys())


@pytest.mark.skipif(not _HAS_TEST_FILE, reason="test_song.mp3 not found")
def test_fft_powers_sum_to_approx_100(test_song):
    file_path = str(_TEST_SONG_PATH)
    result = FFTService.compute_fft_from_file(file_path)
    assert result is not None
    total = result["bass_power"] + result["mid_power"] + result["treble_power"]
    assert 95.0 <= total <= 105.0


@pytest.mark.skipif(not _HAS_TEST_FILE, reason="test_song.mp3 not found")
def test_fft_bins_are_normalized_0_255(test_song):
    file_path = str(_TEST_SONG_PATH)
    result = FFTService.compute_fft_from_file(file_path)
    assert result is not None
    bins = result["bins"]
    assert all(0 <= b <= 255 for b in bins)
    assert len(bins) == 1025


@pytest.mark.skipif(not _HAS_FFMPEG, reason="ffmpeg not installed")
def test_compute_fft_from_synthetic_wav(tmp_path):
    wav_path = tmp_path / "tone.wav"
    _write_sine_wav(wav_path, duration_sec=0.5, sample_rate=22050, freq_hz=440.0)

    result = FFTService.compute_fft_from_file(str(wav_path))
    assert result is not None
    assert result["sample_rate"] == 22050
    assert result["channels"] == 1
    assert result["bin_count"] == 1025
    assert len(result["bins"]) == 1025
    assert all(0 <= b <= 255 for b in result["bins"])
    assert len(result["spectrogram"]) == 1025
    total = result["bass_power"] + result["mid_power"] + result["treble_power"]
    assert 95.0 <= total <= 105.0
    # 440 Hz sits in the mid band (250-2000 Hz)
    assert result["mid_power"] > 0.0


def test_song_listing_defers_fft_data_and_keeps_has_fft_synced(db, test_song):
    assert test_song.has_fft is False
    test_song.fft_data = json.dumps({"bins": [1, 2, 3]})
    db.commit()
    db.expire_all()

    songs = SongService.get_all_songs(db)
    loaded = next(s for s in songs if s.id == test_song.id)
    assert loaded.has_fft is True
    assert "fft_data" in sa_inspect(loaded).unloaded
