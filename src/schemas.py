"""Schema Pydantic ép Gemini API trả về đúng cấu trúc kịch bản 4 cảnh x 15 giây."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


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
        description="Mô tả góc máy, hành động và biểu cảm của Bắp & Bối bằng tiếng Việt",
    )
    image_prompt_en: str = Field(
        ...,
        description=(
            "Prompt tiếng Anh chi tiết để tạo ảnh tĩnh 3D keyframe (9:16), "
            "giữ đúng tạo hình của Bắp (áo trắng trái tim, váy jean, tóc buộc 2 bên) và Bối (yếm vàng)"
        ),
    )
    video_prompt_en: str = Field(
        ...,
        description=(
            "Prompt tiếng Anh ngắn gọn, giàu động tác cho bước tạo clip chuyển động 5 giây "
            "(Kling / PixVerse Image-to-Video)"
        ),
    )


class EpisodeScript(BaseModel):
    """Kịch bản hoàn chỉnh của một tập YouTube Shorts 60 giây cho Bắp Bối Channel."""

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
        """Đảm bảo kịch bản luôn có đúng 4 cảnh x 15 giây theo thứ tự 1..4."""
        if len(self.scenes) != 4:
            raise ValueError(f"Kịch bản phải có đúng 4 cảnh, hiện nhận được {len(self.scenes)} cảnh.")
        for idx, scene in enumerate(self.scenes, start=1):
            scene.scene_index = idx
            scene.duration_sec = 15
        return self

    @property
    def full_dialogue_vi(self) -> str:
        """Gộp toàn bộ lời thoại tiếng Việt của 4 cảnh thành 1 đoạn liền mạch."""
        return " ".join(s.dialogue_vi.strip() for s in self.scenes if s.dialogue_vi.strip())

    @property
    def total_word_count(self) -> int:
        """Đếm tổng số từ tiếng Việt trong lời thoại 60 giây."""
        return len(self.full_dialogue_vi.split())
