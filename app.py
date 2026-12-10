"""Giao diện điều khiển chính của Bắp Bối Studio (Gói 1 — Watch Folder siêu tiết kiệm)."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import streamlit as st

from src.config import (
    CHARACTERS_DIR,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_INTRO_PATH,
    FALLBACK_GEMINI_MODEL,
    SAFE_MARGIN_BOTTOM,
    check_ffmpeg_available,
    get_app_password,
    get_default_subtitle_font,
    get_episode_paths,
    get_fal_api_key,
    get_gemini_api_key,
    is_valid_media_file,
    is_windows,
    list_bgm_files,
    list_episodes,
    list_font_files,
    list_intro_files,
    list_reference_images,
    save_api_key_to_env,
    save_fal_key_to_env,
)
from src.fal_video_gen import FAL_VIDEO_MODELS, generate_cinematic_scene_15s_fal
from src.flow_video_gen import (
    DEFAULT_FLOW_MODEL,
    FLOW_VIDEO_MODELS,
    FLOW_WEB_URL,
    build_flow_scenebuilder_prompts,
    generate_cinematic_scene_15s_flow,
    import_flow_clips_to_scene_15s,
)
from src.intro_gen import ensure_default_intro, reset_default_intro, save_custom_intro
from src.media_gen import (
    DEFAULT_IMAGE_MODEL,
    DEFAULT_VIDEO_MODEL,
    FALLBACK_IMAGE_MODEL,
    FALLBACK_VIDEO_MODEL,
    generate_local_storyboard_images,
    generate_scene_image_gemini,
    generate_scene_video_veo,
    get_character_ref_paths,
)
from src.schemas import SUPPORTED_TRANSITIONS, EpisodeScript
from src.script_gen import (
    generate_episode_script,
    generate_script_from_images,
    load_episode_script,
    next_episode_id,
    recommend_transitions_ai,
    save_episode_script,
    save_source_images,
)
from src.subtitle_gen import generate_karaoke_ass
from src.video_builder import build_final_video, build_scene_15s, probe_media, scan_inbox
from src.voice_gen import (
    VOICE_OPTIONS,
    generate_aligned_episode_voice,
    generate_edge_tts,
    get_audio_duration,
    process_recorded_voice,
)

st.set_page_config(
    page_title="Bối Bắp Studio — Xưởng Shorts 60s",
    page_icon="🎬",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _open_folder(folder_path: Path) -> None:
    """Mở thư mục trên Windows File Explorer (bỏ qua nếu đang chạy trên Web/Cloud)."""
    folder_path.mkdir(parents=True, exist_ok=True)
    if not is_windows():
        st.info("Nút mở Explorer chỉ dùng trên máy tính Windows. Trên điện thoại/web hãy dùng nút Tải về bên dưới.")
        return
    try:
        os.startfile(str(folder_path))
    except Exception as exc:
        st.error(f"Không mở được thư mục {folder_path}: {exc}")


def _check_mobile_password() -> None:
    """Khóa mật khẩu tùy chọn khi chia sẻ link online qua Cloudflare Tunnel hoặc Streamlit Cloud."""
    expected_pw = get_app_password()
    if not expected_pw:
        return
    if st.session_state.get("authenticated_user"):
        return

    st.title("🔒 Bối Bắp Studio — Đăng nhập")
    st.caption("Ứng dụng đang được bảo vệ bằng mật khẩu (`APP_PASSWORD`).")
    entered = st.text_input("Nhập mật khẩu truy cập", type="password", key="login_pw_input")
    if st.button("🔓 Mở ứng dụng", type="primary"):
        if entered == expected_pw:
            st.session_state["authenticated_user"] = True
            st.rerun()
        else:
            st.error("Mật khẩu chưa đúng.")
    st.stop()


def _set_sample_idea(text: str) -> None:
    st.session_state["idea_input"] = text


def _handle_auto_intro_upload(up_file, prefix: str) -> None:
    """Tự động chuẩn hóa và lưu video Intro làm mặc định ngay khi người dùng vừa chọn file."""
    if up_file is None:
        return
    data = up_file.getvalue()
    fp = f"{prefix}:{up_file.name}:{len(data)}"
    if st.session_state.get("intro_upload_err_fp") == fp:
        return
    intro_nonce = st.session_state.get("intro_up_nonce", 0)
    with st.spinner("Đang tự động chuẩn hóa & lưu Video Intro mặc định (1080×1920)..."):
        try:
            ext = Path(up_file.name).suffix.lower() or ".mp4"
            save_custom_intro(data, ext=ext, dest_path=DEFAULT_INTRO_PATH)
            st.session_state["intro_up_nonce"] = intro_nonce + 1
            st.session_state["intro_flash_msg"] = f"Đã lưu `{up_file.name}` làm Video Intro mặc định!"
            st.rerun()
        except Exception as exc:
            st.session_state["intro_upload_err_fp"] = fp
            st.error(f"Lỗi lưu Intro: {exc}")


def _render_sidebar() -> str | None:
    """Thanh bên trái: kiểm tra môi trường, hồ sơ Bối & Bắp, API key và chọn tập phim."""
    with st.sidebar:
        st.title("🎬 Bối Bắp Studio")
        st.caption("👧 Chị Bối (4 tuổi) · 👶 Em Bắp (4 tháng tuổi)")

        st.subheader("1. Trạng thái hệ thống")
        ffmpeg_ok, ffmpeg_msg = check_ffmpeg_available()
        if ffmpeg_ok:
            st.success("✅ FFmpeg đã sẵn sàng")
        else:
            st.error(f"❌ {ffmpeg_msg}")

        api_key = get_gemini_api_key()
        if api_key:
            st.success("✅ Đã cấu hình GEMINI_API_KEY")
        else:
            st.warning("⚠️ Chưa có GEMINI_API_KEY (chỉ cần cho Tab 1)")

        with st.expander("🔑 Nhập / Cập nhật GEMINI_API_KEY", expanded=not bool(api_key)):
            st.caption("Lấy khóa miễn phí tại Google AI Studio (không cần thẻ tín dụng).")
            new_key = st.text_input(
                "GEMINI_API_KEY",
                value=api_key,
                type="password",
                key="sidebar_api_key_input",
            )
            if st.button("💾 Lưu API Key vào .env", width="stretch"):
                save_api_key_to_env(new_key)
                st.success("Đã lưu GEMINI_API_KEY vào file .env!")
                st.rerun()

        fal_key = get_fal_api_key()
        if fal_key:
            st.success("✅ Đã cấu hình FAL_KEY (fal.ai)")
        else:
            st.info("ℹ️ Chưa có FAL_KEY (tùy chọn tạo video AI giá rẻ)")

        with st.expander("🎥 Nhập FAL_KEY (Tạo video chuyển động giá rẻ — fal.ai)", expanded=False):
            st.caption("Lấy API key tại `https://fal.ai/dashboard/keys` (MiniMax Fast chỉ ~$0.017/giây ≈ 6.500đ/cảnh 15s).")
            new_fal = st.text_input(
                "FAL_KEY",
                value=fal_key,
                type="password",
                key="sidebar_fal_key_input",
            )
            if st.button("💾 Lưu FAL_KEY vào .env", width="stretch"):
                save_fal_key_to_env(new_fal)
                st.success("Đã lưu FAL_KEY vào file .env!")
                st.rerun()

        with st.expander("🎬 Video Intro mặc định của kênh", expanded=False):
            if not is_valid_media_file(DEFAULT_INTRO_PATH, min_bytes=20000):
                try:
                    ensure_default_intro()
                except Exception:
                    pass
            if st.session_state.get("intro_flash_msg"):
                st.success(st.session_state.pop("intro_flash_msg"))
            if is_valid_media_file(DEFAULT_INTRO_PATH):
                st.video(str(DEFAULT_INTRO_PATH))
            intro_nonce = st.session_state.get("intro_up_nonce", 0)
            up_intro = st.file_uploader(
                "➕ Chọn video đã tạo để đặt làm Intro mặc định (tự lưu ngay)",
                type=["mp4", "mov", "mkv", "webm"],
                key=f"sidebar_intro_upload_{intro_nonce}",
            )
            _handle_auto_intro_upload(up_intro, "sb")
            if st.button("🔄 Khôi phục Intro hoạt hình Bối Bắp gốc", key="sb_reset_intro", width="stretch"):
                reset_default_intro()
                st.session_state["intro_up_nonce"] = intro_nonce + 1
                st.session_state["intro_flash_msg"] = "Đã khôi phục Intro hoạt hình Bối & Bắp gốc!"
                st.rerun()

        bap_ref = CHARACTERS_DIR / "bap_ref.png"
        boi_ref = CHARACTERS_DIR / "boi_ref.png"
        if bap_ref.exists() and boi_ref.exists():
            with st.expander("👧👶 Hồ sơ nhân vật Bối & Bắp", expanded=False):
                c_r1, c_r2 = st.columns(2)
                c_r1.image(str(boi_ref), caption="Chị Bối (4 tuổi)", width="stretch")
                c_r2.image(str(bap_ref), caption="Em Bắp (4 tháng)", width="stretch")
        else:
            st.info(
                "ℹ️ Chưa thấy `boi_ref.png` / `bap_ref.png` trong `assets/characters/`. "
                "Hãy chép ảnh chuẩn 2 bé vào đó để giữ đồng nhất khuôn mặt."
            )

        st.divider()
        st.subheader("2. Chọn tập phim")
        episodes = list_episodes()
        options = ["➕ Tạo tập mới ở Tab 1"] + episodes

        current = st.session_state.get("current_ep_id")
        if current not in episodes:
            current_index = 1 if episodes else 0
        else:
            current_index = options.index(current)

        selected = st.selectbox(
            "Tập đang làm việc",
            options=options,
            index=current_index,
            key="episode_selector",
        )
        active_ep = None if selected.startswith("➕") else selected
        st.session_state["current_ep_id"] = active_ep

        if active_ep:
            paths = get_episode_paths(active_ep)
            inbox_status = scan_inbox(active_ep)
            ready_count = sum(1 for s in inbox_status if s["ready"])
            st.markdown("**Tiến độ tập hiện tại:**")
            st.write(f"- Kịch bản: {'✅' if paths['script'].exists() else '⬜'}")
            st.write(f"- Giọng đọc: {'✅' if is_valid_media_file(paths['voice_full']) else '⬜'}")
            st.write(f"- Cảnh inbox/: **{ready_count}/4**")
            st.write(f"- Phụ đề .ass: {'✅' if is_valid_media_file(paths['captions_ass'], min_bytes=64) else '⬜'}")
            st.write(f"- Video 60s: {'✅' if is_valid_media_file(paths['final_video']) else '⬜'}")

        return active_ep


def _render_tab_script(active_ep: str | None) -> None:
    """Tab 1: Sinh kịch bản 4x15s từ ý tưởng chữ hoặc phân tích ảnh AI bằng Gemini API."""
    st.header("Tab 1 — Lên kịch bản 4 cảnh × 15 giây (Chi phí 0đ)")
    st.info(
        "**Vai vế cố định:** 👧 **Chị Bối (4 tuổi)** biết nói chuyện, lanh lợi, hay chăm & bày trò chơi cùng em; "
        "👶 **Em Bắp (4 tháng tuổi)** là em bé sơ sinh chỉ cười toe toét, bập bẹ 'ơ a' & khua tay chân đáng yêu.",
        icon="🎭",
    )

    gen_mode = st.segmented_control(
        "Chọn nguồn dựng kịch bản",
        options=[
            "✍️ Tạo kịch bản từ ý tưởng (chữ)",
            "🖼️ Đưa ảnh AI — Phân tích & Dựng kịch bản",
        ],
        default="✍️ Tạo kịch bản từ ý tưởng (chữ)",
        key="script_gen_mode",
    )
    if not gen_mode:
        gen_mode = "✍️ Tạo kịch bản từ ý tưởng (chữ)"

    with st.expander("⚙️ Tùy chọn model Gemini (mặc định bậc miễn phí)"):
        c1, c2 = st.columns(2)
        primary_model = c1.text_input("Model chính", value=DEFAULT_GEMINI_MODEL)
        fallback_model = c2.text_input("Model dự phòng khi lỗi 429", value=FALLBACK_GEMINI_MODEL)

    if gen_mode.startswith("✍️"):
        col_s1, col_s2, col_s3 = st.columns(3)
        with col_s1:
            st.button(
                "💡 Mẫu 1: Chị Bối tập làm bác sĩ",
                on_click=_set_sample_idea,
                args=("Chị Bối 4 tuổi tập làm bác sĩ khám bệnh cho em Bắp 4 tháng tuổi đang nằm nôi cười toe toét",),
                width="stretch",
            )
        with col_s2:
            st.button(
                "💡 Mẫu 2: Trò ú òa dỗ em",
                on_click=_set_sample_idea,
                args=("Chị Bối bày trò ú òa chọc em Bắp 4 tháng tuổi cười khúc khích không ngừng",),
                width="stretch",
            )
        with col_s3:
            st.button(
                "💡 Mẫu 3: Đòi cho em uống sữa",
                on_click=_set_sample_idea,
                args=("Chị Bối đòi tự cầm bình cho em Bắp uống sữa và cái kết lấm lem hài hước",),
                width="stretch",
            )

        idea_text = st.text_area(
            "Ý tưởng tập phim mới",
            key="idea_input",
            placeholder="Ví dụ: Chị Bối 4 tuổi kể chuyện cổ tích cho em Bắp 4 tháng tuổi nghe nhưng ngủ gật trước em...",
            height=90,
        )

        if st.button("✨ Sinh kịch bản 4×15s bằng Gemini", type="primary"):
            if not idea_text.strip():
                st.error("Vui lòng nhập ý tưởng tập phim trước.")
            else:
                with st.spinner("Đang nhờ Gemini biên kịch 4 cảnh x 15s cho chị Bối & em Bắp..."):
                    try:
                        script_obj, used_model = generate_episode_script(
                            idea_vi=idea_text,
                            primary_model=primary_model,
                            fallback_model=fallback_model,
                        )
                        new_ep_id = next_episode_id(idea_text)
                        save_episode_script(new_ep_id, script_obj)
                        st.session_state["current_ep_id"] = new_ep_id
                        st.session_state["episode_selector"] = new_ep_id
                        st.success(f"Đã tạo tập mới `{new_ep_id}` bằng model `{used_model}`!")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Không thể tạo kịch bản: {exc}")
    else:
        uploaded_imgs = st.file_uploader(
            "Tải lên 1 đến 4 ảnh tạo bằng AI (.png, .jpg, .webp)",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
            key="ai_script_images",
        )
        if uploaded_imgs:
            if len(uploaded_imgs) > 4:
                st.warning("Khuyên dùng tối đa 4 ảnh (tương ứng 4 cảnh × 15s) để AI bám sát mạch truyện tốt nhất.")
            thumb_cols = st.columns(min(len(uploaded_imgs), 4))
            for idx, img_file in enumerate(uploaded_imgs):
                with thumb_cols[idx % 4]:
                    st.image(img_file.getvalue(), caption=f"Ảnh {idx + 1}: {img_file.name}", width="stretch")

        extra_hint = st.text_area(
            "Gợi ý thêm về câu chuyện hoặc góc nhìn (không bắt buộc)",
            placeholder="Ví dụ: Hãy làm tình huống hài hước khi Bối lỡ làm rơi bánh, kết thúc ấm áp...",
            height=80,
            key="ai_image_extra_hint",
        )
        copy_to_inbox = st.checkbox(
            "📥 Tự động đưa ảnh này vào thư mục inbox/ của tập mới (dùng làm ảnh động Ken Burns luôn)",
            value=True,
        )

        if st.button("🔍 Phân tích ảnh AI & Dựng kịch bản 4×15s", type="primary"):
            if not uploaded_imgs:
                st.error("Vui lòng tải lên ít nhất 1 ảnh AI trước khi phân tích.")
            else:
                with st.spinner("Đang phân tích hình ảnh AI và dựng kịch bản 4 cảnh × 15s..."):
                    try:
                        img_payload = [(f.name, f.getvalue()) for f in uploaded_imgs]
                        script_obj, used_model = generate_script_from_images(
                            images=img_payload,
                            extra_hint_vi=extra_hint,
                            primary_model=primary_model,
                            fallback_model=fallback_model,
                        )
                        slug_seed = script_obj.title_vi or extra_hint or "anh_ai"
                        new_ep_id = next_episode_id(slug_seed)
                        save_episode_script(new_ep_id, script_obj)
                        save_source_images(
                            new_ep_id,
                            img_payload,
                            also_copy_to_inbox=copy_to_inbox,
                        )
                        st.session_state["current_ep_id"] = new_ep_id
                        st.session_state["episode_selector"] = new_ep_id
                        st.success(f"Đã phân tích ảnh và tạo tập `{new_ep_id}` bằng model `{used_model}`!")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Không thể phân tích ảnh & tạo kịch bản: {exc}")

    if not active_ep:
        st.info("Hãy tạo tập mới ở trên hoặc chọn một tập có sẵn ở thanh bên trái để chỉnh sửa kịch bản.")
        return

    script = load_episode_script(active_ep)
    if not script:
        st.warning(f"Tập `{active_ep}` chưa có file `script.json`.")
        return

    st.divider()
    st.subheader(f"Biên tập kịch bản: `{active_ep}`")

    ref_images = list_reference_images(active_ep)
    if ref_images or script.image_analysis_vi.strip():
        with st.expander("🖼️ Ảnh AI gốc & Kết quả phân tích ảnh", expanded=True):
            if ref_images:
                ref_cols = st.columns(min(len(ref_images), 4))
                for idx, ref_path in enumerate(ref_images):
                    with ref_cols[idx % 4]:
                        st.image(str(ref_path), caption=ref_path.name, width="stretch")
            if script.image_analysis_vi.strip():
                st.markdown("**Phân tích chi tiết từ Gemini:**")
                st.write(script.image_analysis_vi)

    word_count = script.total_word_count
    if 125 <= word_count <= 175:
        st.success(f"Tổng độ dài lời thoại: **{word_count} từ** (rất chuẩn cho 60 giây).")
    else:
        st.info(f"Tổng độ dài lời thoại: **{word_count} từ** (khuyến nghị ~135–165 từ cho 60 giây).")

    with st.form(key=f"edit_script_form_{active_ep}"):
        title_vi = st.text_input("Tiêu đề YouTube Shorts", value=script.title_vi)
        description_vi = st.text_area("Mô tả video", value=script.description_vi, height=80)
        hashtags_str = st.text_input("Hashtags (cách nhau bởi dấu cách)", value=" ".join(script.hashtags))
        image_analysis_edit = script.image_analysis_vi
        if script.image_analysis_vi.strip():
            image_analysis_edit = st.text_area(
                "Phân tích ảnh AI (tùy chỉnh nếu cần)",
                value=script.image_analysis_vi,
                height=100,
                key=f"{active_ep}_img_analysis",
            )

        updated_scenes = []
        for scene in script.scenes:
            with st.expander(f"Cảnh {scene.scene_index}/4 (15s) — {scene.scene_title_vi}", expanded=True):
                s_title = st.text_input(
                    "Tên cảnh",
                    value=scene.scene_title_vi,
                    key=f"{active_ep}_title_{scene.scene_index}",
                )
                s_dialogue = st.text_area(
                    "Lời thoại tiếng Việt (15s)",
                    value=scene.dialogue_vi,
                    height=80,
                    key=f"{active_ep}_dial_{scene.scene_index}",
                )
                s_action = st.text_area(
                    "Góc máy & hành động (Việt)",
                    value=scene.camera_action_vi,
                    height=70,
                    key=f"{active_ep}_act_{scene.scene_index}",
                )
                s_img_prompt = st.text_area(
                    "Prompt tạo ảnh tĩnh 3D (English)",
                    value=scene.image_prompt_en,
                    height=85,
                    key=f"{active_ep}_imgp_{scene.scene_index}",
                )
                s_vid_prompt = st.text_area(
                    "Prompt tạo chuyển động 5s (English)",
                    value=scene.video_prompt_en,
                    height=75,
                    key=f"{active_ep}_vidp_{scene.scene_index}",
                )
                updated_scenes.append({
                    "scene_index": scene.scene_index,
                    "duration_sec": 15,
                    "scene_title_vi": s_title,
                    "dialogue_vi": s_dialogue,
                    "camera_action_vi": s_action,
                    "image_prompt_en": s_img_prompt,
                    "video_prompt_en": s_vid_prompt,
                })

        if st.form_submit_button("💾 Lưu chỉnh sửa kịch bản", type="primary"):
            tags = [t.strip() for t in hashtags_str.replace(",", " ").split() if t.strip()]
            new_script = EpisodeScript(
                episode_id=active_ep,
                idea_vi=script.idea_vi,
                image_analysis_vi=image_analysis_edit.strip(),
                title_vi=title_vi.strip(),
                description_vi=description_vi.strip(),
                hashtags=tags,
                scenes=updated_scenes,
            )
            save_episode_script(active_ep, new_script)
            st.success("Đã lưu thay đổi kịch bản vào script.json!")
            st.rerun()


def _render_tab_voice(active_ep: str | None) -> None:
    """Tab 2: Tạo giọng lồng tiếng miễn phí (edge-tts hoặc đổi tông thu âm cá nhân)."""
    st.header("Tab 2 — Tạo giọng lồng tiếng (Chi phí 0đ)")
    if not active_ep:
        st.info("Vui lòng tạo hoặc chọn một tập phim ở thanh bên trái trước.")
        return

    paths = get_episode_paths(active_ep)
    script = load_episode_script(active_ep)
    default_text = script.full_dialogue_vi if script else ""

    mode = st.segmented_control(
        "Chọn cách tạo giọng đọc",
        options=[
            "Chế độ A — Tự động bằng AI miễn phí (edge-tts)",
            "Chế độ B — Tự thu âm & Đổi tông em bé bằng FFmpeg",
        ],
        default="Chế độ A — Tự động bằng AI miễn phí (edge-tts)",
        key=f"voice_mode_{active_ep}",
    )
    if not mode:
        mode = "Chế độ A — Tự động bằng AI miễn phí (edge-tts)"

    if script is not None:
        w_cnt = script.total_word_count
        st.caption(f"📝 Độ dài lời thoại kịch bản: **{w_cnt} từ** (ước tính ~{w_cnt / 2.6:.0f}s đọc tự nhiên)")

    if mode.startswith("Chế độ A"):
        narration = st.text_area(
            "Lời thoại cần đọc (đã gộp 4 cảnh)",
            value=default_text,
            height=160,
            key=f"tts_text_{active_ep}",
        )
        c1, c2, c3 = st.columns(3)
        voice_id = c1.selectbox(
            "Giọng đọc",
            options=list(VOICE_OPTIONS.keys()),
            format_func=lambda k: VOICE_OPTIONS[k],
        )
        rate_pct = c2.slider("Tốc độ đọc (%)", min_value=-25, max_value=35, value=5, step=5)
        pitch_hz = c3.slider("Cao độ Pitch (Hz)", min_value=-20, max_value=60, value=30, step=5)
        align_per_scene = st.checkbox(
            "⏱️ Tự động căn khớp lời thoại theo đúng 4 mốc cảnh (0s – 15s – 30s – 45s)",
            value=script is not None,
            disabled=script is None,
        )

        if st.button("🔊 Tạo file voice_full.mp3", type="primary"):
            with st.spinner("Đang tổng hợp giọng đọc tiếng Việt miễn phí..."):
                try:
                    if align_per_scene and script is not None:
                        generate_aligned_episode_voice(
                            scene_dialogues=[s.dialogue_vi for s in script.scenes],
                            output_path=paths["voice_full"],
                            voice=voice_id,
                            rate_percent=rate_pct,
                            pitch_hz=pitch_hz,
                        )
                    else:
                        generate_edge_tts(
                            text=narration,
                            output_path=paths["voice_full"],
                            voice=voice_id,
                            rate_percent=rate_pct,
                            pitch_hz=pitch_hz,
                        )
                    st.success("Đã tạo xong `audio/voice_full.mp3`!")
                except Exception as exc:
                    st.error(f"Lỗi tạo giọng đọc: {exc}")
    else:
        st.write(
            "Thu âm giọng bạn trên điện thoại/máy tính rồi tải lên đây. "
            "FFmpeg sẽ nâng cao độ (giữ nguyên tốc độ nói) để nghe tự nhiên như em bé."
        )
        uploaded_audio = st.file_uploader(
            "Tải lên file thu âm (.mp3, .wav, .m4a, .ogg)",
            type=["mp3", "wav", "m4a", "ogg"],
            key=f"voice_upload_{active_ep}",
        )
        semitones = st.slider(
            "Mức nâng tông (Semitones — 3.5 đến 5.0 hợp giọng bé Bắp)",
            min_value=-4.0,
            max_value=8.0,
            value=4.0,
            step=0.5,
        )
        if st.button("🎛️ Đổi tông & Lưu voice_full.mp3", type="primary"):
            if not uploaded_audio:
                st.error("Vui lòng chọn file âm thanh thu âm trước.")
            else:
                with st.spinner("Đang xử lý giọng nói bằng FFmpeg..."):
                    try:
                        suffix = Path(uploaded_audio.name).suffix or ".wav"
                        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                            tmp.write(uploaded_audio.getvalue())
                            tmp_path = Path(tmp.name)
                        try:
                            process_recorded_voice(
                                input_path=tmp_path,
                                output_path=paths["voice_full"],
                                semitones=semitones,
                            )
                        finally:
                            tmp_path.unlink(missing_ok=True)
                        st.success("Đã xử lý và lưu xong `audio/voice_full.mp3`!")
                    except Exception as exc:
                        st.error(f"Lỗi xử lý file thu âm: {exc}")

    if is_valid_media_file(paths["voice_full"]):
        dur = get_audio_duration(paths["voice_full"])
        st.divider()
        st.subheader("Nghe thử giọng lồng tiếng hiện tại")
        st.caption(f"Thời lượng hiện tại: **{dur:.2f} giây** (mục tiêu chuẩn Shorts: ≤ 60 giây)")
        if dur > 60.5:
            st.warning("⚠️ Giọng đọc đang dài hơn 60 giây, hãy rút gọn lời thoại hoặc tăng tốc độ đọc nhẹ.")
        st.audio(str(paths["voice_full"]))
        st.download_button(
            "📥 Tải giọng đọc (voice_full.mp3)",
            data=paths["voice_full"].read_bytes(),
            file_name=f"{active_ep}_voice_full.mp3",
            mime="audio/mpeg",
        )


def _render_tab_watch_folder(active_ep: str | None) -> None:
    """Tab 3: Tạo thước phim chuyển động điện ảnh 15s (fal.ai giá rẻ) hoặc Watch Folder."""
    st.header("Tab 3 — Dựng 4 thước phim chuyển động 15 giây (4 × 15s)")
    if not active_ep:
        st.info("Vui lòng tạo hoặc chọn một tập phim ở thanh bên trái trước.")
        return

    paths = get_episode_paths(active_ep)
    script = load_episode_script(active_ep)
    scenes_status = scan_inbox(active_ep)
    ready_count = sum(1 for s in scenes_status if s["ready"])
    has_fal_key = bool(get_fal_api_key())
    has_gemini_key = bool(get_gemini_api_key())

    # Khối chọn nguồn tạo thước phim chuyển động thực sự 15s (Google Flow / fal.ai)
    with st.container(border=True):
        st.subheader("🎥 Nguồn tạo thước phim chuyển động điện ảnh 15 giây")
        video_source = st.segmented_control(
            "Chọn công nghệ tạo thước phim 15s:",
            options=[
                "🌐 Google Flow Web (0đ API)",
                "🌊 Google Flow API / Omni 1.2",
                "⚡ fal.ai Giá Rẻ Nhất",
            ],
            default="🌐 Google Flow Web (0đ API)",
            key="tab3_video_source",
        )
        if not video_source:
            video_source = "🌐 Google Flow Web (0đ API)"
        use_flow_web_mode = video_source.startswith("🌐")
        use_flow_api_mode = video_source.startswith("🌊")
        use_flow_source = use_flow_web_mode or use_flow_api_mode

        if use_flow_web_mode:
            fw1, fw2 = st.columns([2, 1])
            with fw1:
                st.info(
                    "**Cách dùng Google Flow Web (0đ phí API):**\n"
                    "1. Bấm **Mở Google Flow Web**, chọn ảnh `bap_ref.png` / `boi_ref.png` vào **Ingredients**.\n"
                    "2. Copy **Prompt Shot 1 (8s)** & **Prompt Extend** ở từng cảnh bên dưới để tạo video.\n"
                    "3. Kéo thả 1 hoặc nhiều clip MP4 vừa tải về vào ô thả file của cảnh — app tự ghép & chuẩn hóa đúng **15.0 giây**!"
                )
            with fw2:
                st.write("")
                st.link_button(
                    "🌐 Mở Google Flow Web",
                    FLOW_WEB_URL,
                    type="primary",
                    width="stretch",
                )
            flow_model_id = DEFAULT_FLOW_MODEL
            use_flow_ingredients = True
            fal_model_id = next(iter(FAL_VIDEO_MODELS.keys()))
            shot_style = "continuity_chain"
            img_src_mode = "character_or_gemini"
        elif use_flow_api_mode:
            fl1, fl2, fl3 = st.columns([2, 1.3, 1.2])
            flow_model_id = fl1.selectbox(
                "Model Google Flow / Omni 1.2 API",
                options=list(FLOW_VIDEO_MODELS.keys()),
                format_func=lambda k: FLOW_VIDEO_MODELS[k],
                index=0,
                key="tab3_flow_model",
            )
            use_flow_ingredients = fl2.checkbox(
                "Giữ mặt Bắp & Bối (Ingredients)",
                value=True,
                help="Truyền tối đa 3 ảnh nhân vật gốc vào Omni 1.2 / Veo 3.1 để giữ đồng nhất khuôn mặt.",
                key="tab3_flow_ingredients",
            )
            with fl3:
                st.write("")
                st.link_button("🌐 Mở Google Flow Web", FLOW_WEB_URL, width="stretch")

            if not has_gemini_key:
                st.warning("⚠️ Chưa có `GEMINI_API_KEY` để gọi Omni 1.2 / Flow API (bạn có thể chuyển sang tab **🌐 Google Flow Web** ngay bên trên).")
            else:
                st.caption("💡 **Omni 1.2** (`gemini-omni-1.2-flash`) có thể xuất thẳng 15s (rẻ hơn Veo 3.0 ~5–6 lần); **Veo 3.1** tự quay 8s + Extend 15s.")

            if st.button(
                "🌊 Tạo cả 4 thước phim 15s bằng Google Flow API / Omni 1.2",
                type="primary",
                disabled=(script is None or not has_gemini_key),
                width="stretch",
            ):
                paths["inbox"].mkdir(parents=True, exist_ok=True)
                paths["work"].mkdir(parents=True, exist_ok=True)
                pbar = st.progress(0, text="Đang kết nối Google Flow / Omni 1.2...")
                try:
                    for idx, sc in enumerate(script.scenes, start=1):
                        pbar.progress(int((idx - 1) * 25), text=f"Đang dựng Cảnh {idx}/4 ({flow_model_id})...")
                        generate_cinematic_scene_15s_flow(
                            scene_index=idx,
                            video_prompt_en=sc.video_prompt_en,
                            image_prompt_en=sc.image_prompt_en,
                            inbox_dir=paths["inbox"],
                            work_dir=paths["work"],
                            model_id=flow_model_id,
                            use_ingredients=use_flow_ingredients,
                        )
                    refreshed = scan_inbox(active_ep)
                    for s_info in refreshed:
                        if s_info["ready"]:
                            build_scene_15s(s_info, paths["work"])
                    pbar.progress(100, text="Hoàn tất 4 thước phim 15 giây!")
                    st.success("🎉 Đã tạo xong cả 4 thước phim 15s!")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

            # Giá trị mặc định dự phòng cho biến fal nếu chưa chọn fal
            fal_model_id = next(iter(FAL_VIDEO_MODELS.keys()))
            shot_style = "continuity_chain"
            img_src_mode = "character_or_gemini"
        else:
            fc1, fc2, fc3 = st.columns([2, 1.3, 1.3])
            fal_model_id = fc1.selectbox(
                "Chọn nguồn AI giá rẻ",
                options=list(FAL_VIDEO_MODELS.keys()),
                format_func=lambda k: FAL_VIDEO_MODELS[k]["label"],
                key="tab3_fal_model",
            )
            shot_style_label = fc2.selectbox(
                "Kiểu quay thước phim 15s",
                options=[
                    "Nối tiếp khung hình cuối liền mạch (Continuity)",
                    "2 góc máy điện ảnh (Chị Bắp ↔ Em Bối)",
                ],
                key="tab3_fal_shot_style",
            )
            shot_style = "two_angle_cut" if shot_style_label.startswith("2 góc") else "continuity_chain"
            img_src_label = fc3.selectbox(
                "Khung hình mở đầu",
                options=[
                    "Giữ mặt theo ảnh Bắp/Bối (hoặc ảnh đã có)",
                    "Tự vẽ bối cảnh 3D mới bằng Flux ($0.003)",
                ],
                key="tab3_fal_img_src",
            )
            img_src_mode = "flux" if img_src_label.startswith("Tự vẽ") else "character_or_gemini"

            if not has_fal_key:
                st.warning(
                    "⚠️ Chưa nhập `FAL_KEY` ở thanh bên trái (`🎥 Nhập FAL_KEY`). "
                    "MiniMax Hailuo-02 Fast chỉ khoảng ~$0.017/giây (~6.500đ/cảnh 15s)."
                )

            if st.button(
                "🎥 Tạo cả 4 thước phim chuyển động 15s (fal.ai)",
                type="primary",
                disabled=(script is None or not has_fal_key),
                width="stretch",
            ):
                paths["inbox"].mkdir(parents=True, exist_ok=True)
                paths["work"].mkdir(parents=True, exist_ok=True)
                status_log = st.empty()
                pbar = st.progress(0, text="Đang khởi tạo...")
                try:
                    for idx, sc in enumerate(script.scenes, start=1):
                        pbar.progress(int((idx - 1) * 25), text=f"Đang render thước phim Cảnh {idx}/4...")
                        generate_cinematic_scene_15s_fal(
                            scene_index=idx,
                            video_prompt_en=sc.video_prompt_en,
                            image_prompt_en=sc.image_prompt_en,
                            inbox_dir=paths["inbox"],
                            work_dir=paths["work"],
                            model_id=fal_model_id,
                            shot_style=shot_style,
                            image_source_mode=img_src_mode,
                            progress_cb=lambda m: status_log.info(m),
                        )
                    refreshed = scan_inbox(active_ep)
                    for s_info in refreshed:
                        if s_info["ready"]:
                            build_scene_15s(s_info, paths["work"])
                    pbar.progress(100, text="Hoàn tất cả 4 thước phim 15 giây!")
                    st.success("🎉 Đã tạo xong cả 4 thước phim chuyển động 15s chuẩn điện ảnh!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Lỗi tạo thước phim fal.ai: {exc}")

            flow_model_id = DEFAULT_FLOW_MODEL
            use_flow_ingredients = True

    col_btn1, col_btn2, col_btn3 = st.columns([1, 1, 1.4])
    with col_btn1:
        if st.button("📁 Mở thư mục inbox/", width="stretch"):
            _open_folder(paths["inbox"])
    with col_btn2:
        if st.button("🔄 Quét lại inbox/", width="stretch"):
            st.rerun()
    with col_btn3:
        if st.button(
            "🎬 Chuẩn hóa video 15s cho TẤT CẢ cảnh đã có file",
            disabled=ready_count == 0,
            width="stretch",
        ):
            paths["work"].mkdir(parents=True, exist_ok=True)
            built = 0
            with st.spinner("Đang chuẩn hóa video 15 giây cho các cảnh đã sẵn sàng..."):
                try:
                    for s_info in scenes_status:
                        if s_info["ready"]:
                            build_scene_15s(s_info, paths["work"])
                            built += 1
                    st.success(f"Đã chuẩn hóa xong video 15s cho {built} cảnh!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Lỗi khi chuẩn hóa video 15s: {exc}")

    with st.expander("⚙️ Công cụ phụ & Tùy chọn model Gemini Image / Google Veo"):
        mc1, mc2, mc3 = st.columns(3)
        img_model = mc1.text_input("Model tạo ảnh chính", value=DEFAULT_IMAGE_MODEL, key="tab3_img_model")
        img_fb_model = mc1.text_input("Model ảnh dự phòng", value=FALLBACK_IMAGE_MODEL, key="tab3_img_fb")
        vid_model = mc2.text_input("Model Veo chính", value=DEFAULT_VIDEO_MODEL, key="tab3_vid_model")
        vid_fb_model = mc2.text_input("Model Veo dự phòng", value=FALLBACK_VIDEO_MODEL, key="tab3_vid_fb")
        veo_dur = mc3.selectbox("Thời lượng clip Veo (giây)", options=[5, 8], index=1, key="tab3_veo_dur")

        if st.button(
            "🖼️ Tạo nhanh 4 cảnh bản nháp 0đ (Ảnh mẫu Ken Burns — không tốn phí API)",
            disabled=script is None,
            width="stretch",
        ):
            paths["inbox"].mkdir(parents=True, exist_ok=True)
            paths["work"].mkdir(parents=True, exist_ok=True)
            with st.spinner("Đang ghép nhanh 4 cảnh bản nháp từ ảnh mẫu Bắp & Bối..."):
                try:
                    for s_info in scenes_status:
                        idx = s_info["scene_index"]
                        if not s_info["ready"]:
                            sc = next((s for s in script.scenes if s.scene_index == idx), None) if script else None
                            generate_local_storyboard_images(
                                scene_index=idx,
                                scene_title_vi=sc.scene_title_vi if sc else f"Cảnh {idx}",
                                output_a=paths["inbox"] / f"scene_{idx:02d}_a.png",
                                output_b=paths["inbox"] / f"scene_{idx:02d}_b.png",
                            )
                    refreshed = scan_inbox(active_ep)
                    for s_info in refreshed:
                        if s_info["ready"]:
                            build_scene_15s(s_info, paths["work"])
                    st.success("Đã tạo xong bản nháp 4 cảnh 0đ!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Lỗi tạo bản nháp 0đ: {exc}")

    st.progress(ready_count / 4, text=f"Đã sẵn sàng {ready_count}/4 cảnh trong inbox/")

    for scene_info in scenes_status:
        idx = scene_info["scene_index"]
        scene_script = (
            next((s for s in script.scenes if s.scene_index == idx), None) if script else None
        )
        status_icon = "✅" if scene_info["ready"] else "⬜"
        scene_15s_path = paths["work"] / f"scene_{idx:02d}_15s.mp4"

        with st.container(border=True):
            st.subheader(f"{status_icon} Cảnh {idx:02d} (15 giây) — {scene_info['mode_label']}")

            if scene_script:
                st.write(f"**Lời thoại:** {scene_script.dialogue_vi}")
                c_p1, c_p2 = st.columns(2)
                with c_p1:
                    st.caption("Prompt tạo ảnh tĩnh 3D:")
                    st.code(scene_script.image_prompt_en, language=None)
                with c_p2:
                    st.caption("Prompt chuyển động điện ảnh (fal.ai / Kling / MiniMax):")
                    st.code(scene_script.video_prompt_en, language=None)

            act1, act2, act3, act4 = st.columns(4)
            with act1:
                if use_flow_web_mode:
                    st.link_button(
                        "🌐 Mở Flow Web",
                        FLOW_WEB_URL,
                        type="primary",
                        width="stretch",
                    )
                elif use_flow_api_mode:
                    btn_flow_label = "🌊 Thước phim 15s (Omni 1.2)" if "omni" in flow_model_id.lower() else "🌊 Thước phim 15s (Flow API)"
                    if st.button(
                        btn_flow_label,
                        key=f"gen_flow_{active_ep}_{idx}",
                        type="primary",
                        disabled=(scene_script is None or not has_gemini_key),
                        width="stretch",
                    ):
                        with st.spinner(f"Đang dựng thước phim 15s Cảnh {idx:02d} bằng {flow_model_id}..."):
                            try:
                                _, used_flow_desc = generate_cinematic_scene_15s_flow(
                                    scene_index=idx,
                                    video_prompt_en=scene_script.video_prompt_en,
                                    image_prompt_en=scene_script.image_prompt_en,
                                    inbox_dir=paths["inbox"],
                                    work_dir=paths["work"],
                                    model_id=flow_model_id,
                                    use_ingredients=use_flow_ingredients,
                                )
                                build_scene_15s(scan_inbox(active_ep)[idx - 1], paths["work"])
                                st.success(f"Đã tạo xong Cảnh {idx:02d} ({used_flow_desc})!")
                                st.rerun()
                            except Exception as exc:
                                st.error(str(exc))
                else:
                    if st.button(
                        "🎥 Thước phim 15s (fal.ai)",
                        key=f"gen_fal_{active_ep}_{idx}",
                        type="primary",
                        disabled=(scene_script is None or not has_fal_key),
                        width="stretch",
                    ):
                        msg_box = st.empty()
                        with st.spinner(f"Đang render thước phim chuyển động 15s cho Cảnh {idx:02d}..."):
                            try:
                                generate_cinematic_scene_15s_fal(
                                    scene_index=idx,
                                    video_prompt_en=scene_script.video_prompt_en,
                                    image_prompt_en=scene_script.image_prompt_en,
                                    inbox_dir=paths["inbox"],
                                    work_dir=paths["work"],
                                    model_id=fal_model_id,
                                    shot_style=shot_style,
                                    image_source_mode=img_src_mode,
                                    progress_cb=lambda m: msg_box.info(m),
                                )
                                build_scene_15s(scan_inbox(active_ep)[idx - 1], paths["work"])
                                st.success(f"Đã tạo xong thước phim 15s Cảnh {idx:02d}!")
                                st.rerun()
                            except Exception as exc:
                                st.error(str(exc))

            with act2:
                if st.button(
                    f"🎨 Tạo 2 ảnh AI",
                    key=f"gen_img_{active_ep}_{idx}",
                    disabled=scene_script is None,
                    width="stretch",
                ):
                    with st.spinner(f"Đang tạo 2 ảnh keyframe cho Cảnh {idx:02d} bằng Gemini Image..."):
                        try:
                            refs = get_character_ref_paths()
                            p_a = paths["inbox"] / f"scene_{idx:02d}_a.png"
                            p_b = paths["inbox"] / f"scene_{idx:02d}_b.png"
                            generate_scene_image_gemini(
                                prompt_en=f"Opening wide/medium shot: {scene_script.image_prompt_en}",
                                output_path=p_a,
                                ref_image_paths=refs,
                                primary_model=img_model,
                                fallback_model=img_fb_model,
                            )
                            _, used_m2 = generate_scene_image_gemini(
                                prompt_en=f"Close-up reaction shot showing emotion: {scene_script.image_prompt_en}",
                                output_path=p_b,
                                ref_image_paths=refs,
                                primary_model=img_model,
                                fallback_model=img_fb_model,
                            )
                            st.success(f"Đã tạo xong `scene_{idx:02d}_a.png` & `_b.png` ({used_m2})!")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))

            with act3:
                if st.button(
                    f"🖼️ Nháp 0đ (Ảnh mẫu)",
                    key=f"gen_local_{active_ep}_{idx}",
                    width="stretch",
                ):
                    try:
                        p_a = paths["inbox"] / f"scene_{idx:02d}_a.png"
                        p_b = paths["inbox"] / f"scene_{idx:02d}_b.png"
                        generate_local_storyboard_images(
                            scene_index=idx,
                            scene_title_vi=scene_script.scene_title_vi if scene_script else f"Cảnh {idx}",
                            output_a=p_a,
                            output_b=p_b,
                        )
                        st.success(f"Đã tạo ảnh nháp 0đ cho Cảnh {idx:02d}!")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Lỗi tạo ảnh nháp: {exc}")

            with act4:
                if st.button(
                    f"🎬 Chuẩn hóa 15s",
                    key=f"build_15s_{active_ep}_{idx}",
                    disabled=not scene_info["ready"],
                    width="stretch",
                ):
                    with st.spinner(f"Đang chuẩn hóa video 15 giây cho Cảnh {idx:02d}..."):
                        try:
                            paths["work"].mkdir(parents=True, exist_ok=True)
                            build_scene_15s(scene_info, paths["work"])
                            st.success(f"Đã chuẩn hóa video 15s cho Cảnh {idx:02d}!")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Lỗi chuẩn hóa Cảnh {idx:02d}: {exc}")

            if use_flow_source and scene_script is not None:
                with st.expander(
                    f"🌊 Dùng Google Flow Web cho Cảnh {idx:02d} (8s + Extend 15s -> thả file vào đây)",
                    expanded=(use_flow_web_mode and not scene_info["ready"]),
                ):
                    shot1_p, extend_p = build_flow_scenebuilder_prompts(
                        scene_script.video_prompt_en,
                        scene_script.image_prompt_en,
                    )
                    st.caption("1) Copy Prompt mở đầu (8s) vào Google Flow (Ingredients/Frames to Video):")
                    st.code(shot1_p, language=None)
                    st.caption("2) Bấm **Extend** trong Google Flow Scenebuilder rồi dán Prompt nối tiếp:")
                    st.code(extend_p, language=None)
                    flow_nonce = st.session_state.get(f"flow_web_nonce_{active_ep}_{idx}", 0)
                    up_flow_clips = st.file_uploader(
                        f"3) Kéo thả 1 hoặc nhiều clip tải từ Google Flow cho Cảnh {idx:02d} (tự ghép & chuẩn hóa 15s)",
                        type=["mp4", "mov", "mkv", "webm"],
                        accept_multiple_files=True,
                        key=f"flow_web_up_{active_ep}_{idx}_{flow_nonce}",
                    )
                    if up_flow_clips:
                        fp_flow = "|".join(f"{f.name}:{len(f.getvalue())}" for f in up_flow_clips)
                        if st.session_state.get(f"flow_web_err_{active_ep}_{idx}") != fp_flow:
                            with st.spinner(f"Đang ghép clip Google Flow và chuẩn hóa đúng 15s cho Cảnh {idx:02d}..."):
                                try:
                                    payload = [(f.name, f.getvalue()) for f in up_flow_clips]
                                    import_flow_clips_to_scene_15s(
                                        uploaded_clips=payload,
                                        scene_index=idx,
                                        inbox_dir=paths["inbox"],
                                        work_dir=paths["work"],
                                    )
                                    build_scene_15s(scan_inbox(active_ep)[idx - 1], paths["work"])
                                    st.session_state[f"flow_web_nonce_{active_ep}_{idx}"] = flow_nonce + 1
                                    st.success(f"Đã nhập & chuẩn hóa clip Google Flow 15s cho Cảnh {idx:02d}!")
                                    st.rerun()
                                except Exception as exc:
                                    st.session_state[f"flow_web_err_{active_ep}_{idx}"] = fp_flow
                                    st.error(f"Lỗi nhập clip Google Flow: {exc}")

            up_col1, up_col2, up_col3 = st.columns(3)
            with up_col1:
                up_vid = st.file_uploader(
                    f"Video scene_{idx:02d}.mp4",
                    type=["mp4", "mov", "mkv", "webm"],
                    key=f"up_v_{active_ep}_{idx}",
                )
                if up_vid is not None:
                    ext = Path(up_vid.name).suffix.lower() or ".mp4"
                    dest = paths["inbox"] / f"scene_{idx:02d}{ext}"
                    dest.write_bytes(up_vid.getvalue())
                    st.success(f"Đã lưu {dest.name}")
                    st.rerun()

            with up_col2:
                up_img_a = st.file_uploader(
                    f"Ảnh A scene_{idx:02d}_a.png",
                    type=["png", "jpg", "jpeg", "webp"],
                    key=f"up_ia_{active_ep}_{idx}",
                )
                if up_img_a is not None:
                    ext = Path(up_img_a.name).suffix.lower() or ".png"
                    dest = paths["inbox"] / f"scene_{idx:02d}_a{ext}"
                    dest.write_bytes(up_img_a.getvalue())
                    st.success(f"Đã lưu {dest.name}")
                    st.rerun()

            with up_col3:
                up_img_b = st.file_uploader(
                    f"Ảnh B scene_{idx:02d}_b.png",
                    type=["png", "jpg", "jpeg", "webp"],
                    key=f"up_ib_{active_ep}_{idx}",
                )
                if up_img_b is not None:
                    ext = Path(up_img_b.name).suffix.lower() or ".png"
                    dest = paths["inbox"] / f"scene_{idx:02d}_b{ext}"
                    dest.write_bytes(up_img_b.getvalue())
                    st.success(f"Đã lưu {dest.name}")
                    st.rerun()

            if scene_info["ready"]:
                prev_cols = st.columns(3)
                if scene_info["video_file"]:
                    with prev_cols[0]:
                        st.caption(f"🎞️ {scene_info['video_file'].name}")
                        st.video(str(scene_info["video_file"]))
                for img_i, img_path in enumerate(scene_info["image_files"][:2]):
                    with prev_cols[img_i + 1]:
                        st.caption(f"🖼️ {img_path.name}")
                        st.image(str(img_path), width="stretch")

            if is_valid_media_file(scene_15s_path):
                st.divider()
                v15_col1, v15_col2 = st.columns([1, 1])
                with v15_col1:
                    st.caption(f"✅ Video 15 giây hoàn chỉnh của Cảnh {idx:02d} (`{scene_15s_path.name}`)")
                    st.video(str(scene_15s_path))
                with v15_col2:
                    try:
                        s_meta = probe_media(scene_15s_path)
                        st.markdown("**Thông số clip cảnh đã dựng:**")
                        st.write(f"- Thời lượng: **{s_meta['duration']:.2f} giây**")
                        st.write(f"- Độ phân giải: `{s_meta['width']}×{s_meta['height']}` @ `{s_meta['fps']} fps`")
                    except Exception:
                        pass
                    st.download_button(
                        f"📥 Tải video 15s (Cảnh {idx:02d})",
                        data=scene_15s_path.read_bytes(),
                        file_name=f"{active_ep}_scene_{idx:02d}_15s.mp4",
                        mime="video/mp4",
                        key=f"dl_15s_{active_ep}_{idx}",
                    )


def _render_tab_subtitles(active_ep: str | None) -> None:
    """Tab 4: Tạo phụ đề karaoke tiếng Việt cục bộ bằng faster-whisper."""
    st.header("Tab 4 — Tạo phụ đề Karaoke tiếng Việt (Chi phí 0đ)")
    if not active_ep:
        st.info("Vui lòng tạo hoặc chọn một tập phim ở thanh bên trái trước.")
        return

    paths = get_episode_paths(active_ep)
    if not is_valid_media_file(paths["voice_full"]):
        st.warning("Chưa có file `audio/voice_full.mp3` hợp lệ. Hãy hoàn thành Tab 2 trước.")
        return

    fonts = list_font_files()
    default_font = get_default_subtitle_font()
    font_options = [f.stem for f in fonts] + [default_font]
    whisper_models = ["tiny", "base", "small", "medium"]
    default_whisper_idx = 2 if is_windows() else 1

    c1, c2, c3, c4 = st.columns(4)
    model_size = c1.selectbox("Model Whisper (CPU int8)", whisper_models, index=default_whisper_idx)
    max_words = c2.slider("Số từ mỗi dòng", min_value=3, max_value=5, value=4)
    font_size = c3.slider("Cỡ chữ phụ đề", min_value=48, max_value=88, value=66, step=2)
    margin_v = c4.slider(
        "Cách đáy (MarginV ≥ 450px)",
        min_value=450,
        max_value=750,
        value=SAFE_MARGIN_BOTTOM,
        step=10,
    )
    font_name = st.selectbox("Font chữ phụ đề", options=font_options, index=0)
    if not is_windows():
        st.caption("💡 Đang chạy trên Web/Cloud: khuyên dùng model `tiny` hoặc `base` để tiết kiệm RAM.")

    if st.button("⚡ Tách chữ & Tạo phụ đề Karaoke (.ass)", type="primary"):
        with st.spinner("Đang chạy faster-whisper cục bộ (lần đầu sẽ tải model ~460MB)..."):
            try:
                ass_path, words = generate_karaoke_ass(
                    audio_path=paths["voice_full"],
                    output_ass_path=paths["captions_ass"],
                    model_size=model_size,
                    font_name=font_name,
                    font_size=font_size,
                    margin_v=margin_v,
                    max_words_per_line=max_words,
                )
                st.success(f"Đã tạo `{ass_path.name}` với **{len(words)} từ** được căn mốc thời gian!")
            except Exception as exc:
                st.error(f"Lỗi tạo phụ đề: {exc}")

    if is_valid_media_file(paths["captions_ass"], min_bytes=64):
        st.divider()
        st.subheader("Xem & chỉnh sửa nhanh nội dung phụ đề (.ass)")
        ass_content = paths["captions_ass"].read_text(encoding="utf-8-sig")
        edited_ass = st.text_area(
            "Nội dung file captions.ass (có thể sửa lỗi chính tả tiếng Việt nếu cần)",
            value=ass_content,
            height=300,
            key=f"ass_editor_{active_ep}",
        )
        if st.button("💾 Lưu chỉnh sửa captions.ass"):
            paths["captions_ass"].write_text(edited_ass, encoding="utf-8-sig")
            st.success("Đã lưu chỉnh sửa file `captions.ass`!")


def _render_tab_export(active_ep: str | None) -> None:
    """Tab 5: Chèn Video Intro mặc định, chuyển cảnh AI (xfade) và xuất YouTube Shorts."""
    st.header("Tab 5 — Intro mặc định, Chuyển cảnh AI & Xuất Shorts")
    if not active_ep:
        st.info("Vui lòng tạo hoặc chọn một tập phim ở thanh bên trái trước.")
        return

    paths = get_episode_paths(active_ep)
    script = load_episode_script(active_ep)
    scenes = scan_inbox(active_ep)
    all_scenes_ok = all(s["ready"] for s in scenes)
    has_voice = is_valid_media_file(paths["voice_full"])
    has_subs = is_valid_media_file(paths["captions_ass"], min_bytes=64)

    if not is_valid_media_file(DEFAULT_INTRO_PATH, min_bytes=20000):
        try:
            ensure_default_intro()
        except Exception:
            pass

    c_chk1, c_chk2, c_chk3 = st.columns(3)
    c_chk1.metric("Cảnh trong inbox/", f"{sum(1 for s in scenes if s['ready'])}/4")
    c_chk2.metric("Giọng đọc voice_full.mp3", "Sẵn sàng" if has_voice else "Chưa có")
    c_chk3.metric("Phụ đề captions.ass", "Sẵn sàng" if has_subs else "Chưa có")

    if not all_scenes_ok:
        missing = [f"Cảnh {s['scene_index']:02d}" for s in scenes if not s["ready"]]
        st.error(f"Thiếu nguyên liệu trong `inbox/`: {', '.join(missing)}. Hãy bổ sung ở Tab 3.")

    # Mục 1: Video Intro mặc định đầu video
    intro_files = list_intro_files()
    with st.container(border=True):
        st.subheader("1. Video Intro mở đầu (trước 4 thước phim)")
        if st.session_state.get("intro_flash_msg"):
            st.success(st.session_state.pop("intro_flash_msg"))
        ic1, ic2 = st.columns([1.4, 1])
        include_intro = ic1.checkbox(
            "🎬 Chèn Video Intro mặc định vào đầu video",
            value=bool(intro_files),
            disabled=not bool(intro_files),
            key=f"inc_intro_{active_ep}",
        )
        selected_intro_path: Path | None = None
        if intro_files:
            intro_names = [p.name for p in intro_files]
            default_idx = intro_names.index(DEFAULT_INTRO_PATH.name) if DEFAULT_INTRO_PATH.name in intro_names else 0
            chosen_intro_name = ic2.selectbox(
                "Chọn file Intro trong assets/intro/",
                options=intro_names,
                index=default_idx,
                key=f"sel_intro_{active_ep}",
            )
            selected_intro_path = next((p for p in intro_files if p.name == chosen_intro_name), intro_files[0])
            with st.expander("👁️ Xem trước Video Intro hiện tại", expanded=False):
                st.video(str(selected_intro_path))
        else:
            st.info("Chưa có file Intro trong `assets/intro/`. Hãy tải video vào ô bên dưới.")

        iu1, iu2 = st.columns([2.2, 1])
        intro_nonce = st.session_state.get("intro_up_nonce", 0)
        with iu1:
            up_tab5_intro = st.file_uploader(
                "➕ Thêm video đã tạo làm Intro mặc định (chỉ cần chọn file — tự động lưu ngay)",
                type=["mp4", "mov", "mkv", "webm"],
                key=f"tab5_intro_upload_{active_ep}_{intro_nonce}",
            )
            _handle_auto_intro_upload(up_tab5_intro, "t5")
        with iu2:
            st.write("")
            st.write("")
            if st.button(
                "🔄 Khôi phục Intro hoạt hình gốc",
                key=f"tab5_reset_intro_{active_ep}",
                width="stretch",
            ):
                reset_default_intro()
                st.session_state["intro_up_nonce"] = intro_nonce + 1
                st.session_state["intro_flash_msg"] = "Đã khôi phục Intro hoạt hình Bối & Bắp gốc!"
                st.rerun()

    # Mục 2: Chuyển cảnh tự động bằng AI (FFmpeg xfade)
    tr_keys = list(SUPPORTED_TRANSITIONS.keys())
    with st.container(border=True):
        st.subheader("2. Chuyển cảnh tự động bằng AI (xfade bắt mắt)")
        tc1, tc2, tc3 = st.columns([1.4, 1, 1.2])
        enable_transitions = tc1.checkbox(
            "✨ Bật chuyển cảnh điện ảnh giữa các thước phim",
            value=True,
            key=f"en_xfade_{active_ep}",
        )
        transition_duration = tc2.slider(
            "Độ dài chuyển cảnh (giây)",
            min_value=0.3,
            max_value=1.0,
            value=0.6,
            step=0.1,
            disabled=not enable_transitions,
            key=f"xfade_dur_{active_ep}",
        )
        with tc3:
            if st.button(
                "🤖 AI tự chọn chuyển cảnh theo kịch bản",
                disabled=(script is None or not enable_transitions),
                width="stretch",
            ):
                with st.spinner("Đang nhờ Gemini phân tích kịch bản để chọn chuyển cảnh bắt mắt..."):
                    ai_intro_tr, ai_scene_trs = recommend_transitions_ai(script)
                    st.session_state[f"tr0_{active_ep}"] = ai_intro_tr
                    st.session_state[f"tr1_{active_ep}"] = ai_scene_trs[0]
                    st.session_state[f"tr2_{active_ep}"] = ai_scene_trs[1]
                    st.session_state[f"tr3_{active_ep}"] = ai_scene_trs[2]
                    if script is not None:
                        script.intro_transition = ai_intro_tr
                        for i_tr, tr_val in enumerate(ai_scene_trs):
                            script.scenes[i_tr].transition_to_next = tr_val
                        save_episode_script(active_ep, script)
                    st.success("AI đã chọn xong bộ chuyển cảnh khớp nhịp kịch bản!")
                    st.rerun()

        def_tr0 = script.intro_transition if script else "circleopen"
        def_tr1 = script.scenes[0].transition_to_next if script else "smoothleft"
        def_tr2 = script.scenes[1].transition_to_next if script else "zoomin"
        def_tr3 = script.scenes[2].transition_to_next if script else "slideright"

        tr_cols = st.columns(4)
        tr_intro = tr_cols[0].selectbox(
            "Intro → Cảnh 1",
            options=tr_keys,
            index=tr_keys.index(def_tr0) if def_tr0 in tr_keys else 0,
            format_func=lambda k: SUPPORTED_TRANSITIONS[k],
            disabled=not (enable_transitions and include_intro),
            key=f"tr0_{active_ep}",
        )
        tr_12 = tr_cols[1].selectbox(
            "Cảnh 1 → Cảnh 2",
            options=tr_keys,
            index=tr_keys.index(def_tr1) if def_tr1 in tr_keys else 1,
            format_func=lambda k: SUPPORTED_TRANSITIONS[k],
            disabled=not enable_transitions,
            key=f"tr1_{active_ep}",
        )
        tr_23 = tr_cols[2].selectbox(
            "Cảnh 2 → Cảnh 3",
            options=tr_keys,
            index=tr_keys.index(def_tr2) if def_tr2 in tr_keys else 4,
            format_func=lambda k: SUPPORTED_TRANSITIONS[k],
            disabled=not enable_transitions,
            key=f"tr2_{active_ep}",
        )
        tr_34 = tr_cols[3].selectbox(
            "Cảnh 3 → Cảnh 4",
            options=tr_keys,
            index=tr_keys.index(def_tr3) if def_tr3 in tr_keys else 6,
            format_func=lambda k: SUPPORTED_TRANSITIONS[k],
            disabled=not enable_transitions,
            key=f"tr3_{active_ep}",
        )

    bgm_files = list_bgm_files()
    bgm_options = ["Không dùng nhạc nền"] + [p.name for p in bgm_files]
    col_b1, col_b2 = st.columns([2, 1])
    selected_bgm_name = col_b1.selectbox(
        "Nhạc nền từ assets/bgm/ (khuyên dùng nhạc Thư viện YouTube Studio)",
        options=bgm_options,
    )
    bgm_volume_pct = col_b2.slider("Âm lượng nhạc nền (%)", min_value=0, max_value=40, value=12)

    col_opt1, col_opt2 = st.columns(2)
    burn_subtitles = col_opt1.checkbox(
        "Đốt phụ đề Karaoke lên video",
        value=has_subs,
        disabled=not has_subs,
    )
    cleanup_work = col_opt2.checkbox("Tự dọn thư mục tạm work/ sau khi xuất xong", value=False)

    selected_bgm = next((p for p in bgm_files if p.name == selected_bgm_name), None)

    if st.button(
        "🎬 Ghép & Xuất Video Shorts hoàn chỉnh",
        type="primary",
        disabled=not all_scenes_ok,
    ):
        progress_bar = st.progress(0, text="Đang khởi tạo...")
        status_box = st.empty()

        def _on_progress(msg: str, pct: int) -> None:
            progress_bar.progress(min(max(pct, 0), 100), text=msg)
            status_box.info(msg)

        try:
            chosen_transitions = [tr_intro, tr_12, tr_23, tr_34]
            out_path = build_final_video(
                ep_id=active_ep,
                bgm_path=selected_bgm,
                bgm_volume=bgm_volume_pct / 100.0,
                burn_subtitles=burn_subtitles,
                cleanup_work=cleanup_work,
                progress_cb=_on_progress,
                include_intro=include_intro,
                intro_path=selected_intro_path,
                enable_transitions=enable_transitions,
                transition_duration=float(transition_duration),
                transitions=chosen_transitions,
            )
            st.success(f"🎉 Xuất video thành công: `{out_path.name}`!")
        except Exception as exc:
            st.error(f"Xuất video thất bại: {exc}")

    if is_valid_media_file(paths["final_video"]):
        st.divider()
        st.subheader("Xem lại thành phẩm Shorts 60 giây")
        col_v, col_meta = st.columns([1, 1])
        with col_v:
            st.video(str(paths["final_video"]))
        with col_meta:
            try:
                info = probe_media(paths["final_video"])
                st.markdown("**Thông số kỹ thuật file xuất:**")
                st.write(f"- Độ phân giải: `{info['width']}×{info['height']}` (9:16)")
                st.write(f"- Khung hình: `{info['fps']} fps` | Codec: `{info['video_codec']}` (`{info['pix_fmt']}`)")
                st.write(f"- Âm thanh: `{info['audio_codec']}` | `{info['sample_rate']} Hz` | `{info['channels']} kênh`")
                st.write(f"- Thời lượng: `{info['duration']:.2f} giây`")
            except Exception:
                pass

            st.download_button(
                "📥 Tải video Shorts 60s về điện thoại / máy tính",
                data=paths["final_video"].read_bytes(),
                file_name=paths["final_video"].name,
                mime="video/mp4",
                type="primary",
                width="stretch",
            )

            if is_windows() and st.button("📁 Mở thư mục output/", width="stretch"):
                _open_folder(paths["output"])


def _render_studio_header(active_ep: str | None) -> None:
    """Hiển thị thanh tiêu đề Studio tối chuyên nghiệp và thanh tiến độ 5 bước."""
    steps_state = [False, False, False, False, False]
    ep_badge = "Chưa chọn tập"
    if active_ep:
        ep_badge = active_ep
        p = get_episode_paths(active_ep)
        sc = scan_inbox(active_ep)
        steps_state = [
            p["script"].exists(),
            is_valid_media_file(p["voice_full"]),
            all(s["ready"] for s in sc),
            is_valid_media_file(p["captions_ass"], min_bytes=64),
            is_valid_media_file(p["final_video"]),
        ]

    step_names = ["1. Kịch bản", "2. Giọng đọc", "3. 4 Phim 15s", "4. Phụ đề", "5. Xuất Shorts"]
    pills_html = []
    for label, done in zip(step_names, steps_state):
        bg = "rgba(16, 185, 129, 0.16)" if done else "rgba(30, 41, 59, 0.8)"
        bd = "#10B981" if done else "#334155"
        fg = "#6EE7B7" if done else "#94A3B8"
        icon = "✓ " if done else "• "
        pills_html.append(
            f'<span style="display:inline-flex;align-items:center;padding:5px 11px;border-radius:999px;'
            f'font-size:12px;font-weight:600;background:{bg};border:1px solid {bd};color:{fg};">{icon}{label}</span>'
        )

    st.html(
        f"""
        <div style="background:linear-gradient(135deg,#131A2A 0%,#1E1B2E 55%,#271722 100%);
                    border:1px solid #2A3650;border-radius:14px;padding:18px 22px;margin-bottom:14px;">
          <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;">
            <div>
              <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
                <span style="font-size:24px;font-weight:800;letter-spacing:-0.02em;color:#F8FAFC;">
                  🎬 BỐI BẮP STUDIO
                </span>
                <span style="font-size:12px;font-weight:600;padding:3px 10px;border-radius:999px;
                             background:rgba(217,72,15,0.22);border:1px solid #FB923C;color:#FDBA74;">
                  👧 Chị Bối (4 tuổi) · 👶 Em Bắp (4 tháng tuổi)
                </span>
              </div>
              <div style="color:#CBD5E1;font-size:13px;margin-top:4px;">
                Xưởng sản xuất YouTube Shorts 60s chuẩn điện ảnh (Intro + 4 thước phim 15s + Chuyển cảnh AI + Karaoke)
              </div>
            </div>
            <div style="text-align:right;">
              <div style="font-size:11px;color:#94A3B8;text-transform:uppercase;letter-spacing:0.06em;">Tập đang mở</div>
              <div style="font-size:13px;font-weight:700;color:#FB923C;font-family:monospace;">{ep_badge}</div>
            </div>
          </div>
          <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:14px;">
            {''.join(pills_html)}
          </div>
        </div>
        """
    )


def main() -> None:
    """Khởi chạy giao diện chính 5 Tab của Bối Bắp Studio."""
    _check_mobile_password()
    active_ep = _render_sidebar()
    _render_studio_header(active_ep)

    tabs = st.tabs([
        "📝 1. Kịch bản",
        "🎙️ 2. Lồng tiếng",
        "🎬 3. Dựng 4 thước phim 15s",
        "💬 4. Phụ đề Karaoke",
        "🚀 5. Intro & Xuất Shorts",
    ])

    with tabs[0]:
        _render_tab_script(active_ep)
    with tabs[1]:
        _render_tab_voice(active_ep)
    with tabs[2]:
        _render_tab_watch_folder(active_ep)
    with tabs[3]:
        _render_tab_subtitles(active_ep)
    with tabs[4]:
        _render_tab_export(active_ep)


if __name__ == "__main__":
    main()
