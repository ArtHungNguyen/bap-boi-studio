"""Kiểm thử chức năng phân tích ảnh AI và dựng kịch bản 4x15s."""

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

from src.config import get_episode_paths, list_reference_images  # noqa: E402
from src.schemas import EpisodeScript  # noqa: E402
from src.script_gen import (  # noqa: E402
    generate_script_from_images,
    prepare_image_parts,
    save_episode_script,
    save_source_images,
)
from src.video_builder import scan_inbox  # noqa: E402


def _make_png_bytes(width: int, height: int, color: tuple[int, int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _fake_script_payload() -> EpisodeScript:
    scenes = []
    for i in range(1, 5):
        scenes.append({
            "scene_index": i,
            "duration_sec": 15,
            "scene_title_vi": f"Cảnh {i}",
            "dialogue_vi": f"Lời thoại thử nghiệm cảnh số {i} cho Bắp và Bối rất vui nhộn.",
            "camera_action_vi": f"Cảnh {i} zoom nhẹ vào biểu cảm của 2 bé.",
            "image_prompt_en": f"3D Pixar style scene {i} with Bap and Boi",
            "video_prompt_en": f"Gentle playful movement for scene {i}",
        })
    return EpisodeScript(
        idea_vi="Bắp và Bối chia bánh",
        image_analysis_vi="Ảnh 1: Bắp mặc áo trắng trái tim, Bối mặc yếm vàng đang cười trong phòng khách.",
        title_vi="Bắp chia bánh cho Bối và cái kết cười xỉu",
        description_vi="Nhật ký gia đình Bắp Bối.",
        hashtags=["#BapBoiChannel", "#Shorts"],
        scenes=scenes,
    )


def test_backward_compatible_schema() -> None:
    """File script.json cũ không có image_analysis_vi vẫn phải nạp thành công."""
    raw = _fake_script_payload().model_dump()
    raw.pop("image_analysis_vi")
    loaded = EpisodeScript.model_validate(raw)
    assert loaded.image_analysis_vi == ""
    print("[1/4] Schema tương thích ngược OK")


def test_prepare_image_parts_and_resize() -> None:
    """Ảnh lớn >1600px được thu gọn hợp lệ và đóng gói thành Gemini types.Part."""
    big_png = _make_png_bytes(2400, 3200, (255, 180, 90))
    small_png = _make_png_bytes(720, 1280, (100, 180, 255))
    parts = prepare_image_parts([("big.png", big_png), ("small.png", small_png)])
    assert len(parts) == 2
    for p in parts:
        assert p.inline_data is not None
        assert len(p.inline_data.data) > 0
        with Image.open(io.BytesIO(p.inline_data.data)) as img:
            assert max(img.size) <= 1600
    print("[2/4] Đóng gói & tối ưu kích thước ảnh Pillow -> Gemini Part OK")


def test_generate_script_from_images_and_429_fallback() -> None:
    """Kiểm tra gọi multimodal với response_schema và tự fallback khi gặp lỗi 429."""
    calls: list[tuple[str, list]] = []
    expected_script = _fake_script_payload()

    class _FakeModels:
        def generate_content(self, model, contents, config):
            calls.append((model, contents))
            assert config.response_schema is EpisodeScript
            if len(calls) == 1:
                raise RuntimeError("429 RESOURCE_EXHAUSTED: quota limit")
            return SimpleNamespace(parsed=expected_script, text=expected_script.model_dump_json())

    fake_client = SimpleNamespace(models=_FakeModels())
    img1 = _make_png_bytes(720, 1280, (240, 200, 100))
    img2 = _make_png_bytes(720, 1280, (120, 210, 200))

    with (
        patch("src.script_gen.get_gemini_api_key", return_value="AIzaFakeTestKey"),
        patch("src.script_gen.genai.Client", return_value=fake_client),
    ):
        script, used_model = generate_script_from_images(
            images=[("img1.png", img1), ("img2.png", img2)],
            extra_hint_vi="Làm tình huống hài hước gia đình",
            primary_model="gemini-3.8-flash",
            fallback_model="gemini-3.5-flash-lite",
        )

    assert len(calls) == 2
    assert calls[0][0] == "gemini-3.8-flash"
    assert used_model == "gemini-3.5-flash-lite"
    # contents phải gồm 2 Part ảnh + 1 prompt text
    assert len(calls[1][1]) == 3
    assert isinstance(calls[1][1][-1], str)
    assert "image_analysis_vi" in calls[1][1][-1]
    assert script.idea_vi == "Làm tình huống hài hước gia đình"
    assert len(script.scenes) == 4
    print("[3/4] Multimodal Gemini + fallback 429 OK")


def test_save_source_images_and_inbox_scan() -> None:
    """Kiểm tra lưu references/ và tự đưa ảnh vào inbox/ để Tab 3 nhận diện ngay."""
    ep_id = "EP000_img_script_test"
    paths = get_episode_paths(ep_id)
    try:
        script = _fake_script_payload()
        save_episode_script(ep_id, script)

        imgs = [
            ("ai_1.png", _make_png_bytes(720, 1280, (255, 0, 0))),
            ("ai_2.jpg", _make_png_bytes(720, 1280, (0, 255, 0))),
            ("ai_3.png", _make_png_bytes(720, 1280, (0, 0, 255))),
            ("ai_4.png", _make_png_bytes(720, 1280, (255, 255, 0))),
            ("ai_5.png", _make_png_bytes(720, 1280, (255, 0, 255))),
        ]
        refs, inbox_files = save_source_images(ep_id, imgs, also_copy_to_inbox=True)
        assert len(refs) == 5
        assert len(inbox_files) == 5
        assert len(list_reference_images(ep_id)) == 5

        inbox_status = scan_inbox(ep_id)
        assert all(s["ready"] for s in inbox_status)
        assert len(inbox_status[0]["image_files"]) == 2  # scene_01_a.png & scene_01_b.png
        assert len(inbox_status[1]["image_files"]) == 1  # scene_02_a.jpg
        print("[4/4] Lưu references/ và tự nạp inbox/ (scene_01_a..scene_01_b) OK")
    finally:
        if paths["root"].exists():
            shutil.rmtree(paths["root"], ignore_errors=True)


if __name__ == "__main__":
    test_backward_compatible_schema()
    test_prepare_image_parts_and_resize()
    test_generate_script_from_images_and_429_fallback()
    test_save_source_images_and_inbox_scan()
    print("\n✅ TẤT CẢ KIỂM THỬ ẢNH AI -> KỊCH BẢN ĐỀU ĐẠT!")
