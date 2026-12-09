"""Tạo ảnh tĩnh keyframe (Gemini Image) và clip chuyển động (Google Veo) qua google-genai."""

from __future__ import annotations

import io
import time
from pathlib import Path

from google import genai
from google.genai import types
from PIL import Image

from src.config import CHARACTERS_DIR, get_gemini_api_key
from src.script_gen import _is_retryable_model_error, prepare_image_parts

DEFAULT_IMAGE_MODEL = "gemini-3.1-flash-image-preview"
FALLBACK_IMAGE_MODEL = "gemini-2.5-flash-image"
DEFAULT_VIDEO_MODEL = "veo-3.1-generate-preview"
FALLBACK_VIDEO_MODEL = "veo-3.0-generate-001"


def get_character_ref_paths() -> list[Path]:
    """Trả về danh sách ảnh tham chiếu gốc của Bắp & Bối đang tồn tại."""
    refs: list[Path] = []
    for name in ("bap_ref.png", "boi_ref.png"):
        p = CHARACTERS_DIR / name
        if p.is_file():
            refs.append(p)
    return refs


def _extract_generated_image_bytes(response) -> bytes | None:
    """Trích xuất bytes ảnh đầu tiên từ phản hồi generate_content."""
    candidates = getattr(response, "candidates", None) or []
    for cand in candidates:
        content = getattr(cand, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            inline = getattr(part, "inline_data", None)
            if inline and getattr(inline, "data", None):
                mime = (getattr(inline, "mime_type", "") or "").lower()
                if not mime or mime.startswith("image/"):
                    return inline.data
    return None


def generate_scene_image_gemini(
    prompt_en: str,
    output_path: Path,
    ref_image_paths: list[Path] | None = None,
    primary_model: str = DEFAULT_IMAGE_MODEL,
    fallback_model: str = FALLBACK_IMAGE_MODEL,
) -> tuple[Path, str]:
    """Tạo ảnh 3D dọc 9:16 bằng Gemini Image từ prompt (kèm ảnh tham chiếu Bắp & Bối nếu có)."""
    clean_prompt = prompt_en.strip()
    if not clean_prompt:
        raise ValueError("Prompt tạo ảnh đang trống.")

    api_key = get_gemini_api_key()
    if not api_key:
        raise ValueError(
            "Chưa cấu hình GEMINI_API_KEY. Hãy nhập API key ở thanh bên trái trước."
        )

    contents: list = []
    if ref_image_paths:
        raw_refs = [(p.name, p.read_bytes()) for p in ref_image_paths if p.is_file()]
        if raw_refs:
            contents.extend(prepare_image_parts(raw_refs))
            clean_prompt = (
                "Use the provided character reference image(s) to keep exact facial features, "
                "hairstyles, and outfits consistent. Generate a vertical 9:16 3D Pixar-Disney style "
                f"illustration for this scene:\n{clean_prompt}"
            )
    contents.append(clean_prompt)

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        response_modalities=["IMAGE", "TEXT"],
        image_config=types.ImageConfig(aspect_ratio="9:16"),
    )

    models_to_try = [primary_model.strip() or DEFAULT_IMAGE_MODEL]
    fb = fallback_model.strip()
    if fb and fb not in models_to_try:
        models_to_try.append(fb)

    last_error: Exception | None = None
    for idx, model_name in enumerate(models_to_try):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=config,
            )
            img_bytes = _extract_generated_image_bytes(response)
            if not img_bytes:
                raise RuntimeError(
                    f"Model {model_name} không trả về ảnh (có thể do hạn mức bậc miễn phí hoặc bộ lọc nội dung)."
                )

            output_path.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(io.BytesIO(img_bytes)) as img:
                if img.mode not in ("RGB", "RGBA"):
                    img = img.convert("RGB")
                img.save(output_path, format="PNG")
            return output_path, model_name
        except Exception as exc:
            last_error = exc
            has_next = idx + 1 < len(models_to_try)
            if has_next and _is_retryable_model_error(exc):
                continue
            raise RuntimeError(
                f"Không thể tạo ảnh AI ({model_name}): {exc}\n"
                "Lưu ý: Bậc miễn phí Gemini AI Studio thường giới hạn lượt tạo ảnh/video. "
                "Bạn vẫn có thể tạo ảnh miễn phí trên web (Gemini/Kling/PixVerse) rồi tải lên ô bên dưới."
            ) from exc

    raise RuntimeError(f"Không thể tạo ảnh AI: {last_error}")


def _guess_mime_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".webp":
        return "image/webp"
    return "image/png"


def generate_scene_video_veo(
    prompt_en: str,
    output_path: Path,
    keyframe_image_path: Path | None = None,
    duration_seconds: int = 8,
    primary_model: str = DEFAULT_VIDEO_MODEL,
    fallback_model: str = FALLBACK_VIDEO_MODEL,
    poll_interval: float = 5.0,
    max_wait_sec: int = 360,
) -> tuple[Path, str]:
    """Tạo clip chuyển động dọc 9:16 bằng Google Veo (hỗ trợ Image-to-Video từ ảnh keyframe)."""
    clean_prompt = prompt_en.strip()
    if not clean_prompt:
        raise ValueError("Prompt tạo video đang trống.")

    api_key = get_gemini_api_key()
    if not api_key:
        raise ValueError(
            "Chưa cấu hình GEMINI_API_KEY. Hãy nhập API key ở thanh bên trái trước."
        )

    image_arg = None
    if keyframe_image_path and keyframe_image_path.is_file():
        image_arg = types.Image(
            image_bytes=keyframe_image_path.read_bytes(),
            mime_type=_guess_mime_type(keyframe_image_path),
        )

    client = genai.Client(api_key=api_key)
    config = types.GenerateVideosConfig(
        aspect_ratio="9:16",
        duration_seconds=int(duration_seconds),
    )

    models_to_try = [primary_model.strip() or DEFAULT_VIDEO_MODEL]
    fb = fallback_model.strip()
    if fb and fb not in models_to_try:
        models_to_try.append(fb)

    last_error: Exception | None = None
    for idx, model_name in enumerate(models_to_try):
        try:
            operation = client.models.generate_videos(
                model=model_name,
                prompt=clean_prompt,
                image=image_arg,
                config=config,
            )
            elapsed = 0.0
            while not getattr(operation, "done", False):
                if elapsed >= max_wait_sec:
                    raise TimeoutError(
                        f"Quá thời gian chờ {max_wait_sec}s khi tạo video bằng {model_name}."
                    )
                time.sleep(poll_interval)
                elapsed += poll_interval
                operation = client.operations.get(operation)

            op_error = getattr(operation, "error", None)
            if op_error:
                raise RuntimeError(f"Veo trả về lỗi: {op_error}")

            result = getattr(operation, "response", None) or getattr(operation, "result", None)
            generated_videos = getattr(result, "generated_videos", None) or []
            if not generated_videos:
                raise RuntimeError("Veo không trả về video nào.")

            video_obj = generated_videos[0].video
            output_path.parent.mkdir(parents=True, exist_ok=True)
            raw_bytes = getattr(video_obj, "video_bytes", None)
            if not raw_bytes:
                downloaded = client.files.download(file=video_obj)
                if isinstance(downloaded, (bytes, bytearray)):
                    raw_bytes = bytes(downloaded)
                elif hasattr(downloaded, "read"):
                    raw_bytes = downloaded.read()

            if raw_bytes:
                output_path.write_bytes(raw_bytes)
            elif hasattr(video_obj, "save"):
                video_obj.save(str(output_path))
            else:
                raise RuntimeError("Không đọc được dữ liệu MP4 từ phản hồi Veo.")

            return output_path, model_name
        except Exception as exc:
            last_error = exc
            has_next = idx + 1 < len(models_to_try)
            if has_next and _is_retryable_model_error(exc):
                continue
            raise RuntimeError(
                f"Không thể tạo clip AI bằng Veo ({model_name}): {exc}\n"
                "Lưu ý: API Google Veo yêu cầu tài khoản Google AI Studio có bật thanh toán (Pay-as-you-go). "
                "Với gói tiết kiệm 0đ, bạn có thể dùng nút '🎨 Tạo 2 ảnh AI' (hoặc tải ảnh từ ngoài) rồi bấm "
                "'🎬 Tạo video 15s cho Cảnh' để FFmpeg tạo chuyển động Ken Burns mượt mà không tốn phí Veo!"
            ) from exc

    raise RuntimeError(f"Không thể tạo clip AI bằng Veo: {last_error}")
