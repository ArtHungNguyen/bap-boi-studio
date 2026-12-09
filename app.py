"""Giao diện điều khiển chính của Bắp Bối Studio (Gói 1 — Watch Folder siêu tiết kiệm)."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import streamlit as st

from src.config import (
    CHARACTERS_DIR,
    DEFAULT_GEMINI_MODEL,
    FALLBACK_GEMINI_MODEL,
    SAFE_MARGIN_BOTTOM,
    check_ffmpeg_available,
    get_app_password,
    get_default_subtitle_font,
    get_episode_paths,
    get_gemini_api_key,
    is_valid_media_file,
    is_windows,
    list_bgm_files,
    list_episodes,
    list_font_files,
    list_reference_images,
    save_api_key_to_env,
)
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
from src.schemas import EpisodeScript
from src.script_gen import (
    generate_episode_script,
    generate_script_from_images,
    load_episode_script,
    next_episode_id,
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
    page_title="Bắp Bối Studio — YouTube Shorts 60s",
    page_icon="🎬",
    layout="wide",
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

    st.title("🔒 Bắp Bối Studio — Đăng nhập")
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


def _render_sidebar() -> str | None:
    """Thanh bên trái: kiểm tra môi trường, nhập API key và chọn tập phim."""
    with st.sidebar:
        st.title("🎬 Bắp Bối Studio")
        st.caption("Gói 1 — Watch Folder siêu tiết kiệm (60s Shorts)")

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
            if st.button("💾 Lưu API Key vào .env", use_container_width=True):
                save_api_key_to_env(new_key)
                st.success("Đã lưu GEMINI_API_KEY vào file .env!")
                st.rerun()

        bap_ref = CHARACTERS_DIR / "bap_ref.png"
        boi_ref = CHARACTERS_DIR / "boi_ref.png"
        if bap_ref.exists() and boi_ref.exists():
            st.success("✅ Đã có ảnh gốc Bắp & Bối")
        else:
            st.info(
                "ℹ️ Chưa thấy `bap_ref.png` / `boi_ref.png` trong `assets/characters/`. "
                "Hãy chép ảnh chuẩn 2 bé vào đó để giữ đồng nhất mặt trên Kling/PixVerse."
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
    st.write(
        "Chọn nhập 1 câu ý tưởng **hoặc** tải lên 1–4 ảnh đã tạo bằng AI để Gemini phân tích chi tiết "
        "(nhân vật, biểu cảm, trang phục, bối cảnh) rồi dựng kịch bản 4 phân đoạn × 15 giây."
    )

    gen_mode = st.radio(
        "Chọn nguồn dựng kịch bản",
        options=[
            "✍️ Tạo kịch bản từ ý tưởng (chữ)",
            "🖼️ Đưa ảnh AI — Phân tích & Dựng kịch bản",
        ],
        horizontal=True,
        key="script_gen_mode",
    )

    with st.expander("⚙️ Tùy chọn model Gemini (mặc định bậc miễn phí)"):
        c1, c2 = st.columns(2)
        primary_model = c1.text_input("Model chính", value=DEFAULT_GEMINI_MODEL)
        fallback_model = c2.text_input("Model dự phòng khi lỗi 429", value=FALLBACK_GEMINI_MODEL)

    if gen_mode.startswith("✍️"):
        col_s1, col_s2, col_s3 = st.columns(3)
        with col_s1:
            st.button(
                "💡 Ý tưởng mẫu 1: Chia bánh",
                on_click=_set_sample_idea,
                args=("Bắp chia bánh cho Bối nhưng lỡ ăn mất miếng to nhất",),
                use_container_width=True,
            )
        with col_s2:
            st.button(
                "💡 Ý tưởng mẫu 2: Tự mặc đồ",
                on_click=_set_sample_idea,
                args=("Bối lần đầu tự mặc đồ đi mẫu giáo và cái kết ngược đời",),
                use_container_width=True,
            )
        with col_s3:
            st.button(
                "💡 Ý tưởng mẫu 3: Trốn ngủ trưa",
                on_click=_set_sample_idea,
                args=("Hai chị em Bắp Bối rủ nhau trốn ngủ trưa đi mở tủ lạnh",),
                use_container_width=True,
            )

        idea_text = st.text_area(
            "Ý tưởng tập phim mới",
            key="idea_input",
            placeholder="Ví dụ: Bắp dạy Bối đếm số từ 1 đến 5 để xin mẹ thêm kẹo...",
            height=90,
        )

        if st.button("✨ Sinh kịch bản 4×15s bằng Gemini", type="primary"):
            if not idea_text.strip():
                st.error("Vui lòng nhập ý tưởng tập phim trước.")
            else:
                with st.spinner("Đang nhờ Gemini biên kịch 4 cảnh x 15s cho Bắp & Bối..."):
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
                    st.image(img_file.getvalue(), caption=f"Ảnh {idx + 1}: {img_file.name}", use_container_width=True)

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
                        st.image(str(ref_path), caption=ref_path.name, use_container_width=True)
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

    mode = st.radio(
        "Chọn cách tạo giọng đọc",
        options=[
            "Chế độ A — Tự động bằng AI miễn phí (edge-tts)",
            "Chế độ B — Tự thu âm & Đổi tông em bé bằng FFmpeg (An toàn bật kiếm tiền nhất)",
        ],
        horizontal=False,
    )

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
    """Tab 3: Watch Folder quét nguyên liệu 4 cảnh, tạo ảnh/video AI và dựng video 15s cho từng cảnh."""
    st.header("Tab 3 — Watch Folder & Tạo video 15 giây cho từng cảnh (4 × 15s)")
    if not active_ep:
        st.info("Vui lòng tạo hoặc chọn một tập phim ở thanh bên trái trước.")
        return

    paths = get_episode_paths(active_ep)
    script = load_episode_script(active_ep)
    scenes_status = scan_inbox(active_ep)
    ready_count = sum(1 for s in scenes_status if s["ready"])

    col_btn1, col_btn2, col_btn3 = st.columns([1, 1, 1.4])
    with col_btn1:
        if st.button("📁 Mở thư mục inbox/", use_container_width=True):
            _open_folder(paths["inbox"])
    with col_btn2:
        if st.button("🔄 Quét lại inbox/", use_container_width=True):
            st.rerun()
    with col_btn3:
        if st.button(
            "🎬 Tạo video 15s cho TẤT CẢ cảnh đã có nguyên liệu",
            disabled=ready_count == 0,
            use_container_width=True,
        ):
            paths["work"].mkdir(parents=True, exist_ok=True)
            built = 0
            with st.spinner("Đang dựng video 15 giây chuẩn hóa cho các cảnh đã sẵn sàng..."):
                try:
                    for s_info in scenes_status:
                        if s_info["ready"]:
                            build_scene_15s(s_info, paths["work"])
                            built += 1
                    st.success(f"Đã tạo xong video 15s cho {built} cảnh!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Lỗi khi tạo video 15s: {exc}")

    with st.expander("⚙️ Tùy chọn model tạo ảnh & video AI (Gemini Image / Veo)"):
        mc1, mc2, mc3 = st.columns(3)
        img_model = mc1.text_input("Model tạo ảnh chính", value=DEFAULT_IMAGE_MODEL, key="tab3_img_model")
        img_fb_model = mc1.text_input("Model ảnh dự phòng", value=FALLBACK_IMAGE_MODEL, key="tab3_img_fb")
        vid_model = mc2.text_input("Model Veo chính", value=DEFAULT_VIDEO_MODEL, key="tab3_vid_model")
        vid_fb_model = mc2.text_input("Model Veo dự phòng", value=FALLBACK_VIDEO_MODEL, key="tab3_vid_fb")
        veo_dur = mc3.selectbox("Thời lượng clip Veo (giây)", options=[5, 8], index=1, key="tab3_veo_dur")

    if st.button(
        "⚡ Tự động tạo đủ ảnh 4 cảnh & Dựng 4 video 15s",
        type="primary",
        disabled=script is None,
        use_container_width=True,
    ):
        paths["inbox"].mkdir(parents=True, exist_ok=True)
        paths["work"].mkdir(parents=True, exist_ok=True)
        refs = get_character_ref_paths()
        fallback_used: list[int] = []
        with st.spinner("Đang tạo ảnh cho các cảnh còn thiếu và dựng đủ 4 video 15 giây..."):
            try:
                for s_info in scenes_status:
                    idx = s_info["scene_index"]
                    if not s_info["ready"]:
                        sc = next((s for s in script.scenes if s.scene_index == idx), None) if script else None
                        p_a = paths["inbox"] / f"scene_{idx:02d}_a.png"
                        p_b = paths["inbox"] / f"scene_{idx:02d}_b.png"
                        try:
                            if not sc:
                                raise RuntimeError("Thiếu kịch bản cảnh")
                            generate_scene_image_gemini(
                                prompt_en=f"Opening wide/medium shot: {sc.image_prompt_en}",
                                output_path=p_a,
                                ref_image_paths=refs,
                                primary_model=img_model,
                                fallback_model=img_fb_model,
                            )
                            generate_scene_image_gemini(
                                prompt_en=f"Close-up reaction shot showing emotion: {sc.image_prompt_en}",
                                output_path=p_b,
                                ref_image_paths=refs,
                                primary_model=img_model,
                                fallback_model=img_fb_model,
                            )
                        except Exception:
                            generate_local_storyboard_images(
                                scene_index=idx,
                                scene_title_vi=sc.scene_title_vi if sc else f"Cảnh {idx}",
                                output_a=p_a,
                                output_b=p_b,
                            )
                            fallback_used.append(idx)

                refreshed = scan_inbox(active_ep)
                for s_info in refreshed:
                    if s_info["ready"]:
                        build_scene_15s(s_info, paths["work"])

                if fallback_used:
                    st.info(
                        f"Gemini Image đang hết hạn mức miễn phí nên cảnh {fallback_used} đã tự động dùng "
                        "chế độ ghép ảnh mẫu Bắp & Bối 0đ để dựng đủ 4 video 15s."
                    )
                st.success("Đã hoàn tất ảnh và video 15s cho cả 4 cảnh!")
                st.rerun()
            except Exception as exc:
                st.error(f"Lỗi khi tự động tạo 4 cảnh 15s: {exc}")

    st.info(
        "**Cách hoạt động của Tab 3:**\n"
        "- Với mỗi cảnh `01` → `04`, bạn có thể **tự tải file** từ Kling/PixVerse lên, **bấm tạo ảnh/clip AI bằng API**, "
        "hoặc dùng ảnh đã đưa ở Tab 1.\n"
        "- Khi cảnh đã có ít nhất 1 file (ảnh tĩnh hoặc video 5s/15s), bấm nút **🎬 Tạo video 15s cho Cảnh** "
        "để tool xuất ngay clip 15 giây chuẩn `1080×1920` (tự tạo chuyển động Ken Burns từ ảnh nếu chưa có video) và xem trước tại chỗ!"
    )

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
                    st.caption("Prompt tạo ảnh tĩnh 3D (Copy dán sang tạo ảnh):")
                    st.code(scene_script.image_prompt_en, language=None)
                with c_p2:
                    st.caption("Prompt tạo chuyển động 5s (Copy dán sang Kling / PixVerse):")
                    st.code(scene_script.video_prompt_en, language=None)

            # Hàng nút hành động trực tiếp cho từng cảnh
            act1, act2, act3, act4 = st.columns(4)
            with act1:
                if st.button(
                    f"🎨 Tạo 2 ảnh AI",
                    key=f"gen_img_{active_ep}_{idx}",
                    disabled=scene_script is None,
                    use_container_width=True,
                ):
                    with st.spinner(f"Đang tạo 2 ảnh keyframe cho Cảnh {idx:02d} bằng Gemini Image..."):
                        try:
                            refs = get_character_ref_paths()
                            p_a = paths["inbox"] / f"scene_{idx:02d}_a.png"
                            p_b = paths["inbox"] / f"scene_{idx:02d}_b.png"
                            _, used_m1 = generate_scene_image_gemini(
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

            with act2:
                if st.button(
                    f"🖼️ Ảnh mẫu 0đ",
                    key=f"gen_local_{active_ep}_{idx}",
                    use_container_width=True,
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
                        st.success(f"Đã ghép 2 ảnh mẫu Bắp & Bối 0đ cho Cảnh {idx:02d}!")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Lỗi tạo ảnh mẫu: {exc}")

            with act3:
                if st.button(
                    f"🎥 Tạo clip Veo",
                    key=f"gen_veo_{active_ep}_{idx}",
                    disabled=scene_script is None,
                    use_container_width=True,
                ):
                    with st.spinner(f"Đang gọi Google Veo tạo clip cho Cảnh {idx:02d} (có thể mất 1-3 phút)..."):
                        try:
                            keyframe = scene_info["image_files"][0] if scene_info["image_files"] else None
                            out_vid = paths["inbox"] / f"scene_{idx:02d}.mp4"
                            _, used_vm = generate_scene_video_veo(
                                prompt_en=scene_script.video_prompt_en,
                                output_path=out_vid,
                                keyframe_image_path=keyframe,
                                duration_seconds=veo_dur,
                                primary_model=vid_model,
                                fallback_model=vid_fb_model,
                            )
                            st.success(f"Đã tạo xong `scene_{idx:02d}.mp4` bằng `{used_vm}`!")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))

            with act4:
                if st.button(
                    f"🎬 Tạo video 15s",
                    key=f"build_15s_{active_ep}_{idx}",
                    type="primary",
                    disabled=not scene_info["ready"],
                    use_container_width=True,
                ):
                    with st.spinner(f"Đang dựng video 15 giây chuẩn hóa cho Cảnh {idx:02d}..."):
                        try:
                            paths["work"].mkdir(parents=True, exist_ok=True)
                            build_scene_15s(scene_info, paths["work"])
                            st.success(f"Đã dựng xong video 15s cho Cảnh {idx:02d}!")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Lỗi dựng video 15s Cảnh {idx:02d}: {exc}")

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
                        st.image(str(img_path), use_container_width=True)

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
    """Tab 5: Ghép 4x15s -> 60s, trộn nhạc nền, đốt phụ đề và xuất YouTube Shorts."""
    st.header("Tab 5 — Ghép & Xuất video YouTube Shorts 60 giây")
    if not active_ep:
        st.info("Vui lòng tạo hoặc chọn một tập phim ở thanh bên trái trước.")
        return

    paths = get_episode_paths(active_ep)
    scenes = scan_inbox(active_ep)
    all_scenes_ok = all(s["ready"] for s in scenes)
    has_voice = is_valid_media_file(paths["voice_full"])
    has_subs = is_valid_media_file(paths["captions_ass"], min_bytes=64)

    c_chk1, c_chk2, c_chk3 = st.columns(3)
    c_chk1.metric("Cảnh trong inbox/", f"{sum(1 for s in scenes if s['ready'])}/4")
    c_chk2.metric("Giọng đọc voice_full.mp3", "Sẵn sàng" if has_voice else "Chưa có")
    c_chk3.metric("Phụ đề captions.ass", "Sẵn sàng" if has_subs else "Chưa có")

    if not all_scenes_ok:
        missing = [f"Cảnh {s['scene_index']:02d}" for s in scenes if not s["ready"]]
        st.error(f"Thiếu nguyên liệu trong `inbox/`: {', '.join(missing)}. Hãy bổ sung ở Tab 3.")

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
        "🎬 Ghép & Xuất Video Shorts 60s",
        type="primary",
        disabled=not all_scenes_ok,
    ):
        progress_bar = st.progress(0, text="Đang khởi tạo...")
        status_box = st.empty()

        def _on_progress(msg: str, pct: int) -> None:
            progress_bar.progress(min(max(pct, 0), 100), text=msg)
            status_box.info(msg)

        try:
            out_path = build_final_video(
                ep_id=active_ep,
                bgm_path=selected_bgm,
                bgm_volume=bgm_volume_pct / 100.0,
                burn_subtitles=burn_subtitles,
                cleanup_work=cleanup_work,
                progress_cb=_on_progress,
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
                use_container_width=True,
            )

            if is_windows() and st.button("📁 Mở thư mục output/", use_container_width=True):
                _open_folder(paths["output"])


def main() -> None:
    """Khởi chạy giao diện chính 5 Tab của Bắp Bối Studio."""
    _check_mobile_password()
    active_ep = _render_sidebar()

    tabs = st.tabs([
        "📝 1. Tạo kịch bản",
        "🎙️ 2. Lồng tiếng",
        "📂 3. Watch Folder 4 cảnh",
        "💬 4. Phụ đề Karaoke",
        "🚀 5. Ghép & Xuất 60s",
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
