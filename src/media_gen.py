"""Tạo ảnh tĩnh keyframe (Gemini Image) và clip chuyển động (Google Veo) qua google-genai."""

from __future__ import annotations

import io
import time
from pathlib import Path

from google import genai
from google.genai import types
from PIL import Image, ImageDraw, ImageOps

from src.config import CHARACTERS_DIR, VIDEO_HEIGHT, VIDEO_WIDTH, get_gemini_api_key
from src.script_gen import _is_retryable_model_error, prepare_image_parts

DEFAULT_IMAGE_MODEL = "gemini-3.1-flash-lite-image"
FALLBACK_IMAGE_MODEL = "gemini-3.1-flash-image"
EXTRA_FALLBACK_IMAGE_MODEL = "gemini-2.5-flash-image"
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

    models_to_try: list[str] = []
    for cand in (
        primary_model.strip() or DEFAULT_IMAGE_MODEL,
        fallback_model.strip(),
        EXTRA_FALLBACK_IMAGE_MODEL,
    ):
        if cand and cand not in models_to_try:
            models_to_try.append(cand)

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
                "Bạn vẫn có thể tạo ảnh miễn phí trên web (Gemini/Kling/PixVerse) hoặc dùng nút Ghép ảnh mẫu Bắp & Bối 0đ."
            ) from exc

    raise RuntimeError(f"Không thể tạo ảnh AI: {last_error}")


def _make_pastel_canvas(palette: tuple[tuple[int, int, int], tuple[int, int, int]]) -> Image.Image:
    """Tạo nền chuyển sắc pastel dịu mắt 1080x1920 cho ảnh storyboard 0đ."""
    top_rgb, bot_rgb = palette
    img = Image.new("RGB", (VIDEO_WIDTH, VIDEO_HEIGHT))
    draw = ImageDraw.Draw(img)
    for y in range(VIDEO_HEIGHT):
        t = y / max(1, VIDEO_HEIGHT - 1)
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * t)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * t)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * t)
        draw.line([(0, y), (VIDEO_WIDTH, y)], fill=(r, g, b))
    return img


def _paste_rounded_card(
    canvas: Image.Image,
    src_path: Path,
    box: tuple[int, int, int, int],
    radius: int = 44,
    zoom_crop: float = 1.0,
) -> None:
    """Cắt tỉ lệ chuẩn, bo góc và dán ảnh nhân vật lên khung dọc 1080x1920."""
    x, y, w, h = box
    with Image.open(src_path) as raw:
        rgb = raw.convert("RGB")
        if zoom_crop > 1.0:
            cw = int(rgb.width / zoom_crop)
            ch = int(rgb.height / zoom_crop)
            cx0 = max(0, (rgb.width - cw) // 2)
            cy0 = max(0, (rgb.height - ch) // 3)
            rgb = rgb.crop((cx0, cy0, cx0 + cw, cy0 + ch))
        card = ImageOps.fit(rgb, (w, h), method=Image.Resampling.LANCZOS)

    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w, h], radius=radius, fill=255)

    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        [x - 8, y - 8, x + w + 8, y + h + 8],
        radius=radius + 6,
        fill=(255, 255, 255),
    )
    canvas.paste(card, (x, y), mask)


def generate_local_storyboard_images(
    scene_index: int,
    scene_title_vi: str,
    output_a: Path,
    output_b: Path,
) -> tuple[Path, Path]:
    """Tạo cặp ảnh 9:16 (1080x1920) từ ảnh gốc Bắp & Bối (dùng khi API tạo ảnh hết quota)."""
    palettes = [
        ((255, 238, 214), (255, 206, 174)),
        ((220, 244, 255), (186, 226, 250)),
        ((255, 228, 238), (248, 198, 218)),
        ((228, 248, 224), (194, 232, 194)),
    ]
    pal = palettes[(scene_index - 1) % len(palettes)]
    refs = get_character_ref_paths()
    bap_path = CHARACTERS_DIR / "bap_ref.png"
    boi_path = CHARACTERS_DIR / "boi_ref.png"

    output_a.parent.mkdir(parents=True, exist_ok=True)
    output_b.parent.mkdir(parents=True, exist_ok=True)

    # Ảnh A: Bố cục tổng thể 2 chị em Bắp & Bối (dành cho 5s đầu)
    canvas_a = _make_pastel_canvas(pal)
    if bap_path.is_file() and boi_path.is_file():
        _paste_rounded_card(canvas_a, bap_path, (90, 210, 900, 620), radius=42, zoom_crop=1.0)
        _paste_rounded_card(canvas_a, boi_path, (90, 880, 900, 620), radius=42, zoom_crop=1.0)
    elif refs:
        _paste_rounded_card(canvas_a, refs[0], (90, 260, 900, 1180), radius=48, zoom_crop=1.0)
    canvas_a.save(output_a, format="PNG")

    # Ảnh B: Cận cảnh biểu cảm luân phiên theo cảnh (dành cho 5s sau)
    canvas_b = _make_pastel_canvas((pal[1], pal[0]))
    focus_primary = boi_path if (scene_index % 2 == 0 and boi_path.is_file()) else bap_path
    focus_secondary = bap_path if focus_primary == boi_path else boi_path
    if focus_primary.is_file():
        _paste_rounded_card(canvas_b, focus_primary, (70, 200, 940, 840), radius=48, zoom_crop=1.22)
        if focus_secondary.is_file():
            _paste_rounded_card(canvas_b, focus_secondary, (210, 1085, 660, 420), radius=36, zoom_crop=1.15)
    elif refs:
        _paste_rounded_card(canvas_b, refs[0], (90, 240, 900, 1200), radius=48, zoom_crop=1.25)
    canvas_b.save(output_b, format="PNG")

    return output_a, output_b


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
