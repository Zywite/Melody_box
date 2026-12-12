import json
import logging
import subprocess
from pathlib import Path
from typing import TypedDict

import numpy as np

from app.core.constants import (
    BASS_FREQUENCY_CUTOFF_HZ,
    DEFAULT_FFT_HOP_SIZE,
    DEFAULT_FFT_SIZE,
    ERROR_FFT_NO_RESULT,
    FFT_NORMALIZATION_EPSILON,
    FFT_NORMALIZATION_RANGE,
    FFT_TARGET_SAMPLE_RATE,
    MAX_FFT_INPUT_DURATION_SECONDS,
    MAX_SPECTROGRAM_FRAMES,
    MID_FREQUENCY_CUTOFF_HZ,
    MIN_PARENT_DEPTH,
    NYQUIST_RATIO,
    POWER_PERCENT_MULTIPLIER,
    ROOT_PARENT_INDEX,
    TASK_PROGRESS_COMPLETE,
    TASK_STATUS_DONE,
    TASK_STATUS_FAILED,
)

logger = logging.getLogger(__name__)

_FFMPEG_DECODE_TIMEOUT_SECONDS = 60
_STFT_CHUNK_FRAMES = 2048
_TOP_DB = 80.0


def _decode_audio_pcm(file_path: str, sample_rate: int, max_duration: int) -> np.ndarray | None:
    """Decode any audio/video file to mono float32 PCM via ffmpeg."""
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-t",
        str(max_duration),
        "-i",
        file_path,
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-f",
        "f32le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=_FFMPEG_DECODE_TIMEOUT_SECONDS, check=False)
    if proc.returncode != 0 or not proc.stdout:
        stderr_msg = proc.stderr.decode("utf-8", errors="replace").strip()
        logger.error("ffmpeg decode failed for %s: %s", file_path, stderr_msg)
        return None
    return np.frombuffer(proc.stdout, dtype=np.float32)


def _compute_stft_db(y: np.ndarray, fft_size: int, hop_size: int) -> np.ndarray:
    """Compute magnitude STFT in dB (relative to peak, clamped to -80 dB) using pure NumPy."""
    if len(y) < fft_size:
        y = np.pad(y, (0, fft_size - len(y)))

    window = np.hanning(fft_size).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(y, window_shape=fft_size)[::hop_size]
    num_frames = frames.shape[0]
    num_bins = fft_size // 2 + 1

    magnitudes = np.empty((num_bins, num_frames), dtype=np.float32)
    for start in range(0, num_frames, _STFT_CHUNK_FRAMES):
        end = min(start + _STFT_CHUNK_FRAMES, num_frames)
        chunk = frames[start:end] * window
        magnitudes[:, start:end] = np.abs(np.fft.rfft(chunk, axis=1)).T

    ref_val = max(float(np.max(magnitudes)), FFT_NORMALIZATION_EPSILON)
    d_db = 20.0 * np.log10(np.maximum(magnitudes, FFT_NORMALIZATION_EPSILON) / ref_val)
    return np.maximum(d_db, float(np.max(d_db)) - _TOP_DB)


class FFTResult(TypedDict):
    duration: float
    sample_rate: int
    channels: int
    bins: list[int]
    spectrogram: list[list[int]]
    bass_power: float
    mid_power: float
    treble_power: float
    fft_size: int
    hop_size: int
    nyquist: float
    bin_count: int


class FFTService:
    @staticmethod
    def compute_fft_from_file(
        file_path: str, fft_size: int = DEFAULT_FFT_SIZE, hop_size: int = DEFAULT_FFT_HOP_SIZE
    ) -> FFTResult | None:
        """
        Compute FFT analysis from an audio file using ffmpeg + numpy.
        Returns a dictionary with FFT data that can be stored as JSON.
        """
        try:
            # Handle old paths (src/music_storage/) vs new paths (data/music/)
            filename = Path(file_path).name
            parents = Path(file_path).parents
            if len(parents) >= MIN_PARENT_DEPTH:
                base_dir = parents[ROOT_PARENT_INDEX]  # Go up to project root
                new_path = base_dir / "data" / "music" / filename
                if new_path.exists():
                    file_path = str(new_path)
                else:
                    file_path = str(Path(file_path).resolve())
            else:
                file_path = str(Path(file_path).resolve())

            if not Path(file_path).is_file():
                logger.error("Audio file not found for FFT: %s", file_path)
                return None

            sr = FFT_TARGET_SAMPLE_RATE
            y = _decode_audio_pcm(file_path, sr, MAX_FFT_INPUT_DURATION_SECONDS)
            if y is None or y.size == 0:
                return None

            duration = float(len(y) / sr)

            # Compute STFT in dB using pure NumPy (avoids librosa/numba/scipy overhead)
            d_db = _compute_stft_db(y, fft_size=fft_size, hop_size=hop_size)

            # Average spectrogram to get single spectrum
            avg_spectrum = np.mean(d_db, axis=1)

            # Normalize to 0-255 range for storage
            avg_spectrum_norm = np.clip(
                (avg_spectrum - avg_spectrum.min())
                / (avg_spectrum.max() - avg_spectrum.min() + FFT_NORMALIZATION_EPSILON)
                * FFT_NORMALIZATION_RANGE,
                0,
                FFT_NORMALIZATION_RANGE,
            ).astype(int)

            # Compute spectrogram for visualization (reduce frames for storage)
            num_frames = min(d_db.shape[1], MAX_SPECTROGRAM_FRAMES)
            frame_indices = np.linspace(0, d_db.shape[1] - 1, num_frames).astype(int)
            spectrogram_data = d_db[:, frame_indices]

            # Normalize spectrogram
            spec_min, spec_max = spectrogram_data.min(), spectrogram_data.max()
            spectrogram_norm = np.clip(
                (spectrogram_data - spec_min)
                / (spec_max - spec_min + FFT_NORMALIZATION_EPSILON)
                * FFT_NORMALIZATION_RANGE,
                0,
                FFT_NORMALIZATION_RANGE,
            ).astype(int)

            # Compute frequency bands
            nyquist = sr / NYQUIST_RATIO
            bins = len(avg_spectrum_norm)
            bin_width = nyquist / bins

            bass_end = int(BASS_FREQUENCY_CUTOFF_HZ / bin_width)
            mid_end = int(MID_FREQUENCY_CUTOFF_HZ / bin_width)

            bass_power = float(np.mean(avg_spectrum_norm[:bass_end])) if bass_end > 0 else 0.0
            mid_power = float(np.mean(avg_spectrum_norm[bass_end:mid_end])) if mid_end > bass_end else 0.0
            treble_power = float(np.mean(avg_spectrum_norm[mid_end:])) if mid_end < len(avg_spectrum_norm) else 0.0

            # Normalize powers to percentage
            total_power = bass_power + mid_power + treble_power + FFT_NORMALIZATION_EPSILON

            result: FFTResult = {
                "duration": duration,
                "sample_rate": sr,
                "channels": 1,
                "bins": avg_spectrum_norm.tolist(),
                "spectrogram": spectrogram_norm.tolist(),
                "bass_power": (bass_power / total_power) * POWER_PERCENT_MULTIPLIER,
                "mid_power": (mid_power / total_power) * POWER_PERCENT_MULTIPLIER,
                "treble_power": (treble_power / total_power) * POWER_PERCENT_MULTIPLIER,
                "fft_size": fft_size,
                "hop_size": hop_size,
                "nyquist": nyquist,
                "bin_count": bins,
            }

            return result

        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            logger.error("Error computing FFT: %s", e)
            return None
        except Exception as e:
            logger.exception("Unexpected error computing FFT: %s", e)
            return None

    @staticmethod
    def get_fft_data_json(fft_data: str | None) -> FFTResult | None:
        """
        Parse FFT data from JSON string stored in database.
        """
        if not fft_data:
            return None
        try:
            return json.loads(fft_data)
        except json.JSONDecodeError:
            return None

    @staticmethod
    def to_json(result: FFTResult) -> str:
        """
        Convert FFT result to JSON string for storage.
        """
        return json.dumps(result)

    @staticmethod
    async def process_and_store_fft(db, song, task=None):
        """
        Compute FFT, store result on song, commit lightweight task summary, and cache.
        Shared by worker.py and songs.py route fallback.

        The CPU-bound computation runs in a thread to avoid blocking the async event loop.
        """
        import asyncio

        result = await asyncio.to_thread(FFTService.compute_fft_from_file, song.file_path)
        if result:
            fft_json = FFTService.to_json(result)
            song.fft_data = fft_json
            if task:
                task.status = TASK_STATUS_DONE
                task.result = {"song_id": song.id, "fft_ready": True}
                task.progress = TASK_PROGRESS_COMPLETE
            db.commit()
            from app.core.redis_helper import cache_set_fft

            await cache_set_fft(song.id, fft_json)
        else:
            if task:
                task.status = TASK_STATUS_FAILED
                task.error = ERROR_FFT_NO_RESULT
                db.commit()
        return result
