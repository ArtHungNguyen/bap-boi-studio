"""Schema Pydantic ép Gemini API trả về đúng cấu trúc kịch bản 4 cảnh x 15 giây."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

SUPPORTED_TRANSITIONS: dict[str, str] = {
    "circleopen": "Mở vòng tròn hoạt hình (Circle Open)",
    "smoothleft": "Lướt mượt sang trái (Smooth Left)",
    "smoothright": "Lướt mượt sang phải (Smooth Right)",
    "smoothup": "Cuộn mượt lên trên (Smooth Up)",
    "zoomin": "Phóng sâu điện ảnh (Zoom In)",
    "slideleft": "Trượt khung trái (Slide Left)",
    "slideright": "Trượt khung phải (Slide Right)",
    "slideup": "Trượt khung lên (Slide Up)",
    "wipeleft": "Quét ngang trái (Wipe Left)",
    "wiperight": "Quét ngang phải (Wipe Right)",
    "radial": "Quét xoay đồng hồ (Radial)",
    "diagtl": "Quét chéo điện ảnh (Diagonal)",
    "fade": "Mờ chồng mượt mà (Crossfade)",
    "fadewhite": "Chớp sáng trắng (Flash White)",
    "fadeblack": "Chuyển tối điện ảnh (Fade Black)",
    "dissolve": "Tan biến mềm (Dissolve)",
}

DEFAULT_SCENE_TRANSITIONS = ["smoothleft", "zoomin", "slideright", "fade"]


def normalize_transition_name(name: str | None, fallback: str = "smoothleft") -> str:
    """Chuẩn hóa tên chuyển cảnh FFmpeg xfade hợp lệ."""
    clean = (name or "").strip().lower()
    if clean in SUPPORTED_TRANSITIONS:
        return clean
    return fallback if fallback in SUPPORTED_TRANSITIONS else "smoothleft"


class Scene(BaseModel):
    """Một phân cảnh 15 giây trong video Shorts 60 giây."""

    scene_index: int = Field(..., description="Thứ tự cảnh từ 1 đến 4")
    duration_sec: int = Field(15, description="Thời lượng cố định của cảnh là 15 giây")
    scene_title_vi: str = Field(..., description="Tên ngắn gọn của cảnh bằng tiếng Việt")
    dialogue_vi: str = Field(
        ...,
        description="Lời thoại / lời kể tiếng Việt tự nhiên cho 15 giây (~35-40 từ)",
    )
    camera_action_vi: str = Field(
        ...,
        description="Mô tả góc máy, hành động và biểu cảm của chị Bối (4 tuổi) & em Bắp (4 tháng tuổi) bằng tiếng Việt",
    )
    image_prompt_en: str = Field(
        ...,
        description=(
            "Prompt tiếng Anh chi tiết để tạo ảnh tĩnh 3D keyframe (9:16), "
            "giữ đúng tạo hình và độ tuổi của chị Bối 4 tuổi (áo trắng trái tim, váy jean, tóc buộc 2 bên) và em bé sơ sinh Bắp 4 tháng tuổi (body/yếm vàng)"
        ),
    )
    video_prompt_en: str = Field(
        ...,
        description=(
            "Prompt tiếng Anh điện ảnh mô tả chuyển động liên tục, biểu cảm, góc máy mượt cho clip AI 15 giây"
        ),
    )
    transition_to_next: str = Field(
        "smoothleft",
        description=(
            "Mã hiệu ứng chuyển cảnh sang cảnh kế tiếp (chọn từ: smoothleft, smoothright, "
            "smoothup, zoomin, circleopen, slideleft, slideright, radial, diagtl, fadewhite, dissolve)"
        ),
    )


class EpisodeScript(BaseModel):
    """Kịch bản hoàn chỉnh của một tập YouTube Shorts 60 giây cho Bối Bắp Channel."""

    episode_id: str = Field("", description="Mã tập phim (để trống nếu chưa lưu)")
    idea_vi: str = Field(..., description="Ý tưởng gốc bằng tiếng Việt")
    image_analysis_vi: str = Field(
        "",
        description=(
            "Bản phân tích chi tiết nội dung ảnh AI đầu vào: nhân vật, trang phục, "
            "biểu cảm, hành động, đồ vật nổi bật, bối cảnh và tông màu (để trống nếu tạo từ chữ)"
        ),
    )
    title_vi: str = Field(..., description="Tiêu đề YouTube Shorts hấp dẫn dưới 70 ký tự")
    description_vi: str = Field(
        ...,
        description="Mô tả ngắn đăng YouTube Shorts (góc nhìn gia đình hài hước)",
    )
    intro_transition: str = Field(
        "circleopen",
        description="Mã hiệu ứng chuyển cảnh từ Video Intro vào Cảnh 1 (ví dụ: circleopen, zoomin, smoothup, fadewhite)",
    )
    hashtags: list[str] = Field(
        default_factory=list,
        description="Danh sách 5-8 hashtag tiếng Việt/tiếng Anh bắt đầu bằng dấu #",
    )
    scenes: list[Scene] = Field(
        ...,
        description="Danh sách đúng 4 cảnh liên tiếp (scene_index 1, 2, 3, 4), mỗi cảnh 15 giây",
    )

    @model_validator(mode="after")
    def _validate_four_scenes(self) -> "EpisodeScript":
        """Đảm bảo kịch bản luôn có đúng 4 cảnh x 15 giây và chuẩn hóa hiệu ứng chuyển cảnh."""
        if len(self.scenes) != 4:
            raise ValueError(f"Kịch bản phải có đúng 4 cảnh, hiện nhận được {len(self.scenes)} cảnh.")
        self.intro_transition = normalize_transition_name(self.intro_transition, fallback="circleopen")
        for idx, scene in enumerate(self.scenes, start=1):
            scene.scene_index = idx
            scene.duration_sec = 15
            scene.transition_to_next = normalize_transition_name(
                scene.transition_to_next,
                fallback=DEFAULT_SCENE_TRANSITIONS[idx - 1],
            )
        return self

    @property
    def full_dialogue_vi(self) -> str:
        """Gộp toàn bộ lời thoại tiếng Việt của 4 cảnh thành 1 đoạn liền mạch."""
        return " ".join(s.dialogue_vi.strip() for s in self.scenes if s.dialogue_vi.strip())

    @property
    def total_word_count(self) -> int:
        """Đếm tổng số từ tiếng Việt trong lời thoại 60 giây."""
        return len(self.full_dialogue_vi.split())
