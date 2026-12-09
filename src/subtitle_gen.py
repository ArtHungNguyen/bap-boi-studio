"""Tạo phụ đề Karaoke tiếng Việt (.ass) cục bộ bằng faster-whisper."""

from __future__ import annotations

import functools
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import numpy as np

from src.config import (
    SAFE_MARGIN_BOTTOM,
    SAFE_MARGIN_LEFT,
    SAFE_MARGIN_RIGHT,
    VIDEO_HEIGHT,
    VIDEO_WIDTH,
    find_ffmpeg,
    is_valid_media_file,
)


@dataclass
class WordTiming:
    """Mốc thời gian của một từ được tách bởi faster-whisper."""

    word: str
    start: float
    end: float


def _decode_audio_16k_mono(audio_path: Path) -> np.ndarray:
    """Giải mã âm thanh sang mảng float32 16kHz mono bằng FFmpeg (tránh lỗi PyAV metadata_errors)."""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError("Không tìm thấy FFmpeg để giải mã âm thanh cho Whisper.")

    cmd = [
        ffmpeg_bin,
        "-nostdin",
        "-threads",
        "0",
        "-i",
        str(audio_path),
        "-f",
        "f32le",
        "-acodec",
        "pcm_f32le",
        "-ac",
        "1",
        "-ar",
        "16000",
        "pipe:1",
    ]
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode != 0 or not res.stdout:
        err = res.stderr.decode("utf-8", errors="replace") if res.stderr else "Không rõ lỗi"
        raise RuntimeError(f"FFmpeg không giải mã được file âm thanh cho phụ đề:\n{err}")
    return np.frombuffer(res.stdout, dtype=np.float32).copy()


@functools.lru_cache(maxsize=2)
def _get_whisper_model(model_size: str):
    """Tải và cache model faster-whisper trong bộ nhớ."""
    from faster_whisper import WhisperModel

    return WhisperModel(model_size, device="cpu", compute_type="int8")


def transcribe_words(audio_path: Path, model_size: str = "small") -> list[WordTiming]:
    """Chạy faster-whisper (CPU int8, tiếng Việt) để tách mốc thời gian từng từ."""
    if not is_valid_media_file(audio_path):
        raise FileNotFoundError(f"Không tìm thấy file âm thanh hợp lệ để tạo phụ đề: {audio_path}")

    audio_samples = _decode_audio_16k_mono(audio_path)
    model = _get_whisper_model(model_size)
    segments, _ = model.transcribe(
        audio_samples,
        language="vi",
        vad_filter=True,
        word_timestamps=True,
    )

    words: list[WordTiming] = []
    for segment in segments:
        if not segment.words:
            text = (segment.text or "").strip()
            if text:
                words.append(WordTiming(word=text, start=float(segment.start), end=float(segment.end)))
            continue
        for item in segment.words:
            clean_word = (item.word or "").strip()
            if not clean_word:
                continue
            start_t = max(0.0, float(item.start))
            end_t = max(start_t + 0.05, float(item.end))
            words.append(WordTiming(word=clean_word, start=start_t, end=end_t))
    return words


def group_words_into_lines(
    words: list[WordTiming],
    max_words: int = 4,
    max_chars: int = 28,
    pause_threshold: float = 0.55,
) -> list[list[WordTiming]]:
    """Gom 3-5 từ thành từng cụm phụ đề ngắn gọn dễ đọc trên màn hình dọc."""
    if not words:
        return []

    lines: list[list[WordTiming]] = []
    current: list[WordTiming] = []

    for word in words:
        if current:
            gap = word.start - current[-1].end
            prev_text = current[-1].word
            next_len = sum(len(w.word) + 1 for w in current) + len(word.word)
            ends_sentence = prev_text.endswith((".", "!", "?", "…", ","))
            if (
                len(current) >= max_words
                or next_len > max_chars
                or gap >= pause_threshold
                or (ends_sentence and len(current) >= 2)
            ):
                lines.append(current)
                current = []
        current.append(word)

    if current:
        lines.append(current)
    return lines


def format_ass_time(seconds: float) -> str:
    """Đổi giây sang định dạng ASS H:MM:SS.cc (centiseconds)."""
    total_cs = max(0, int(round(seconds * 100)))
    cs = total_cs % 100
    total_sec = total_cs // 100
    sec = total_sec % 60
    total_min = total_sec // 60
    minute = total_min % 60
    hour = total_min // 60
    return f"{hour}:{minute:02d}:{sec:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    """Escape ký tự đặc biệt trong nội dung ASS."""
    return text.replace("\\", "\\\\").replace("{", r"\{").replace("}", r"\}")


def generate_ass_from_words(
    words: list[WordTiming],
    output_ass_path: Path,
    font_name: str = "Arial",
    font_size: int = 66,
    margin_v: int = SAFE_MARGIN_BOTTOM,
    max_words_per_line: int = 4,
) -> Path:
    """Xuất file phụ đề .ass hiệu ứng karaoke tô vàng từng chữ trong vùng an toàn Shorts."""
    if not words:
        raise ValueError("Không nhận diện được lời thoại nào để xuất phụ đề .ass.")

    safe_margin_v = max(450, int(margin_v))
    lines = group_words_into_lines(words, max_words=max_words_per_line)

    # Lưu ý định dạng màu ASS là &HAABBGGRR:
    # PrimaryColour (&H0000FFFF) = Vàng tươi (màu sau khi được hát/đọc tới)
    # SecondaryColour (&H00FFFFFF) = Trắng (màu trước khi đọc tới)
    header = "\n".join([
        "[Script Info]",
        "Title: Bap Boi Studio Karaoke Subtitles",
        "ScriptType: v4.00+",
        f"PlayResX: {VIDEO_WIDTH}",
        f"PlayResY: {VIDEO_HEIGHT}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        (
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
            "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding"
        ),
        (
            f"Style: Karaoke,{font_name},{font_size},&H0000FFFF,&H00FFFFFF,"
            f"&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5,2,2,"
            f"{SAFE_MARGIN_LEFT},{SAFE_MARGIN_RIGHT},{safe_margin_v},1"
        ),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ])

    events: list[str] = []
    for line_words in lines:
        line_start = line_words[0].start
        line_end = max(line_words[-1].end + 0.08, line_start + 0.25)

        cursor_cs = int(round(line_start * 100))
        karaoke_parts: list[str] = []
        for idx, wt in enumerate(line_words):
            w_start_cs = int(round(wt.start * 100))
            w_end_cs = max(w_start_cs + 8, int(round(wt.end * 100)))
            gap_cs = max(0, w_start_cs - cursor_cs)
            dur_cs = max(8, w_end_cs - w_start_cs)

            prefix_space = " " if idx > 0 else ""
            if gap_cs > 0:
                karaoke_parts.append(f"{{\\k{gap_cs}}}{prefix_space}")
                prefix_space = ""
            karaoke_parts.append(f"{prefix_space}{{\\k{dur_cs}}}{_escape_ass_text(wt.word)}")
            cursor_cs = w_end_cs

        text_payload = "".join(karaoke_parts)
        events.append(
            f"Dialogue: 0,{format_ass_time(line_start)},{format_ass_time(line_end)},"
            f"Karaoke,,0,0,0,,{text_payload}"
        )

    output_ass_path.parent.mkdir(parents=True, exist_ok=True)
    # UTF-8 with BOM giúp các build FFmpeg/libass trên Windows đọc dấu tiếng Việt ổn định
    output_ass_path.write_text(header + "\n" + "\n".join(events) + "\n", encoding="utf-8-sig")
    return output_ass_path


def generate_karaoke_ass(
    audio_path: Path,
    output_ass_path: Path,
    model_size: str = "small",
    font_name: str = "Arial",
    font_size: int = 66,
    margin_v: int = SAFE_MARGIN_BOTTOM,
    max_words_per_line: int = 4,
) -> tuple[Path, list[WordTiming]]:
    """Chạy trọn quy trình faster-whisper -> xuất file captions.ass karaoke."""
    words = transcribe_words(audio_path, model_size=model_size)
    ass_path = generate_ass_from_words(
        words=words,
        output_ass_path=output_ass_path,
        font_name=font_name,
        font_size=font_size,
        margin_v=margin_v,
        max_words_per_line=max_words_per_line,
    )
    return ass_path, words


def _parse_ass_time(ts: str) -> float:
    """Chuyển chuỗi thời gian ASS H:MM:SS.cc sang giây."""
    parts = ts.strip().split(":")
    if len(parts) != 3:
        return 0.0
    return int(parts[0]) * 3600.0 + int(parts[1]) * 60.0 + float(parts[2])


def shift_ass_timestamps(src_ass: Path, dst_ass: Path, offset_sec: float) -> Path:
    """Dịch toàn bộ mốc thời gian phụ đề .ass theo độ dài Intro mở đầu."""
    content = src_ass.read_text(encoding="utf-8-sig")
    if offset_sec <= 1e-3:
        dst_ass.write_text(content, encoding="utf-8-sig")
        return dst_ass

    shifted_lines: list[str] = []
    for line in content.splitlines():
        if line.startswith("Dialogue:"):
            parts = line.split(",", 9)
            if len(parts) >= 10:
                start_s = _parse_ass_time(parts[1]) + offset_sec
                end_s = _parse_ass_time(parts[2]) + offset_sec
                parts[1] = format_ass_time(start_s)
                parts[2] = format_ass_time(end_s)
                shifted_lines.append(",".join(parts))
                continue
        shifted_lines.append(line)

    dst_ass.write_text("\n".join(shifted_lines) + "\n", encoding="utf-8-sig")
    return dst_ass
