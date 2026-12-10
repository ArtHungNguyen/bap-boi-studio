"""Tạo và chuẩn hóa video Intro mặc định cho Bắp Bối Studio."""

from __future__ import annotations

import json
import math
import shutil
import struct
import subprocess
import tempfile
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from src.config import (
    AUDIO_BITRATE,
    AUDIO_CHANNELS,
    AUDIO_SAMPLE_RATE,
    CHARACTERS_DIR,
    DEFAULT_INTRO_PATH,
    VIDEO_FPS,
    VIDEO_HEIGHT,
    VIDEO_WIDTH,
    find_ffmpeg,
    find_ffprobe,
    is_valid_media_file,
    list_font_files,
)


def _load_vietnamese_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Tìm font hỗ trợ dấu tiếng Việt trên cả Windows và Linux."""
    candidates: list[Path] = list(list_font_files())
    candidates.extend([
        Path(r"C:\Windows\Fonts\arialbd.ttf"),
        Path(r"C:\Windows\Fonts\segoeui.ttf"),
        Path(r"C:\Windows\Fonts\arial.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ])
    for font_path in candidates:
        if font_path.is_file():
            try:
                return ImageFont.truetype(str(font_path), size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _make_intro_chime_wav(wav_path: Path, duration_sec: float = 3.2) -> None:
    """Tổng hợp nhạc dạo mở đầu vui tươi (arpeggio chuông Đô trưởng)."""
    sr = AUDIO_SAMPLE_RATE
    total_samples = int(sr * duration_sec)
    # Chuỗi nốt vui nhộn C5 - E5 - G5 - C6 kèm hòa âm dịu
    notes = [
        (0.05, 523.25),
        (0.28, 659.25),
        (0.51, 783.99),
        (0.76, 1046.50),
        (1.35, 783.99),
        (1.62, 1046.50),
    ]
    frames = bytearray()
    for i in range(total_samples):
        t = i / sr
        val = 0.0
        for onset, freq in notes:
            dt = t - onset
            if dt >= 0.0:
                env = min(1.0, dt / 0.02) * math.exp(-dt * 3.0)
                val += 0.20 * env * (
                    math.sin(2.0 * math.pi * freq * t)
                    + 0.30 * math.sin(2.0 * math.pi * freq * 2.0 * t)
                )
        fade_out = min(1.0, max(0.0, (duration_sec - t) / 0.45))
        sample = max(-32767, min(32767, int(val * fade_out * 32767)))
        frames.extend(struct.pack("<hh", sample, sample))

    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(frames)


def _prepare_card(src_path: Path, size: tuple[int, int], radius: int = 44) -> tuple[Image.Image, Image.Image]:
    """Tạo thẻ ảnh nhân vật bo góc kèm mặt nạ alpha."""
    w, h = size
    with Image.open(src_path) as raw:
        card = ImageOps.fit(raw.convert("RGB"), (w, h), method=Image.Resampling.LANCZOS)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w, h], radius=radius, fill=255)
    return card, mask


def _ease_out_back(t: float) -> float:
    """Đường cong nảy nhẹ khi nhân vật và chữ trượt vào khung hình."""
    t = max(0.0, min(1.0, t))
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * ((t - 1.0) ** 3) + c1 * ((t - 1.0) ** 2)


def ensure_default_intro(output_path: Path = DEFAULT_INTRO_PATH) -> Path:
    """Tạo video Intro mặc định (3.2s, 1080x1920, 30fps, có nhạc dạo) nếu chưa có."""
    if is_valid_media_file(output_path, min_bytes=20000):
        return output_path

    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError("Không tìm thấy FFmpeg để tạo video Intro mặc định.")

    duration_sec = 3.2
    total_frames = int(round(duration_sec * VIDEO_FPS))
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Nền gradient ấm áp chuẩn thương hiệu Bắp Bối
    bg_base = Image.new("RGB", (VIDEO_WIDTH, VIDEO_HEIGHT))
    bg_draw = ImageDraw.Draw(bg_base)
    top_c = (255, 240, 212)
    bot_c = (255, 194, 158)
    for y in range(VIDEO_HEIGHT):
        ratio = y / max(1, VIDEO_HEIGHT - 1)
        r = int(top_c[0] + (bot_c[0] - top_c[0]) * ratio)
        g = int(top_c[1] + (bot_c[1] - top_c[1]) * ratio)
        b = int(top_c[2] + (bot_c[2] - top_c[2]) * ratio)
        bg_draw.line([(0, y), (VIDEO_WIDTH, y)], fill=(r, g, b))

    bap_ref = CHARACTERS_DIR / "bap_ref.png"
    boi_ref = CHARACTERS_DIR / "boi_ref.png"
    card1 = _prepare_card(boi_ref, (430, 560), radius=46) if boi_ref.is_file() else None
    card2 = _prepare_card(bap_ref, (430, 560), radius=46) if bap_ref.is_file() else None

    title_font = _load_vietnamese_font(78)
    sub_font = _load_vietnamese_font(42)
    tag_font = _load_vietnamese_font(34)

    with tempfile.TemporaryDirectory(prefix="bapboi_intro_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        tmp_mp4 = output_path.with_name(f"{output_path.stem}.{tmp_path.name}.tmp.mp4")
        chime_wav = tmp_path / "intro_chime.wav"
        stderr_log = tmp_path / "ffmpeg_intro.log"
        _make_intro_chime_wav(chime_wav, duration_sec=duration_sec)

        cmd = [
            ffmpeg_bin,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{VIDEO_WIDTH}x{VIDEO_HEIGHT}",
            "-r",
            str(VIDEO_FPS),
            "-i",
            "pipe:0",
            "-i",
            str(chime_wav),
            "-t",
            f"{duration_sec:.3f}",
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(VIDEO_FPS),
            "-c:a",
            "aac",
            "-ar",
            str(AUDIO_SAMPLE_RATE),
            "-ac",
            str(AUDIO_CHANNELS),
            "-b:a",
            AUDIO_BITRATE,
            "-movflags",
            "+faststart",
            str(tmp_mp4),
        ]
        with open(stderr_log, "wb") as err_fp:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=err_fp,
            )
            assert proc.stdin is not None

            bubbles = [
                (180, 320, 95, (255, 255, 255)),
                (890, 420, 125, (255, 248, 226)),
                (160, 1460, 110, (255, 232, 224)),
                (920, 1520, 90, (255, 255, 255)),
            ]

            try:
                for f_idx in range(total_frames):
                    t = f_idx / VIDEO_FPS
                    frame = bg_base.copy()
                    draw = ImageDraw.Draw(frame)

                    # Họa tiết tròn chuyển động nhẹ ở nền
                    for b_idx, (bx, by, br, bcol) in enumerate(bubbles):
                        dy = int(math.sin(t * 2.2 + b_idx) * 28)
                        dx = int(math.cos(t * 1.6 + b_idx) * 18)
                        draw.ellipse(
                            [bx + dx - br, by + dy - br, bx + dx + br, by + dy + br],
                            outline=bcol,
                            width=6,
                        )

                    # Thẻ ảnh 2 bé nảy vào từ trên & dưới
                    p1 = _ease_out_back(min(1.0, t / 0.65))
                    p2 = _ease_out_back(min(1.0, max(0.0, t - 0.12) / 0.65))
                    bob1 = int(math.sin(t * 3.0) * 10)
                    bob2 = int(math.sin(t * 3.0 + 1.2) * 10)

                    y1 = int(-620 + (980) * p1) + bob1
                    y2 = int(-620 + (1040) * p2) + bob2

                    if card1:
                        c_img, c_mask = card1
                        x1 = 80
                        draw.rounded_rectangle(
                            [x1 - 10, y1 - 10, x1 + 440, y1 + 570],
                            radius=52,
                            fill=(255, 255, 255),
                        )
                        frame.paste(c_img, (x1, y1), c_mask)

                    if card2:
                        c_img, c_mask = card2
                        x2 = 570
                        draw.rounded_rectangle(
                            [x2 - 10, y2 - 10, x2 + 440, y2 + 570],
                            radius=52,
                            fill=(255, 255, 255),
                        )
                        frame.paste(c_img, (x2, y2), c_mask)

                    # Khung tiêu đề trượt lên mượt mà
                    p_txt = _ease_out_back(min(1.0, max(0.0, t - 0.25) / 0.70))
                    banner_y = int(1960 - 820 * p_txt)
                    draw.rounded_rectangle(
                        [90, banner_y, 990, banner_y + 270],
                        radius=46,
                        fill=(255, 255, 255),
                        outline=(255, 138, 91),
                        width=8,
                    )
                    draw.text(
                        (540, banner_y + 72),
                        "BỐI BẮP CHANNEL",
                        font=title_font,
                        fill=(235, 75, 50),
                        anchor="mm",
                    )
                    draw.text(
                        (540, banner_y + 152),
                        "Chị Bối 4 tuổi & Em Bắp 4 tháng tuổi",
                        font=sub_font,
                        fill=(60, 60, 75),
                        anchor="mm",
                    )
                    draw.rounded_rectangle(
                        [310, banner_y + 195, 770, banner_y + 245],
                        radius=22,
                        fill=(255, 215, 75),
                    )
                    draw.text(
                        (540, banner_y + 220),
                        "TẬP MỚI HÔM NAY",
                        font=tag_font,
                        fill=(95, 45, 10),
                        anchor="mm",
                    )

                    proc.stdin.write(frame.tobytes())
            finally:
                proc.stdin.close()

            proc.wait()

        if proc.returncode != 0 or not is_valid_media_file(tmp_mp4, min_bytes=20000):
            tmp_mp4.unlink(missing_ok=True)
            err = stderr_log.read_text(encoding="utf-8", errors="replace") if stderr_log.exists() else ""
            raise RuntimeError(f"FFmpeg không tạo được video Intro mặc định:\n{err}")

        tmp_mp4.replace(output_path)
    return output_path


def _has_audio_stream(video_path: Path) -> bool:
    """Kiểm tra file video có chứa luồng âm thanh hay không."""
    ffprobe_bin = find_ffprobe()
    if ffprobe_bin:
        cmd = [
            ffprobe_bin,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_streams",
            "-select_streams",
            "a",
            str(video_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode == 0 and res.stdout.strip():
            try:
                data = json.loads(res.stdout)
                return len(data.get("streams", [])) > 0
            except Exception:
                pass

    ffmpeg_bin = find_ffmpeg()
    if ffmpeg_bin:
        res = subprocess.run(
            [ffmpeg_bin, "-i", str(video_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return "Audio:" in (res.stderr or "")
    return False


def save_custom_intro(
    uploaded_bytes: bytes,
    ext: str = ".mp4",
    dest_path: Path = DEFAULT_INTRO_PATH,
    also_set_default: bool = True,
) -> Path:
    """Chuẩn hóa video Intro do người dùng tải lên về chuẩn 1080x1920 30fps 1 luồng audio stereo và lưu làm mặc định."""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError("Không tìm thấy FFmpeg để chuẩn hóa video Intro.")
    if not uploaded_bytes or len(uploaded_bytes) < 512:
        raise ValueError("File video Intro tải lên bị rỗng hoặc quá nhỏ.")

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = dest_path.with_name(f"{dest_path.stem}.tmp.mp4")
    tmp_out.unlink(missing_ok=True)

    with tempfile.NamedTemporaryFile(delete=False, suffix=ext or ".mp4") as tmp_in:
        tmp_in.write(uploaded_bytes)
        in_path = Path(tmp_in.name)

    try:
        has_audio = _has_audio_stream(in_path)
        vf = (
            f"scale={VIDEO_WIDTH}:{VIDEO_HEIGHT}:force_original_aspect_ratio=increase,"
            f"crop={VIDEO_WIDTH}:{VIDEO_HEIGHT},"
            f"fps={VIDEO_FPS},setsar=1,format=yuv420p"
        )
        if has_audio:
            cmd = [
                ffmpeg_bin,
                "-y",
                "-i",
                str(in_path),
                "-filter_complex",
                f"[0:v]{vf}[vout];[0:a:0]aresample={AUDIO_SAMPLE_RATE},aformat=channel_layouts=stereo[aout]",
                "-map",
                "[vout]",
                "-map",
                "[aout]",
                "-t",
                "15.0",
                "-c:v",
                "libx264",
                "-profile:v",
                "high",
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(VIDEO_FPS),
                "-c:a",
                "aac",
                "-ar",
                str(AUDIO_SAMPLE_RATE),
                "-ac",
                str(AUDIO_CHANNELS),
                "-b:a",
                AUDIO_BITRATE,
                "-movflags",
                "+faststart",
                str(tmp_out),
            ]
        else:
            cmd = [
                ffmpeg_bin,
                "-y",
                "-i",
                str(in_path),
                "-f",
                "lavfi",
                "-i",
                f"anullsrc=channel_layout=stereo:sample_rate={AUDIO_SAMPLE_RATE}",
                "-filter_complex",
                f"[0:v]{vf}[vout]",
                "-map",
                "[vout]",
                "-map",
                "1:a:0",
                "-shortest",
                "-t",
                "15.0",
                "-c:v",
                "libx264",
                "-profile:v",
                "high",
                "-pix_fmt",
                "yuv420p",
                "-r",
                str(VIDEO_FPS),
                "-c:a",
                "aac",
                "-ar",
                str(AUDIO_SAMPLE_RATE),
                "-ac",
                str(AUDIO_CHANNELS),
                "-b:a",
                AUDIO_BITRATE,
                "-movflags",
                "+faststart",
                str(tmp_out),
            ]

        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode != 0 or not is_valid_media_file(tmp_out, min_bytes=1024):
            tmp_out.unlink(missing_ok=True)
            raise RuntimeError(f"Không chuẩn hóa được video Intro tải lên:\n{res.stderr}")
        tmp_out.replace(dest_path)

        if also_set_default and dest_path.resolve() != DEFAULT_INTRO_PATH.resolve():
            DEFAULT_INTRO_PATH.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest_path, DEFAULT_INTRO_PATH)
    finally:
        in_path.unlink(missing_ok=True)

    return dest_path


def reset_default_intro() -> Path:
    """Xóa Intro tùy chỉnh và tạo lại Intro hoạt hình Bắp & Bối mặc định."""
    DEFAULT_INTRO_PATH.unlink(missing_ok=True)
    return ensure_default_intro(DEFAULT_INTRO_PATH)
