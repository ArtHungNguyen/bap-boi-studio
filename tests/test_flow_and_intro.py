"""Kiểm thử Google Flow (Veo 3.1 Ingredients + Extend / Flow Web import) và Intro mặc định 1 bước."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.config import find_ffmpeg, find_ffprobe, is_valid_media_file
from src.flow_video_gen import (
    build_flow_scenebuilder_prompts,
    generate_cinematic_scene_15s_flow,
    import_flow_clips_to_scene_15s,
)
from src.intro_gen import reset_default_intro, save_custom_intro
from src.video_builder import probe_media


def _make_sample_mp4(dest: Path, duration: float, width: int = 720, height: int = 1280, with_audio: bool = True) -> None:
    ffmpeg_bin = find_ffmpeg()
    assert ffmpeg_bin, "Cần FFmpeg để chạy test."
    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=duration={duration}:size={width}x{height}:rate=24",
    ]
    if with_audio:
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency=520:duration={duration}:sample_rate=44100"])
        cmd.extend(["-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(dest)])
    else:
        cmd.extend(["-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(dest)])
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert res.returncode == 0, f"Tạo clip mẫu thất bại: {res.stderr}"


def _count_streams(video_path: Path) -> tuple[list[dict], list[dict]]:
    ffprobe_bin = find_ffprobe()
    assert ffprobe_bin, "Cần FFprobe để kiểm tra luồng audio/video."
    res = subprocess.run(
        [ffprobe_bin, "-v", "quiet", "-print_format", "json", "-show_streams", str(video_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert res.returncode == 0
    streams = json.loads(res.stdout).get("streams", [])
    v_streams = [s for s in streams if s.get("codec_type") == "video"]
    a_streams = [s for s in streams if s.get("codec_type") == "audio"]
    return v_streams, a_streams


def test_intro_upload_with_and_without_audio_and_reset() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        intro_with_audio_in = tmp / "in_audio.mp4"
        intro_silent_in = tmp / "in_silent.mp4"
        _make_sample_mp4(intro_with_audio_in, duration=2.5, width=640, height=480, with_audio=True)
        _make_sample_mp4(intro_silent_in, duration=2.2, width=720, height=1280, with_audio=False)

        fake_default = tmp / "default_intro.mp4"
        with patch("src.intro_gen.DEFAULT_INTRO_PATH", fake_default):
            out1 = save_custom_intro(intro_with_audio_in.read_bytes(), ext=".mp4", dest_path=fake_default)
            assert is_valid_media_file(out1)
            v1, a1 = _count_streams(out1)
            assert len(v1) == 1 and len(a1) == 1, f"Video có tiếng phải ra đúng 1 audio stream, hiện có {len(a1)}"
            assert v1[0]["width"] == 1080 and v1[0]["height"] == 1920
            assert str(a1[0]["sample_rate"]) == "48000" and int(a1[0]["channels"]) == 2

            out2 = save_custom_intro(intro_silent_in.read_bytes(), ext=".mp4", dest_path=fake_default)
            v2, a2 = _count_streams(out2)
            assert len(v2) == 1 and len(a2) == 1, f"Video im lặng phải ra đúng 1 audio stream stereo, hiện có {len(a2)}"
            assert v2[0]["width"] == 1080 and v2[0]["height"] == 1920

            out_reset = reset_default_intro()
            assert out_reset == fake_default
            assert is_valid_media_file(out_reset, min_bytes=20000)
            v3, a3 = _count_streams(out_reset)
            assert len(v3) == 1 and len(a3) == 1
            meta3 = probe_media(out_reset)
            assert meta3["width"] == 1080 and meta3["height"] == 1920
            assert meta3["duration"] >= 2.5


def test_flow_web_multi_clip_import() -> None:
    shot1_p, ext_p = build_flow_scenebuilder_prompts(
        "Bap smiles and hands milk to Boi",
        "Warm cozy kitchen, 3D Pixar style",
    )
    assert "9:16" in shot1_p and "Seamlessly continue" in ext_p

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        c1 = tmp / "flow_8s.mp4"
        c2 = tmp / "flow_ext.mp4"
        _make_sample_mp4(c1, duration=4.5, width=720, height=1280, with_audio=False)
        _make_sample_mp4(c2, duration=4.5, width=720, height=1280, with_audio=False)

        inbox = tmp / "inbox"
        work = tmp / "work"
        out_scene = import_flow_clips_to_scene_15s(
            [(c1.name, c1.read_bytes()), (c2.name, c2.read_bytes())],
            scene_index=1,
            inbox_dir=inbox,
            work_dir=work,
        )
        assert out_scene == inbox / "scene_01.mp4"
        meta = probe_media(out_scene)
        assert meta["width"] == 1080 and meta["height"] == 1920
        assert 14.5 <= meta["duration"] <= 15.5


def test_flow_api_native_extend_and_last_frame_fallback() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        shot8_mp4 = tmp / "mock_8s.mp4"
        ext15_mp4 = tmp / "mock_15s.mp4"
        _make_sample_mp4(shot8_mp4, duration=8.0, width=720, height=1280, with_audio=False)
        _make_sample_mp4(ext15_mp4, duration=15.0, width=720, height=1280, with_audio=False)
        shot8_bytes = shot8_mp4.read_bytes()
        ext15_bytes = ext15_mp4.read_bytes()

        # Case A: Native Ingredients + Extend (`video=`) thành công
        calls_a: list[dict] = []

        class MockClientA:
            def __init__(self, api_key: str):
                self.models = self
                self.operations = self

            def generate_videos(self, **kwargs):
                calls_a.append(kwargs)
                if kwargs.get("video") is not None:
                    vid_obj = SimpleNamespace(video_bytes=ext15_bytes)
                else:
                    vid_obj = SimpleNamespace(video_bytes=shot8_bytes)
                return SimpleNamespace(done=True, error=None, response=SimpleNamespace(generated_videos=[SimpleNamespace(video=vid_obj)]))

            def get(self, op):
                return op

        with patch("src.flow_video_gen.genai.Client", MockClientA):
            out_a, desc_a = generate_cinematic_scene_15s_flow(
                scene_index=1,
                video_prompt_en="Bap waves happily at Boi",
                image_prompt_en="3D Pixar living room",
                inbox_dir=tmp / "inbox_a",
                work_dir=tmp / "work_a",
                api_key="test-flow-key",
                poll_interval=0.01,
            )
            assert "Extend" in desc_a
            assert len(calls_a) == 2
            assert calls_a[0]["config"].reference_images is not None
            assert calls_a[1].get("video") is not None
            meta_a = probe_media(out_a)
            assert meta_a["width"] == 1080 and meta_a["height"] == 1920
            assert 14.5 <= meta_a["duration"] <= 15.5

        # Case B: Native `video=` Extend chưa hỗ trợ -> Fallback extract_last_frame + Shot 2 + Stitch 15s
        calls_b: list[dict] = []

        class MockClientB:
            def __init__(self, api_key: str):
                self.models = self
                self.operations = self

            def generate_videos(self, **kwargs):
                calls_b.append(kwargs)
                if kwargs.get("video") is not None:
                    raise RuntimeError("video extension is not supported in this mock")
                vid_obj = SimpleNamespace(video_bytes=shot8_bytes)
                return SimpleNamespace(done=True, error=None, response=SimpleNamespace(generated_videos=[SimpleNamespace(video=vid_obj)]))

            def get(self, op):
                return op

        with patch("src.flow_video_gen.genai.Client", MockClientB):
            out_b, desc_b = generate_cinematic_scene_15s_flow(
                scene_index=2,
                video_prompt_en="Boi hugs Bap warmly",
                image_prompt_en="3D Pixar cozy dining table",
                inbox_dir=tmp / "inbox_b",
                work_dir=tmp / "work_b",
                api_key="test-flow-key",
                poll_interval=0.01,
            )
            assert "Last-Frame Extend" in desc_b
            assert len(calls_b) == 3  # Shot 1, failed native extend, fallback Shot 2
            assert calls_b[2].get("image") is not None
            meta_b = probe_media(out_b)
            assert meta_b["width"] == 1080 and meta_b["height"] == 1920
            assert 14.5 <= meta_b["duration"] <= 15.5

        # Case C: Omni 1.2 tạo thẳng 15s chỉ với 1 lần gọi generate_videos
        calls_c: list[dict] = []

        class MockClientC:
            def __init__(self, api_key: str):
                self.models = self
                self.operations = self

            def generate_videos(self, **kwargs):
                calls_c.append(kwargs)
                vid_obj = SimpleNamespace(video_bytes=ext15_bytes)
                return SimpleNamespace(done=True, error=None, response=SimpleNamespace(generated_videos=[SimpleNamespace(video=vid_obj)]))

            def get(self, op):
                return op

        with patch("src.flow_video_gen.genai.Client", MockClientC):
            out_c, desc_c = generate_cinematic_scene_15s_flow(
                scene_index=3,
                video_prompt_en="Bap and Boi laugh together",
                image_prompt_en="3D Pixar sunny backyard",
                inbox_dir=tmp / "inbox_c",
                work_dir=tmp / "work_c",
                model_id="gemini-omni-1.2-flash",
                api_key="test-flow-key",
                poll_interval=0.01,
            )
            assert "15s" in desc_c
            assert len(calls_c) == 1
            assert calls_c[0]["config"].duration_seconds == 15
            meta_c = probe_media(out_c)
            assert meta_c["width"] == 1080 and meta_c["height"] == 1920
            assert 14.5 <= meta_c["duration"] <= 15.5


if __name__ == "__main__":
    test_intro_upload_with_and_without_audio_and_reset()
    test_flow_web_multi_clip_import()
    test_flow_api_native_extend_and_last_frame_fallback()
    print("OK: tat ca kiem thu Google Flow & Intro 1-buoc deu dat!")
