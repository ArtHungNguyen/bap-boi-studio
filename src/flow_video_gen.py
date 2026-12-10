"""Tạo thước phim chuyển động điện ảnh 15s bằng Google Flow (Veo 3.1 Ingredients + Extend / Flow Web)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from src.config import get_gemini_api_key, is_valid_media_file
from src.fal_video_gen import _stitch_shots_smoothly, extract_last_frame
from src.media_gen import _guess_mime_type, get_character_ref_paths
from src.script_gen import _is_retryable_model_error
from src.video_builder import normalize_video_clip, probe_media

FLOW_WEB_URL = "https://labs.google/fx/tools/flow"

FLOW_VIDEO_MODELS: dict[str, str] = {
    "gemini-omni-1.2-flash": "Gemini Omni 1.2 Flash — Tạo thẳng 15s (~$0.07/s, rẻ hơn Veo 3.0)",
    "veo-3.1-fast-generate-001": "Veo 3.1 Fast — Google Flow API (tạo nhanh, giữ nhân vật)",
    "veo-3.1-generate-001": "Veo 3.1 Standard — Google Flow API (điện ảnh chi tiết cao)",
    "veo-3.1-generate-preview": "Veo 3.1 Preview — Google Flow API (bản xem trước)",
    "veo-3.0-fast-generate-001": "Veo 3.0 Fast — Dự phòng Google",
}

DEFAULT_FLOW_MODEL = "veo-3.1-fast-generate-001"


def build_flow_scenebuilder_prompts(video_prompt_en: str, image_prompt_en: str) -> tuple[str, str]:
    """Tạo cặp prompt chuẩn Google Flow (Shot 1 mở đầu + Prompt Extend kéo dài 15s)."""
    base_motion = (video_prompt_en or "").strip()
    visual_ctx = (image_prompt_en or "").strip()

    shot1_prompt = (
        "Cinematic vertical 9:16 3D Pixar-Disney animated film shot, smooth fluid camera motion, "
        "expressive natural body and facial animation (4-year-old sister Boi and 4-month-old baby brother Bap), "
        "warm cozy lighting, shallow depth of field, strictly no overlaid text or subtitles. "
        f"{visual_ctx} {base_motion}"
    ).strip()

    extend_prompt = (
        "Seamlessly continue from the exact ending frame of the previous clip with the same "
        "3D Pixar-Disney characters, outfits, lighting and cozy room atmosphere. "
        "Natural continuous gentle motion, smiling warm interaction, subtle camera dolly, no cuts, no text. "
        f"{base_motion}"
    ).strip()

    return shot1_prompt, extend_prompt


def _format_flow_api_error(exc: Exception, model_id: str) -> str:
    """Chuyển thông báo lỗi kỹ thuật của Veo/Gemini thành hướng dẫn tiếng Việt dễ hiểu."""
    raw = str(exc)
    low = raw.lower()
    if any(k in low for k in ("404", "not found", "not supported for predict", "model_not_found")):
        return (
            f"API Key Gemini hiện tại chưa bật quyền truy cập model `{model_id}` (Google Veo / Flow API yêu cầu tài khoản trả phí Billing trên Google AI Studio).\n"
            f"👉 Mẹo miễn phí: Bạn bấm nút mở **Google Flow Web ({FLOW_WEB_URL})** ngay bên dưới, tạo 2 clip (8s + Extend) bằng tài khoản Google AI/Flow rồi tải trực tiếp vào ô kéo-thả của cảnh!"
        )
    if any(k in low for k in ("429", "quota", "resource_exhausted", "rate")):
        return (
            f"Google Flow API ({model_id}) đang hết hạn mức gọi hoặc quá tải.\n"
            f"👉 Bạn có thể đợi 1 phút thử lại hoặc mở **Google Flow Web ({FLOW_WEB_URL})** tạo clip rồi thả vào ngay bên dưới."
        )
    if any(k in low for k in ("403", "401", "permission", "billing", "api_key")):
        return (
            f"GEMINI_API_KEY chưa đủ quyền/chưa gắn Billing cho Veo 3.1 Flow API ({model_id}).\n"
            f"👉 Bạn vẫn có thể dùng **Google Flow Web ({FLOW_WEB_URL})** rồi kéo clip vào cảnh."
        )
    return f"Google Flow API ({model_id}) báo lỗi: {raw}"


def _build_reference_ingredients(
    ref_paths: list[Path],
    max_refs: int = 3,
) -> list[types.VideoGenerationReferenceImage]:
    """Đóng gói tối đa 3 ảnh nhân vật Bắp & Bối thành Ingredients cho Veo 3.1."""
    refs: list[types.VideoGenerationReferenceImage] = []
    for ref_path in ref_paths[:max_refs]:
        if not ref_path.exists() or not ref_path.is_file():
            continue
        raw = ref_path.read_bytes()
        if not raw:
            continue
        img = types.Image(image_bytes=raw, mime_type=_guess_mime_type(ref_path))
        refs.append(
            types.VideoGenerationReferenceImage(
                image=img,
                reference_type=types.VideoGenerationReferenceType.ASSET,
            )
        )
    return refs


def _poll_and_save_generated_video(
    client: Any,
    operation: Any,
    dest_path: Path,
    timeout_sec: int = 300,
    poll_interval: float = 5.0,
) -> tuple[Any, Path]:
    """Đợi Google Flow / Veo hoàn tất operation và lưu file MP4 ra đĩa."""
    deadline = time.monotonic() + timeout_sec
    op = operation
    while not getattr(op, "done", False):
        if time.monotonic() > deadline:
            raise TimeoutError("Google Flow / Veo xử lý video quá lâu (> 5 phút).")
        time.sleep(poll_interval)
        op = client.operations.get(op)

    op_error = getattr(op, "error", None)
    if op_error:
        raise RuntimeError(f"Google Flow API trả về lỗi: {op_error}")

    response = getattr(op, "response", None) or getattr(op, "result", None)
    generated_videos = getattr(response, "generated_videos", None) or []
    if not generated_videos:
        raise RuntimeError("Google Flow API không trả về video nào.")

    video_obj = getattr(generated_videos[0], "video", None)
    if video_obj is None:
        raise RuntimeError("Google Flow API thiếu dữ liệu video trong phản hồi.")

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_name(f"{dest_path.stem}.tmp.mp4")
    tmp_path.unlink(missing_ok=True)

    video_bytes = getattr(video_obj, "video_bytes", None)
    if video_bytes:
        tmp_path.write_bytes(video_bytes)
    else:
        if hasattr(client, "files") and hasattr(client.files, "download"):
            try:
                client.files.download(file=video_obj)
            except Exception:
                pass
        if hasattr(video_obj, "save"):
            video_obj.save(str(tmp_path))

    if not is_valid_media_file(tmp_path, min_bytes=512):
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError("Không lưu được file video từ Google Flow API.")

    tmp_path.replace(dest_path)
    return video_obj, dest_path


def _generate_videos_with_retry(client: Any, **kwargs: Any) -> Any:
    """Gọi generate_videos có retry nếu lỗi mạng/rate limit tạm thời."""
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            return client.models.generate_videos(**kwargs)
        except Exception as exc:
            last_exc = exc
            if attempt < 2 and _is_retryable_model_error(exc):
                time.sleep(2.0 * (attempt + 1))
                continue
            raise
    if last_exc:
        raise last_exc
    raise RuntimeError("Không thể gọi Google Flow API.")


def generate_cinematic_scene_15s_flow(
    scene_index: int,
    video_prompt_en: str,
    image_prompt_en: str,
    inbox_dir: Path,
    work_dir: Path,
    model_id: str = DEFAULT_FLOW_MODEL,
    use_ingredients: bool = True,
    character_refs: list[Path] | None = None,
    api_key: str | None = None,
    aspect_ratio: str = "9:16",
    poll_interval: float = 5.0,
) -> tuple[Path, str]:
    """Tạo thước phim chuyển động thực sự 15s cho 1 cảnh bằng Google Flow (Veo 3.1 Ingredients + Extend).

    Luồng thực thi:
    1. Shot 1 (8s): Dùng Ingredients nhân vật Bắp & Bối (`reference_images`) hoặc ảnh tham chiếu đầu.
    2. Kéo dài thành 15s: Thử `video=` Extend gốc của Veo 3.1; nếu API chưa hỗ trợ Extend hoặc video < 13.5s,
       tự động trích khung hình cuối Shot 1 -> tạo tiếp Shot 2 (8s) -> ghép crossfade mượt -> chuẩn hóa đúng 15.0s.
    """
    resolved_key = (api_key or get_gemini_api_key()).strip()
    if not resolved_key:
        raise RuntimeError(
            "Chưa có GEMINI_API_KEY để gọi Google Flow API. "
            f"Bạn có thể dán key ở cột trái hoặc dùng Google Flow Web ({FLOW_WEB_URL})."
        )

    inbox_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    flow_tmp = work_dir / f"flow_scene_{scene_index:02d}"
    flow_tmp.mkdir(parents=True, exist_ok=True)

    refs_list = list(character_refs) if character_refs is not None else get_character_ref_paths()
    ingredients = _build_reference_ingredients(refs_list) if use_ingredients else []
    shot1_prompt, extend_prompt = build_flow_scenebuilder_prompts(video_prompt_en, image_prompt_en)

    client = genai.Client(api_key=resolved_key)
    used_model = model_id or DEFAULT_FLOW_MODEL
    is_omni = "omni" in used_model.lower()
    shot1_duration = 15 if is_omni else 8

    try:
        shot1_cfg = types.GenerateVideosConfig(
            aspect_ratio=aspect_ratio,
            duration_seconds=shot1_duration,
            reference_images=ingredients if ingredients else None,
        )
        try:
            op1 = _generate_videos_with_retry(
                client,
                model=used_model,
                prompt=shot1_prompt,
                config=shot1_cfg,
            )
        except Exception as exc_ing:
            # Nếu model/tier không hỗ trợ `reference_images`, lùi về truyền `image=` ảnh nhân vật đầu tiên
            if ingredients:
                first_img = ingredients[0].image
                fallback_cfg = types.GenerateVideosConfig(
                    aspect_ratio=aspect_ratio,
                    duration_seconds=shot1_duration,
                )
                try:
                    op1 = _generate_videos_with_retry(
                        client,
                        model=used_model,
                        prompt=shot1_prompt,
                        image=first_img,
                        config=fallback_cfg,
                    )
                except Exception:
                    raise exc_ing
            else:
                raise

        shot1_mp4 = flow_tmp / f"shot1_{shot1_duration}s.mp4"
        shot1_video_obj, shot1_mp4 = _poll_and_save_generated_video(
            client, op1, shot1_mp4, poll_interval=poll_interval
        )

        final_scene_mp4 = inbox_dir / f"scene_{scene_index:02d}.mp4"
        if is_omni:
            probe_s1 = probe_media(shot1_mp4)
            if probe_s1.get("duration", 0.0) >= 13.5:
                normalize_video_clip(shot1_mp4, final_scene_mp4, target_duration=15.0, preserve_audio=False)
                return final_scene_mp4, f"{used_model} (15s trực tiếp)"

        # Bước 2A: Thử kéo dài video trực tiếp theo cơ chế Extend của Google Flow (Veo `video=`)
        extended_ok = False
        extended_mp4 = flow_tmp / "flow_extended.mp4"
        try:
            extend_cfg = types.GenerateVideosConfig(aspect_ratio=aspect_ratio)
            op_ext = _generate_videos_with_retry(
                client,
                model=used_model,
                prompt=extend_prompt,
                video=shot1_video_obj,
                config=extend_cfg,
            )
            _, extended_mp4 = _poll_and_save_generated_video(
                client, op_ext, extended_mp4, poll_interval=poll_interval
            )
            probe_ext = probe_media(extended_mp4)
            if probe_ext.get("duration", 0.0) >= 13.5:
                extended_ok = True
        except Exception:
            extended_ok = False

        if extended_ok:
            normalize_video_clip(extended_mp4, final_scene_mp4, target_duration=15.0, preserve_audio=False)
            return final_scene_mp4, f"{used_model} (Ingredients + Extend)"

        # Bước 2B: Fallback liền mạch — trích khung hình cuối Shot 1 -> tạo Shot 2 (8s) -> nối mượt 15s
        last_frame_png = flow_tmp / "shot1_last.png"
        extract_last_frame(shot1_mp4, last_frame_png)
        last_img_obj = types.Image(image_bytes=last_frame_png.read_bytes(), mime_type="image/png")

        op2 = _generate_videos_with_retry(
            client,
            model=used_model,
            prompt=extend_prompt,
            image=last_img_obj,
            config=types.GenerateVideosConfig(
                aspect_ratio=aspect_ratio,
                duration_seconds=8,
            ),
        )
        shot2_mp4 = flow_tmp / "shot2_8s.mp4"
        _, shot2_mp4 = _poll_and_save_generated_video(
            client, op2, shot2_mp4, poll_interval=poll_interval
        )

        stitched_mp4 = flow_tmp / "stitched_raw.mp4"
        _stitch_shots_smoothly([shot1_mp4, shot2_mp4], stitched_mp4, fade_sec=0.35)
        normalize_video_clip(stitched_mp4, final_scene_mp4, target_duration=15.0, preserve_audio=False)
        return final_scene_mp4, f"{used_model} (Last-Frame Extend)"

    except Exception as exc:
        raise RuntimeError(_format_flow_api_error(exc, used_model)) from exc


def import_flow_clips_to_scene_15s(
    uploaded_clips: list[tuple[str, bytes]],
    scene_index: int,
    inbox_dir: Path,
    work_dir: Path,
) -> Path:
    """Nhập 1 hoặc nhiều clip tải từ Google Flow Web, nối chuyển tiếp mượt và chuẩn hóa đúng 15.0s."""
    if not uploaded_clips:
        raise ValueError("Chưa có clip nào được chọn để nhập cho cảnh.")

    inbox_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    import_tmp = work_dir / f"flow_import_scene_{scene_index:02d}"
    import_tmp.mkdir(parents=True, exist_ok=True)

    raw_paths: list[Path] = []
    for idx, (filename, data) in enumerate(uploaded_clips, start=1):
        if not data or len(data) < 512:
            continue
        ext = Path(filename or f"clip_{idx}.mp4").suffix.lower() or ".mp4"
        raw_p = import_tmp / f"raw_{idx:02d}{ext}"
        raw_p.write_bytes(data)
        raw_paths.append(raw_p)

    if not raw_paths:
        raise ValueError("Các file video tải lên đều bị rỗng hoặc không hợp lệ.")

    final_scene_mp4 = inbox_dir / f"scene_{scene_index:02d}.mp4"
    if len(raw_paths) == 1:
        normalize_video_clip(raw_paths[0], final_scene_mp4, target_duration=15.0, preserve_audio=False)
        return final_scene_mp4

    norm_clips: list[Path] = []
    for idx, raw_p in enumerate(raw_paths, start=1):
        info = probe_media(raw_p)
        dur = float(info.get("duration") or 0.0)
        if dur <= 0.2:
            continue
        target_dur = max(1.0, min(dur, 15.0))
        norm_p = import_tmp / f"norm_{idx:02d}.mp4"
        normalize_video_clip(raw_p, norm_p, target_duration=target_dur, preserve_audio=False)
        norm_clips.append(norm_p)

    if not norm_clips:
        raise RuntimeError("Không đọc được thời lượng từ các clip Google Flow đã tải lên.")

    if len(norm_clips) == 1:
        normalize_video_clip(norm_clips[0], final_scene_mp4, target_duration=15.0, preserve_audio=False)
        return final_scene_mp4

    stitched_mp4 = import_tmp / "flow_web_stitched.mp4"
    _stitch_shots_smoothly(norm_clips, stitched_mp4, fade_sec=0.35)
    normalize_video_clip(stitched_mp4, final_scene_mp4, target_duration=15.0, preserve_audio=False)
    return final_scene_mp4
