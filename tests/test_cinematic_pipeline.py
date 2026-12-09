"""Kiểm thử pipeline thước phim chuyển động 15s (fal.ai), Video Intro mặc định và chuyển cảnh xfade."""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from PIL import Image

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.config import DEFAULT_INTRO_PATH, create_episode_dirs, find_ffmpeg  # noqa: E402
from src.fal_video_gen import generate_cinematic_scene_15s_fal  # noqa: E402
from src.intro_gen import ensure_default_intro  # noqa: E402
from src.subtitle_gen import WordTiming, generate_ass_from_words  # noqa: E402
from src.video_builder import build_final_video, probe_media, scan_inbox  # noqa: E402


def _make_moving_clip(ffmpeg_bin: str, out_path: Path, duration: float, size: str = "720x1280") -> None:
    """Tạo clip có chuyển động liên tục từng khung hình (testsrc2) bằng FFmpeg."""
    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={size}:rate=30:duration={duration}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


def _make_png(path: Path, color: tuple[int, int, int]) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (720, 1280), color=color).save(buf, format="PNG")
    path.write_bytes(buf.getvalue())


def _make_audio(ffmpeg_bin: str, out_path: Path, duration: float, freq: int) -> None:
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


def run_cinematic_tests() -> None:
    ffmpeg_bin = find_ffmpeg()
    assert ffmpeg_bin is not None, "Không tìm thấy FFmpeg"

    # 1. Kiểm tra Video Intro mặc định
    intro_path = ensure_default_intro(DEFAULT_INTRO_PATH)
    intro_info = probe_media(intro_path)
    assert intro_info["width"] == 1080 and intro_info["height"] == 1920, f"Intro sai size: {intro_info}"
    assert abs(intro_info["fps"] - 30.0) < 0.2, f"Intro sai fps: {intro_info}"
    assert intro_info["has_audio"] and intro_info["sample_rate"] == 48000, f"Intro thiếu audio: {intro_info}"
    assert 2.8 <= intro_info["duration"] <= 3.6, f"Intro sai thời lượng: {intro_info}"
    print(f"[1/4] Video Intro mặc định OK ({intro_info['duration']:.2f}s, {intro_info['width']}x{intro_info['height']})")

    ep_id = "EP000_cinematic_test"
    paths = create_episode_dirs(ep_id)
    inbox = paths["inbox"]
    work = paths["work"]

    try:
        # 2. Kiểm tra fal.ai MiniMax continuity chain (10s + 6s) & Wan 2.6 Flash (15s)
        kf = inbox / "scene_01_a.png"
        _make_png(kf, (240, 190, 140))

        def _fake_download(url: str, dest: Path) -> Path:
            dur = 15.2 if "wan" in url else (10.0 if "10" in url else 6.0)
            _make_moving_clip(ffmpeg_bin, dest, dur, size="720x1280")
            return dest

        def _fake_subscribe(model_id: str, arguments: dict) -> dict:
            d = arguments.get("duration", "6")
            return {"video": {"url": f"https://fake.fal/{model_id}/{d}.mp4"}}

        with (
            patch("src.fal_video_gen.get_fal_api_key", return_value="fal-fake-key"),
            patch("src.fal_video_gen.fal_client.upload_file", return_value="https://fake.fal/img.png"),
            patch("src.fal_video_gen.fal_client.subscribe", side_effect=_fake_subscribe),
            patch("src.fal_video_gen._download_url_to_file", side_effect=_fake_download),
        ):
            s1_mp4 = generate_cinematic_scene_15s_fal(
                scene_index=1,
                video_prompt_en="Bap and Boi laughing together, smooth dolly in",
                image_prompt_en="Bap and Boi in cozy living room",
                inbox_dir=inbox,
                work_dir=work,
                model_id="fal-ai/minimax/hailuo-02-fast/image-to-video",
                shot_style="continuity_chain",
                start_image_path=kf,
            )
            assert probe_media(s1_mp4)["duration"] >= 15.0

            s2_mp4 = generate_cinematic_scene_15s_fal(
                scene_index=2,
                video_prompt_en="Boi clapping hands happily",
                image_prompt_en="Boi in yellow overalls",
                inbox_dir=inbox,
                work_dir=work,
                model_id="wan/v2.6/image-to-video/flash",
                start_image_path=kf,
            )
            assert probe_media(s2_mp4)["duration"] >= 15.0

        print("[2/4] Tạo thước phim chuyển động 15s (MiniMax 10s+6s continuity & Wan 15s) OK")

        # 3. Tạo cảnh 3 & 4 dạng video chuyển động và kiểm tra scan_inbox nhận 100% pure_video dù có _a.png
        _make_moving_clip(ffmpeg_bin, inbox / "scene_03.mp4", 15.0)
        _make_moving_clip(ffmpeg_bin, inbox / "scene_04.mp4", 15.0)
        scanned = scan_inbox(ep_id)
        assert all(s["mode"] == "pure_video" for s in scanned), f"Cảnh 15s bị nhầm sang hybrid: {scanned}"
        print("[3/4] scan_inbox nhận diện 100% Video chuyển động (không bị cắt hybrid) OK")

        # 4. Chạy build_final_video với Intro + 4 cảnh + AI xfade + voice + BGM + shifted .ass
        _make_audio(ffmpeg_bin, paths["voice_full"], 60.0, 440)
        bgm = work / "bgm.mp3"
        _make_audio(ffmpeg_bin, bgm, 10.0, 220)
        words = [
            WordTiming("Bắp", 0.5, 1.0),
            WordTiming("và", 1.0, 1.4),
            WordTiming("Bối", 1.4, 2.0),
            WordTiming("vui", 2.0, 2.5),
            WordTiming("nhộn!", 2.5, 3.2),
        ]
        generate_ass_from_words(words, paths["captions_ass"])

        final_mp4 = build_final_video(
            ep_id=ep_id,
            bgm_path=bgm,
            bgm_volume=0.12,
            burn_subtitles=True,
            cleanup_work=False,
            include_intro=True,
            intro_path=intro_path,
            enable_transitions=True,
            transition_duration=0.6,
            transitions=["circleopen", "smoothleft", "zoomin", "slideright"],
        )
        info = probe_media(final_mp4)
        print(f"[4/4] Xuất video Intro + 4 cảnh + xfade OK: {info}")
        assert info["width"] == 1080 and info["height"] == 1920
        assert abs(info["fps"] - 30.0) < 0.2
        assert info["video_codec"] == "h264" and info["pix_fmt"] == "yuv420p"
        assert info["has_audio"] and info["audio_codec"] == "aac"
        assert info["sample_rate"] == 48000 and info["channels"] == 2
        # Intro 3.2s + 60s - 0.6s overlap = ~62.6s
        assert 61.8 <= info["duration"] <= 63.4, f"Sai tổng thời lượng: {info['duration']}"
        print("\n✅ TẤT CẢ KIỂM THỬ THƯỚC PHIM CHUYỂN ĐỘNG + INTRO + XFADE ĐỀU ĐẠT!")
    finally:
        if paths["root"].exists():
            shutil.rmtree(paths["root"], ignore_errors=True)


if __name__ == "__main__":
    run_cinematic_tests()
