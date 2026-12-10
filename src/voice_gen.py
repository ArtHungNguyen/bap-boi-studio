"""Tạo giọng lồng tiếng miễn phí bằng edge-tts hoặc đổi tông giọng tự thu âm bằng FFmpeg."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import subprocess
import tempfile
import time
from pathlib import Path

import edge_tts

from src.config import (
    AUDIO_BITRATE,
    AUDIO_CHANNELS,
    AUDIO_SAMPLE_RATE,
    SCENE_DURATION_SEC,
    find_ffmpeg,
    find_ffprobe,
    is_valid_media_file,
)

VOICE_OPTIONS: dict[str, str] = {
    "vi-VN-HoaiMyNeural": "Nữ - Hoài Mỹ (tươi sáng, hợp giọng chị Bối 4 tuổi & kể chuyện)",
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
    retries: int = 4,
) -> Path:
    """Tạo file MP3 lồng tiếng tiếng Việt miễn phí qua edge-tts (ghi nguyên tử, tự thử lại)."""
    clean_text = text.strip()
    if not clean_text:
        raise ValueError("Lời thoại rỗng. Vui lòng nhập nội dung cần đọc.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")
    rate_str = f"{rate_percent:+d}%"

    async def _synthesize(target: Path, p_str: str) -> None:
        communicate = edge_tts.Communicate(
            text=clean_text,
            voice=voice,
            rate=rate_str,
            pitch=p_str,
        )
        await communicate.save(str(target))

    last_exc: Exception | None = None
    total_attempts = max(1, retries)
    for attempt in range(total_attempts):
        tmp_path.unlink(missing_ok=True)
        # Ở lượt thử cuối cùng, hạ pitch về +0Hz phòng trường hợp server từ chối SSML pitch
        current_pitch = f"{pitch_hz:+d}Hz" if attempt + 1 < total_attempts or pitch_hz == 0 else "+0Hz"
        try:
            _run_coro_sync(_synthesize(tmp_path, current_pitch))
            if is_valid_media_file(tmp_path, min_bytes=512):
                tmp_path.replace(output_path)
                return output_path
            last_exc = RuntimeError("edge-tts trả về file rỗng (0 byte).")
        except Exception as exc:
            last_exc = exc
        tmp_path.unlink(missing_ok=True)
        if attempt + 1 < total_attempts:
            time.sleep(1.0 + attempt * 1.2)

    raise RuntimeError(f"edge-tts không tạo được file âm thanh hợp lệ: {last_exc}")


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
    tmp_path = output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")
    tmp_path.unlink(missing_ok=True)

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
        str(tmp_path),
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0 or not is_valid_media_file(tmp_path, min_bytes=512):
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"FFmpeg đổi tông giọng thất bại:\n{res.stderr}")
    tmp_path.replace(output_path)
    return output_path


def generate_aligned_episode_voice(
    scene_dialogues: list[str],
    output_path: Path,
    voice: str = "vi-VN-HoaiMyNeural",
    rate_percent: int = 0,
    pitch_hz: int = 30,
) -> Path:
    """Tạo giọng đọc từng cảnh và căn khớp chính xác mỗi cảnh 15s (tổng 60s)."""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError("Không tìm thấy FFmpeg để căn khớp giọng đọc 4×15s.")
    if not scene_dialogues:
        raise ValueError("Danh sách lời thoại theo cảnh đang trống.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")
    tmp_out.unlink(missing_ok=True)

    with tempfile.TemporaryDirectory(prefix="bapboi_voice_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        wav_parts: list[Path] = []

        for idx, dialogue in enumerate(scene_dialogues, start=1):
            scene_wav = tmp_dir / f"scene_{idx:02d}_15s.wav"
            clean_line = (dialogue or "").strip()
            if not clean_line:
                cmd = [
                    ffmpeg_bin,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    f"anullsrc=channel_layout=stereo:sample_rate={AUDIO_SAMPLE_RATE}",
                    "-t",
                    f"{SCENE_DURATION_SEC:.3f}",
                    str(scene_wav),
                ]
                subprocess.run(cmd, check=True, capture_output=True)
                wav_parts.append(scene_wav)
                continue

            raw_mp3 = tmp_dir / f"scene_{idx:02d}_raw.mp3"
            if idx > 1:
                time.sleep(0.4)
            generate_edge_tts(
                text=clean_line,
                output_path=raw_mp3,
                voice=voice,
                rate_percent=rate_percent,
                pitch_hz=pitch_hz,
            )
            dur = get_audio_duration(raw_mp3)
            af_parts: list[str] = []
            if dur > SCENE_DURATION_SEC - 0.4:
                tempo_ratio = dur / (SCENE_DURATION_SEC - 0.6)
                af_parts.append(build_atempo_chain(tempo_ratio))
            af_parts.append(f"aresample={AUDIO_SAMPLE_RATE}")
            af_parts.append(f"apad=whole_dur={SCENE_DURATION_SEC:.3f}")

            cmd = [
                ffmpeg_bin,
                "-y",
                "-i",
                str(raw_mp3),
                "-af",
                ",".join(af_parts),
                "-t",
                f"{SCENE_DURATION_SEC:.3f}",
                "-ar",
                str(AUDIO_SAMPLE_RATE),
                "-ac",
                str(AUDIO_CHANNELS),
                str(scene_wav),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if res.returncode != 0:
                raise RuntimeError(f"FFmpeg chuẩn hóa giọng Cảnh {idx:02d} thất bại:\n{res.stderr}")
            wav_parts.append(scene_wav)

        list_file = tmp_dir / "concat_voice.txt"
        list_file.write_text(
            "\n".join(f"file '{p.name}'" for p in wav_parts) + "\n",
            encoding="utf-8",
        )
        total_dur = SCENE_DURATION_SEC * len(wav_parts)
        cmd_concat = [
            ffmpeg_bin,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            list_file.name,
            "-t",
            f"{total_dur:.3f}",
            "-ar",
            str(AUDIO_SAMPLE_RATE),
            "-ac",
            str(AUDIO_CHANNELS),
            "-b:a",
            AUDIO_BITRATE,
            str(tmp_out.resolve()),
        ]
        res_c = subprocess.run(
            cmd_concat,
            cwd=str(tmp_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if res_c.returncode != 0 or not is_valid_media_file(tmp_out, min_bytes=512):
            tmp_out.unlink(missing_ok=True)
            raise RuntimeError(f"FFmpeg ghép giọng đọc 60s thất bại:\n{res_c.stderr}")

    tmp_out.replace(output_path)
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
