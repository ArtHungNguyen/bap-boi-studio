"""Kiểm thử chức năng tạo ảnh AI (Gemini Image) và tạo clip AI (Google Veo)."""

from __future__ import annotations

import io
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.media_gen import generate_scene_image_gemini, generate_scene_video_veo  # noqa: E402


def _make_png_bytes(width: int, height: int, color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=color).save(buf, format="PNG")
    return buf.getvalue()


def test_generate_scene_image_gemini_with_fallback() -> None:
    """Kiểm tra tạo ảnh 9:16 có ảnh tham chiếu và fallback sang model dự phòng khi lỗi 429."""
    tmp_dir = BASE_DIR / "episodes" / "EP000_media_gen_test"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        ref_path = tmp_dir / "bap_ref.png"
        ref_path.write_bytes(_make_png_bytes(512, 512, (255, 220, 180)))
        out_img = tmp_dir / "scene_01_a.png"
        sample_png = _make_png_bytes(720, 1280, (100, 180, 240))

        calls: list[tuple[str, list, object]] = []

        class _FakeModels:
            def generate_content(self, model, contents, config):
                calls.append((model, contents, config))
                if len(calls) == 1:
                    raise RuntimeError("429 RESOURCE_EXHAUSTED")
                part = SimpleNamespace(
                    inline_data=SimpleNamespace(data=sample_png, mime_type="image/png")
                )
                return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))])

        fake_client = SimpleNamespace(models=_FakeModels())
        with (
            patch("src.media_gen.get_gemini_api_key", return_value="AIzaFakeTestKey"),
            patch("src.media_gen.genai.Client", return_value=fake_client),
        ):
            saved_path, used_model = generate_scene_image_gemini(
                prompt_en="Bap and Boi smiling in living room",
                output_path=out_img,
                ref_image_paths=[ref_path],
                primary_model="gemini-3.1-flash-image-preview",
                fallback_model="gemini-2.5-flash-image",
            )

        assert saved_path.is_file()
        assert used_model == "gemini-2.5-flash-image"
        assert len(calls) == 2
        assert calls[1][2].response_modalities == ["IMAGE", "TEXT"]
        assert calls[1][2].image_config.aspect_ratio == "9:16"
        assert len(calls[1][1]) == 2  # 1 ref Part + 1 prompt
        print("[1/2] Gemini Image + fallback 429 OK")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def test_generate_scene_video_veo_with_polling_and_fallback() -> None:
    """Kiểm tra gọi Veo Image-to-Video, poll operation và fallback khi gặp lỗi 404."""
    tmp_dir = BASE_DIR / "episodes" / "EP000_veo_gen_test"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        keyframe = tmp_dir / "scene_01_a.png"
        keyframe.write_bytes(_make_png_bytes(720, 1280, (120, 200, 160)))
        out_mp4 = tmp_dir / "scene_01.mp4"

        calls: list[tuple[str, object, object]] = []
        poll_count = {"n": 0}

        class _FakeModels:
            def generate_videos(self, model, prompt, image=None, config=None):
                calls.append((model, image, config))
                if len(calls) == 1:
                    raise RuntimeError("404 NOT_FOUND: model not available")
                return SimpleNamespace(done=False, name="ops/123")

        class _FakeOperations:
            def get(self, op):
                poll_count["n"] += 1
                video_obj = SimpleNamespace(video_bytes=b"FAKE_MP4_BYTES")
                return SimpleNamespace(
                    done=True,
                    error=None,
                    response=SimpleNamespace(
                        generated_videos=[SimpleNamespace(video=video_obj)]
                    ),
                )

        fake_client = SimpleNamespace(
            models=_FakeModels(),
            operations=_FakeOperations(),
            files=SimpleNamespace(),
        )
        with (
            patch("src.media_gen.get_gemini_api_key", return_value="AIzaFakeTestKey"),
            patch("src.media_gen.genai.Client", return_value=fake_client),
        ):
            saved_mp4, used_model = generate_scene_video_veo(
                prompt_en="Bap waves happily at Boi",
                output_path=out_mp4,
                keyframe_image_path=keyframe,
                duration_seconds=8,
                primary_model="veo-3.1-generate-preview",
                fallback_model="veo-3.0-generate-001",
                poll_interval=0.01,
            )

        assert saved_mp4.is_file()
        assert saved_mp4.read_bytes() == b"FAKE_MP4_BYTES"
        assert used_model == "veo-3.0-generate-001"
        assert poll_count["n"] == 1
        assert calls[1][1] is not None
        assert calls[1][2].aspect_ratio == "9:16"
        assert calls[1][2].duration_seconds == 8
        print("[2/2] Google Veo polling + fallback 404 OK")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    test_generate_scene_image_gemini_with_fallback()
    test_generate_scene_video_veo_with_polling_and_fallback()
    print("\n✅ TẤT CẢ KIỂM THỬ MEDIA_GEN ĐỀU ĐẠT!")
