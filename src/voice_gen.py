"""Tạo giọng lồng tiếng miễn phí bằng edge-tts hoặc đổi tông giọng tự thu âm bằng FFmpeg."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import subprocess
from pathlib import Path

import edge_tts

from src.config import (
    AUDIO_BITRATE,
    AUDIO_CHANNELS,
    AUDIO_SAMPLE_RATE,
    find_ffmpeg,
    find_ffprobe,
)

VOICE_OPTIONS: dict[str, str] = {
    "vi-VN-HoaiMyNeural": "Nữ - Hoài Mỹ (tươi sáng, dễ chỉnh thành giọng chị Bắp)",
    "vi-VN-NamMinhNeural": "Nam - Nam Minh (ấm áp, hợp dẫn chuyện gia đình)",
}


def _run_coro_sync(coro) -> None:
    """Chạy coroutine an toàn cả khi đang nằm trong event loop của Streamlit."""
    try:
        asyncio.get_running_loop()
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(asyncio.run, coro).result()
    except RuntimeError:
        asyncio.run(coro)


def generate_edge_tts(
    text: str,
    output_path: Path,
    voice: str = "vi-VN-HoaiMyNeural",
    rate_percent: int = 0,
    pitch_hz: int = 30,
) -> Path:
    """Tạo file MP3 lồng tiếng tiếng Việt miễn phí qua edge-tts."""
    clean_text = text.strip()
    if not clean_text:
        raise ValueError("Lời thoại rỗng. Vui lòng nhập nội dung cần đọc.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    rate_str = f"{rate_percent:+d}%"
    pitch_str = f"{pitch_hz:+d}Hz"

    async def _synthesize() -> None:
        communicate = edge_tts.Communicate(
            text=clean_text,
            voice=voice,
            rate=rate_str,
            pitch=pitch_str,
        )
        await communicate.save(str(output_path))

    _run_coro_sync(_synthesize())
    if not output_path.exists() or output_path.stat().st_size == 0:
        raise RuntimeError("edge-tts không tạo được file âm thanh hợp lệ.")
    return output_path


def build_atempo_chain(tempo_ratio: float) -> str:
    """Tách hệ số tốc độ thành chuỗi bộ lọc atempo nằm trong ngưỡng [0.5, 2.0]."""
    if tempo_ratio <= 0:
        raise ValueError("Hệ số tốc độ phải lớn hơn 0.")
    factors: list[float] = []
    remaining = tempo_ratio
    while remaining > 2.0:
        factors.append(2.0)
        remaining /= 2.0
    while remaining < 0.5:
        factors.append(0.5)
        remaining /= 0.5
    factors.append(remaining)
    return ",".join(f"atempo={f:.6f}" for f in factors)


def process_recorded_voice(
    input_path: Path,
    output_path: Path,
    semitones: float = 4.0,
) -> Path:
    """Đổi cao độ (pitch) file tự thu âm thành giọng em bé mà vẫn giữ nguyên tốc độ nói."""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError("Không tìm thấy FFmpeg để xử lý file thu âm.")
    if not input_path.exists():
        raise FileNotFoundError(f"Không tìm thấy file âm thanh đầu vào: {input_path}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if abs(semitones) < 1e-3:
        af_filter = f"aresample={AUDIO_SAMPLE_RATE}"
    else:
        pitch_factor = 2.0 ** (semitones / 12.0)
        tempo_compensation = 1.0 / pitch_factor
        atempo_chain = build_atempo_chain(tempo_compensation)
        af_filter = (
            f"aresample={AUDIO_SAMPLE_RATE},"
            f"asetrate={AUDIO_SAMPLE_RATE}*{pitch_factor:.6f},"
            f"aresample={AUDIO_SAMPLE_RATE},"
            f"{atempo_chain}"
        )

    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(input_path),
        "-af",
        af_filter,
        "-ac",
        str(AUDIO_CHANNELS),
        "-ar",
        str(AUDIO_SAMPLE_RATE),
        "-b:a",
        AUDIO_BITRATE,
        str(output_path),
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg đổi tông giọng thất bại:\n{res.stderr}")
    return output_path


def get_audio_duration(audio_path: Path) -> float:
    """Đo thời lượng file âm thanh (giây) bằng ffprobe."""
    ffprobe_bin = find_ffprobe()
    if not ffprobe_bin or not audio_path.exists():
        return 0.0
    cmd = [
        ffprobe_bin,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        str(audio_path),
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0 or not res.stdout.strip():
        return 0.0
    info = json.loads(res.stdout)
    return float(info.get("format", {}).get("duration", 0.0) or 0.0)
