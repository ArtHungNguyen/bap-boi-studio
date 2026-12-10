"""Sinh kịch bản 4 cảnh x 15s bằng Google GenAI SDK chính thức (google-genai)."""

from __future__ import annotations

import io
import json
import re
import unicodedata
from pathlib import Path

from google import genai
from google.genai import types
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel

from src.config import (
    DEFAULT_GEMINI_MODEL,
    FALLBACK_GEMINI_MODEL,
    IMAGE_EXTENSIONS,
    PROFILE_PATH,
    create_episode_dirs,
    get_gemini_api_key,
    get_gemini_models,
    get_episode_paths,
    list_episodes,
)
from src.schemas import (
    DEFAULT_SCENE_TRANSITIONS,
    SUPPORTED_TRANSITIONS,
    EpisodeScript,
    normalize_transition_name,
)


def load_character_profile() -> dict:
    """Đọc hồ sơ ngoại hình & tính cách cố định của Bắp và Bối."""
    if not PROFILE_PATH.exists():
        raise FileNotFoundError(f"Không tìm thấy hồ sơ nhân vật tại {PROFILE_PATH}")
    return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))


def slugify_vi(text: str, max_len: int = 30) -> str:
    """Chuyển tiêu đề/ý tưởng tiếng Việt thành tên thư mục ASCII an toàn."""
    normalized = text.replace("đ", "d").replace("Đ", "D")
    normalized = unicodedata.normalize("NFKD", normalized)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_text).strip("_")
    if len(slug) > max_len:
        slug = slug[:max_len].rstrip("_")
    return slug or "tap_moi"


def next_episode_id(idea_vi: str) -> str:
    """Tạo mã tập mới dạng EP001_slug dựa trên các tập hiện có."""
    existing = list_episodes()
    max_num = 0
    for ep_name in existing:
        match = re.match(r"^EP(\d+)", ep_name, re.IGNORECASE)
        if match:
            max_num = max(max_num, int(match.group(1)))
    next_num = max_num + 1
    return f"EP{next_num:03d}_{slugify_vi(idea_vi)}"


def _build_system_instruction(profile: dict) -> str:
    """Tạo system prompt nhúng cố định vai vế, độ tuổi, ngoại hình 2 bé và cấu trúc 4x15s."""
    boi = profile["characters"]["boi"]
    bap = profile["characters"]["bap"]
    return f"""Bạn là biên kịch chuyên sáng tạo nội dung YouTube Shorts hoạt hình 3D cho kênh "{profile['channel_name']}".

ĐỐI TƯỢNG KHÁN GIẢ & PHONG CÁCH:
- Đối tượng chính: {profile['target_audience']}
- Phong cách hình ảnh: {profile['style_vi']}

HỒ SƠ NHÂN VẬT & QUY TẮC VAI VẾ BẮT BUỘC (TUYỆT ĐỐI KHÔNG ĐẢO LỘN):
1. Bé Bối (CHỊ GÁI — 4 TUỔI): {boi['role_vi']}.
   - Ngoại hình Việt: {boi['appearance_vi']}
   - Ngoại hình Anh: {boi['appearance_en']}
2. Bé Bắp (EM TRAI — 4 THÁNG TUỔI): {bap['role_vi']}.
   - Ngoại hình Việt: {bap['appearance_vi']}
   - Ngoại hình Anh: {bap['appearance_en']}
- QUY TẮC ĐỘ TUỔI CỰC KỲ QUAN TRỌNG:
  * Bối là CHỊ GÁI 4 tuổi nên biết nói lưu loát, lanh lợi, thích chăm em, dỗ em hoặc bày trò trêu em.
  * Bắp là EM TRAI SƠ SINH mới 4 tháng tuổi: KHÔNG BAO GIỜ cho Bắp nói tiếng người hoàn chỉnh, KHÔNG cho Bắp tự đi đứng hay chạy nhảy. Bắp chỉ cười toe toét, bập bẹ "ơ a, hi hi", khua tay chân, bú bình, nằm nôi/thảm chơi hoặc tựa lưng chơi cùng chị Bối.
  * Lời thoại (`dialogue_vi`) là lời của chị Bối nói với em Bắp và/hoặc giọng dẫn chuyện ấm áp, hài hước của ba mẹ.
- Lưu ý đồng nhất hình ảnh: {profile['consistency_notes_en']}
- Phong cách tiếng Anh chuẩn: {profile['style_en']}

YÊU CẦU KỊCH BẢN 60 GIÂY (ĐÚNG 4 CẢNH × 15 GIÂY):
- Cảnh 1 (0-15s - Hook): Mở đầu gây tò mò hoặc tình huống đáng yêu/dở khóc dở cười ngay 3 giây đầu giữa hai chị em Bối & Bắp.
- Cảnh 2 (15-30s - Diễn biến): Chị Bối (4 tuổi) bày trò, giải thích kiểu "chị cả người lớn" hoặc dỗ em; bé Bắp (4 tháng tuổi) phản ứng ngây thơ bằng nụ cười, bập bẹ, khua tay chân.
- Cảnh 3 (30-45s - Cao trào/Bất ngờ): Bước ngoặt hài hước, dễ thương đúng chất sinh hoạt gia đình Việt có 2 con nhỏ.
- Cảnh 4 (45-60s - Kết ấm áp/Bật cười): Câu chốt duyên dáng của chị Bối hoặc người kể chuyện, gợi bình luận đồng cảm của phụ huynh.
- Tổng lời thoại tiếng Việt của cả 4 cảnh khoảng 135-165 từ (mỗi cảnh ~34-42 từ) để đọc vừa khít 60 giây.
- Mỗi cảnh đều có:
  * `image_prompt_en`: Prompt tạo ảnh tĩnh 3D keyframe tỷ lệ dọc 9:16, luôn mô tả đúng tỷ lệ cơ thể (Bối là bé gái 4 tuổi cao lớn hơn hẳn em bé sơ sinh Bắp 4 tháng tuổi).
  * `video_prompt_en`: Prompt mô tả chuyển động điện ảnh liên tục (cử chỉ, biểu cảm, góc máy dolly/pan mượt, ánh sáng sống động) cho thước phim AI 15 giây (không phải cảnh đứng yên).
  * `transition_to_next`: Chọn 1 hiệu ứng chuyển cảnh bắt mắt từ danh sách: {", ".join(SUPPORTED_TRANSITIONS.keys())}. Tránh chọn trùng lặp liên tiếp giữa các cảnh!
- `intro_transition`: Chọn 1 hiệu ứng mở màn ấn tượng từ Video Intro vào Cảnh 1 (ví dụ `circleopen`, `zoomin`, `smoothup`, `fadewhite`).
- `hashtags` bắt buộc gồm 5-8 hashtag bắt đầu bằng `#`, không khoảng trắng.
"""


def _is_retryable_model_error(exc: Exception) -> bool:
    """Kiểm tra lỗi hạn mức 429 hoặc không tìm thấy model để fallback."""
    msg = str(exc).upper()
    keywords = (
        "429",
        "RESOURCE_EXHAUSTED",
        "RATE_LIMIT",
        "QUOTA",
        "404",
        "NOT_FOUND",
        "UNAVAILABLE",
        "503",
    )
    return any(k in msg for k in keywords)


def prepare_image_parts(
    images: list[tuple[str, bytes]],
    max_side: int = 1600,
) -> list[types.Part]:
    """Kiểm tra, tối ưu kích thước ảnh bằng Pillow và đóng gói thành Gemini Part."""
    if not images:
        raise ValueError("Vui lòng tải lên ít nhất 1 ảnh AI để phân tích.")

    parts: list[types.Part] = []
    for idx, (filename, raw_bytes) in enumerate(images, start=1):
        if not raw_bytes:
            raise ValueError(f"Ảnh thứ {idx} ({filename}) bị rỗng.")
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                img.load()
                if max(img.size) > max_side:
                    img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)

                out_buf = io.BytesIO()
                ext = Path(filename).suffix.lower()
                if ext == ".png" and img.mode in ("RGBA", "LA", "P"):
                    img.save(out_buf, format="PNG")
                    mime_type = "image/png"
                else:
                    if img.mode != "RGB":
                        img = img.convert("RGB")
                    img.save(out_buf, format="JPEG", quality=92)
                    mime_type = "image/jpeg"

                parts.append(
                    types.Part.from_bytes(data=out_buf.getvalue(), mime_type=mime_type)
                )
        except UnidentifiedImageError as exc:
            raise ValueError(
                f"Không đọc được file ảnh `{filename}`. Hãy dùng định dạng PNG, JPG hoặc WEBP."
            ) from exc
    return parts


def _call_gemini_structured(
    contents,
    system_instruction: str,
    primary_model: str | None = None,
    fallback_model: str | None = None,
) -> tuple[EpisodeScript, str]:
    """Gọi Gemini API với response_schema=EpisodeScript và tự fallback khi lỗi 429."""
    api_key = get_gemini_api_key()
    if not api_key:
        raise ValueError(
            "Chưa cấu hình GEMINI_API_KEY. Hãy lấy API key miễn phí từ Google AI Studio "
            "và lưu vào file .env hoặc nhập ở thanh bên trái."
        )

    env_primary, env_fallback = get_gemini_models()
    model_primary = (primary_model or env_primary or DEFAULT_GEMINI_MODEL).strip()
    model_fallback = (fallback_model or env_fallback or FALLBACK_GEMINI_MODEL).strip()

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        response_mime_type="application/json",
        response_schema=EpisodeScript,
        temperature=0.8,
    )

    models_to_try = [model_primary]
    if model_fallback and model_fallback != model_primary:
        models_to_try.append(model_fallback)

    last_error: Exception | None = None
    for idx, model_name in enumerate(models_to_try):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=config,
            )
            parsed = getattr(response, "parsed", None)
            if isinstance(parsed, EpisodeScript):
                return parsed, model_name
            if response.text:
                return EpisodeScript.model_validate_json(response.text), model_name
            raise RuntimeError("Gemini trả về nội dung rỗng.")
        except Exception as exc:
            last_error = exc
            has_next = idx + 1 < len(models_to_try)
            if has_next and _is_retryable_model_error(exc):
                continue
            raise RuntimeError(
                f"Lỗi khi gọi Gemini API ({model_name}): {exc}"
            ) from exc

    raise RuntimeError(f"Không thể tạo kịch bản từ Gemini API: {last_error}")


def generate_episode_script(
    idea_vi: str,
    primary_model: str | None = None,
    fallback_model: str | None = None,
) -> tuple[EpisodeScript, str]:
    """Gọi Gemini API sinh kịch bản 4x15s từ ý tưởng chữ, tự fallback khi lỗi 429."""
    clean_idea = idea_vi.strip()
    if not clean_idea:
        raise ValueError("Vui lòng nhập ý tưởng tập phim trước khi tạo kịch bản.")

    profile = load_character_profile()
    system_instruction = _build_system_instruction(profile)
    user_prompt = (
        f"Hãy viết kịch bản YouTube Shorts 60 giây (đúng 4 cảnh x 15 giây) "
        f"cho ý tưởng sau:\n\"{clean_idea}\""
    )

    script, model_name = _call_gemini_structured(
        contents=user_prompt,
        system_instruction=system_instruction,
        primary_model=primary_model,
        fallback_model=fallback_model,
    )
    script.idea_vi = clean_idea
    return script, model_name


def generate_script_from_images(
    images: list[tuple[str, bytes]],
    extra_hint_vi: str = "",
    primary_model: str | None = None,
    fallback_model: str | None = None,
) -> tuple[EpisodeScript, str]:
    """Phân tích 1 hoặc nhiều ảnh tạo bằng AI rồi dựng kịch bản 4 cảnh x 15s đồng nhất với ảnh."""
    image_parts = prepare_image_parts(images)
    profile = load_character_profile()
    system_instruction = _build_system_instruction(profile)

    count = len(image_parts)
    hint_block = (
        f"\nGỢI Ý THÊM TỪ NGƯỜI DÙNG:\n\"{extra_hint_vi.strip()}\"\n"
        if extra_hint_vi.strip()
        else ""
    )
    multi_note = (
        "Vì chỉ có 1 ảnh đầu vào, hãy lấy khoảnh khắc, trang phục, đồ vật và bối cảnh trong ảnh này "
        "làm điểm neo trung tâm rồi sáng tạo diễn biến trước/sau tự nhiên xuyên suốt 4 cảnh 15 giây."
        if count == 1
        else f"Có {count} ảnh theo thứ tự Ảnh 1 → Ảnh {count}. Hãy bám sát trình tự hình ảnh và cảm xúc của từng ảnh để sắp xếp mạch truyện 4 cảnh thật khớp."
    )

    user_prompt = f"""Hãy quan sát thật kỹ {count} bức ảnh tạo bằng AI đính kèm (theo thứ tự Ảnh 1 đến Ảnh {count}) và thực hiện 2 nhiệm vụ:
1. Điền thật chi tiết vào trường `image_analysis_vi` bằng tiếng Việt: mô tả từng ảnh có những nhân vật nào (lưu ý đúng vai vế: Bối là chị gái 4 tuổi, Bắp là em trai sơ sinh 4 tháng tuổi nếu 2 bé xuất hiện), trang phục, kiểu tóc, biểu cảm khuôn mặt, hành động, đồ vật nổi bật, bối cảnh không gian và tông màu.
2. Dựa trực tiếp trên những chi tiết vừa phân tích để dựng một kịch bản YouTube Shorts 60 giây hoàn chỉnh (đúng 4 cảnh × 15 giây, tổng ~135–165 từ tiếng Việt, góc nhìn hài hước gia đình):
   - {multi_note}
   - Trong `image_prompt_en` và `video_prompt_en` của cả 4 cảnh, hãy giữ nguyên trang phục, đồ vật, bối cảnh và đúng độ tuổi (chị Bối 4 tuổi, em Bắp 4 tháng tuổi) quan sát được từ ảnh đầu vào.{hint_block}"""

    contents: list = [*image_parts, user_prompt]
    script, model_name = _call_gemini_structured(
        contents=contents,
        system_instruction=system_instruction,
        primary_model=primary_model,
        fallback_model=fallback_model,
    )
    if extra_hint_vi.strip():
        script.idea_vi = extra_hint_vi.strip()
    elif not script.idea_vi.strip():
        script.idea_vi = script.title_vi.strip() or "Kịch bản từ ảnh AI"
    return script, model_name


def save_source_images(
    ep_id: str,
    images: list[tuple[str, bytes]],
    also_copy_to_inbox: bool = True,
) -> tuple[list[Path], list[Path]]:
    """Lưu ảnh AI gốc vào references/ và tùy chọn đưa vào inbox/ theo chuẩn scene_0X_a/b."""
    paths = create_episode_dirs(ep_id)
    ref_dir = paths["references"]
    inbox_dir = paths["inbox"]

    saved_refs: list[Path] = []
    saved_inbox: list[Path] = []
    for idx, (filename, raw_bytes) in enumerate(images, start=1):
        ext = Path(filename).suffix.lower()
        if ext not in IMAGE_EXTENSIONS:
            ext = ".png"

        ref_path = ref_dir / f"source_{idx:02d}{ext}"
        ref_path.write_bytes(raw_bytes)
        saved_refs.append(ref_path)

        if also_copy_to_inbox:
            scene_num = ((idx - 1) % 4) + 1
            slot_char = chr(ord("a") + ((idx - 1) // 4))
            inbox_path = inbox_dir / f"scene_{scene_num:02d}_{slot_char}{ext}"
            inbox_path.write_bytes(raw_bytes)
            saved_inbox.append(inbox_path)

    return saved_refs, saved_inbox


def save_episode_script(ep_id: str, script: EpisodeScript) -> Path:
    """Lưu kịch bản EpisodeScript vào episodes/<ep_id>/script.json."""
    paths = create_episode_dirs(ep_id)
    script.episode_id = ep_id
    paths["script"].write_text(
        script.model_dump_json(indent=2),
        encoding="utf-8",
    )
    return paths["script"]


def load_episode_script(ep_id: str) -> EpisodeScript | None:
    """Đọc kịch bản từ episodes/<ep_id>/script.json nếu tồn tại."""
    script_path = get_episode_paths(ep_id)["script"]
    if not script_path.exists():
        return None
    data = json.loads(script_path.read_text(encoding="utf-8"))
    return EpisodeScript.model_validate(data)


class _TransitionPlan(BaseModel):
    intro_transition: str
    scene_1_to_2: str
    scene_2_to_3: str
    scene_3_to_4: str


def recommend_transitions_ai(script: EpisodeScript | None) -> tuple[str, list[str]]:
    """Dùng Gemini AI chọn bộ chuyển cảnh FFmpeg xfade bắt mắt khớp nhịp cảm xúc từng cảnh."""
    default_intro = "circleopen"
    default_scenes = list(DEFAULT_SCENE_TRANSITIONS[:3])
    if script is None:
        return default_intro, default_scenes

    api_key = get_gemini_api_key()
    if not api_key:
        return default_intro, default_scenes

    allowed = ", ".join(f"{k} ({v})" for k, v in SUPPORTED_TRANSITIONS.items())
    scene_summary = "\n".join(
        f"- Cảnh {s.scene_index}: {s.scene_title_vi} | Hành động: {s.camera_action_vi} | Thoại: {s.dialogue_vi}"
        for s in script.scenes
    )
    prompt = f"""Hãy đóng vai đạo diễn dựng phim YouTube Shorts hoạt hình 3D.
Dựa trên nội dung 4 cảnh dưới đây, hãy chọn 4 hiệu ứng chuyển cảnh bắt mắt, tự nhiên và KHÔNG trùng lặp liên tiếp từ danh sách hợp lệ sau:
{allowed}

Kịch bản "{script.title_vi}":
{scene_summary}

Yêu cầu:
- `intro_transition`: chuyển từ Video Intro vào Cảnh 1 (gợi ý mở màn: circleopen, zoomin, smoothup, fadewhite).
- `scene_1_to_2`, `scene_2_to_3`, `scene_3_to_4`: chuyển giữa các cảnh theo nhịp hài hước/bất ngờ/ấm áp."""

    env_primary, env_fallback = get_gemini_models()
    client = genai.Client(api_key=api_key)
    cfg = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=_TransitionPlan,
        temperature=0.7,
    )

    for model_name in [env_primary or DEFAULT_GEMINI_MODEL, env_fallback or FALLBACK_GEMINI_MODEL]:
        try:
            resp = client.models.generate_content(model=model_name, contents=prompt, config=cfg)
            plan = getattr(resp, "parsed", None)
            if not isinstance(plan, _TransitionPlan) and resp.text:
                plan = _TransitionPlan.model_validate_json(resp.text)
            if isinstance(plan, _TransitionPlan):
                return (
                    normalize_transition_name(plan.intro_transition, "circleopen"),
                    [
                        normalize_transition_name(plan.scene_1_to_2, "smoothleft"),
                        normalize_transition_name(plan.scene_2_to_3, "zoomin"),
                        normalize_transition_name(plan.scene_3_to_4, "slideright"),
                    ],
                )
        except Exception:
            continue

    return default_intro, default_scenes
