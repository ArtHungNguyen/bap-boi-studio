"""Smoke test kiểm chứng toàn bộ pipeline Windows (Ken Burns -> chuẩn hóa -> nối 4x15s -> trộn audio -> đốt .ass)."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.config import (  # noqa: E402
    check_ffmpeg_available,
    create_episode_dirs,
    find_ffmpeg,
    get_episode_paths,
)
from src.subtitle_gen import WordTiming, generate_ass_from_words  # noqa: E402
from src.video_builder import build_final_video, probe_media  # noqa: E402
from src.voice_gen import get_audio_duration, process_recorded_voice  # noqa: E402


def _make_sample_video(ffmpeg_bin: str, out_path: Path, duration: float, size: str, color: str) -> None:
    """Tạo video mẫu không có track audio (giả lập output từ Kling/PixVerse)."""
    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s={size}:r=30:d={duration}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def _make_sample_image(ffmpeg_bin: str, out_path: Path, size: str, color: str) -> None:
    """Tạo ảnh PNG mẫu bằng FFmpeg."""
    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s={size}",
        "-frames:v",
        "1",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def _make_sample_audio(ffmpeg_bin: str, out_path: Path, duration: float, freq: int) -> None:
    """Tạo file âm thanh sin mẫu bằng FFmpeg."""
    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency={freq}:sample_rate=48000:duration={duration}",
        "-ac",
        "2",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def run_smoke_test(keep_artifacts: bool = False) -> None:
    """Chạy kiểm thử toàn trình và xác minh thông số file MP4 xuất ra."""
    ok, msg = check_ffmpeg_available()
    assert ok, f"FFmpeg chưa sẵn sàng: {msg}"
    ffmpeg_bin = find_ffmpeg()
    assert ffmpeg_bin is not None
    print(f"[1/5] FFmpeg OK: {msg}")

    ep_id = "EP000_smoke_test"
    paths = create_episode_dirs(ep_id)
    inbox = paths["inbox"]
    work = paths["work"]

    try:
        # Tạo nguyên liệu giả lập cho cả 4 cảnh:
        # Cảnh 1: Hybrid 5s (720x1280) + 2 ảnh (dọc & ngang)
        _make_sample_video(ffmpeg_bin, inbox / "scene_01.mp4", 5.0, "720x1280", "navy")
        _make_sample_image(ffmpeg_bin, inbox / "scene_01_a.png", "720x1280", "orange")
        _make_sample_image(ffmpeg_bin, inbox / "scene_01_b.png", "1920x1080", "teal")

        # Cảnh 2: Thuần video 15s (1080x1920)
        _make_sample_video(ffmpeg_bin, inbox / "scene_02.mp4", 15.0, "1080x1920", "darkgreen")

        # Cảnh 3: Hybrid 5s + 2 ảnh
        _make_sample_video(ffmpeg_bin, inbox / "scene_03.mp4", 5.0, "1080x1920", "purple")
        _make_sample_image(ffmpeg_bin, inbox / "scene_03_a.png", "1080x1920", "gold")
        _make_sample_image(ffmpeg_bin, inbox / "scene_03_b.png", "1080x1920", "crimson")

        # Cảnh 4: Video 10s (kiểm tra tự động kéo dài tpad lên 15s)
        _make_sample_video(ffmpeg_bin, inbox / "scene_04.mp4", 10.0, "1080x1920", "royalblue")

        # Tạo voice 60s + test đổi tông thu âm trên clip 2s
        raw_rec = work / "raw_rec.wav"
        shifted_rec = work / "shifted_rec.mp3"
        _make_sample_audio(ffmpeg_bin, raw_rec, 2.0, 330)
        process_recorded_voice(raw_rec, shifted_rec, semitones=4.0)
        assert get_audio_duration(shifted_rec) > 1.5, "Đổi tông giọng thất bại"
        print("[2/5] Kiểm thử đổi tông giọng FFmpeg OK")

        _make_sample_audio(ffmpeg_bin, paths["voice_full"], 60.0, 440)
        bgm_path = work / "test_bgm.mp3"
        _make_sample_audio(ffmpeg_bin, bgm_path, 12.0, 220)

        # Tạo phụ đề karaoke tiếng Việt có dấu
        sample_words = [
            WordTiming("Chị", 0.5, 1.0),
            WordTiming("Bắp", 1.0, 1.5),
            WordTiming("chia", 1.5, 2.0),
            WordTiming("bánh", 2.0, 2.6),
            WordTiming("cho", 2.8, 3.2),
            WordTiming("bé", 3.2, 3.7),
            WordTiming("Bối", 3.7, 4.3),
            WordTiming("ăn", 4.3, 4.8),
            WordTiming("sáng", 4.8, 5.4),
            WordTiming("nè!", 5.4, 6.0),
        ]
        generate_ass_from_words(sample_words, paths["captions_ass"])
        assert paths["captions_ass"].is_file(), "Không tạo được file captions.ass"
        print("[3/5] Tạo phụ đề karaoke .ass tiếng Việt OK")

        # Chạy pipeline dựng video 60s hoàn chỉnh
        final_mp4 = build_final_video(
            ep_id=ep_id,
            bgm_path=bgm_path,
            bgm_volume=0.12,
            burn_subtitles=True,
            cleanup_work=False,
            progress_cb=lambda m, p: print(f"    [{p:3d}%] {m}"),
        )
        print(f"[4/5] Đã xuất file: {final_mp4}")

        info = probe_media(final_mp4)
        print(f"[5/5] Kết quả ffprobe: {info}")

        assert info["width"] == 1080 and info["height"] == 1920, f"Sai độ phân giải: {info}"
        assert abs(info["fps"] - 30.0) < 0.2, f"Sai FPS: {info}"
        assert info["video_codec"] == "h264", f"Sai codec video: {info}"
        assert info["pix_fmt"] == "yuv420p", f"Sai pixel format: {info}"
        assert info["has_audio"] and info["audio_codec"] == "aac", f"Thiếu/sai codec audio: {info}"
        assert info["sample_rate"] == 48000 and info["channels"] == 2, f"Sai thông số audio: {info}"
        assert 58.5 <= info["duration"] <= 61.5, f"Sai thời lượng 60s: {info}"

        print("\n✅ SMOKE TEST THÀNH CÔNG TOÀN DIỆN!")
    finally:
        if not keep_artifacts and paths["root"].exists():
            shutil.rmtree(paths["root"], ignore_errors=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Chạy smoke test pipeline Bắp Bối Studio")
    parser.add_argument("--keep", action="store_true", help="Giữ lại thư mục EP000_smoke_test sau khi test")
    args = parser.parse_args()
    run_smoke_test(keep_artifacts=args.keep)
