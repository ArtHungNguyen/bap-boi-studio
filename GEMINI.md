# Bối Bắp Studio — Project Rules

## Ngôn ngữ & Vai trò
- Luôn giao tiếp, giải thích và viết giao diện (UI) bằng tiếng Việt rõ ràng, dễ hiểu cho người mới.
- Dự án này là ứng dụng desktop chạy local trên Windows bằng Python + Streamlit + FFmpeg để sản xuất YouTube Shorts 60 giây (ghép từ 4 cảnh x 15 giây) cho kênh hoạt hình 3D "Bối Bắp Channel" (Chị gái Bối 4 tuổi & Em trai Bắp 4 tháng tuổi).

## Ràng buộc kỹ thuật bắt buộc
1. **Gemini API**: Chỉ dùng SDK chính thức `google-genai` (`from google import genai`). Tuyệt đối không dùng thư viện cũ `google-generativeai`. Mặc định dùng model miễn phí `gemini-3.8-flash` (có fallback sang `gemini-3.5-flash-lite` khi gặp lỗi 429). Dùng Pydantic `response_schema` để ép đầu ra JSON chuẩn.
2. **TTS miễn phí**: Dùng `edge-tts` với giọng `vi-VN-HoaiMyNeural` / `vi-VN-NamMinhNeural` hỗ trợ chỉnh `rate` và `pitch`, kèm chế độ upload file ghi âm cá nhân và đổi tông bằng FFmpeg (`asetrate`, `aresample`, `atempo`).
3. **Phụ đề cục bộ**: Dùng `faster-whisper` (`small`, `device="cpu"`, `compute_type="int8"`, `language="vi"`, `vad_filter=True`, `word_timestamps=True`) sinh file `.ass` karaoke (tô sáng từng chữ). Đặt MarginV tối thiểu 450px (với canvas 1080x1920) để không bị giao diện YouTube Shorts che.
4. **FFmpeg trên Windows**:
   - Mọi clip xuất ra bắt buộc chuẩn: `1080x1920`, `30fps`, `libx264`, `-profile:v high`, `yuv420p`, `-movflags +faststart`, audio `aac` `48000Hz` stereo `192k`.
   - Khi tạo hiệu ứng Ken Burns từ ảnh tĩnh, phải `scale` lên lớn (ít nhất `4000:-2` hoặc `8000:-2`) trước `zoompan` để tránh rung giật.
   - Luôn chuẩn hóa từng phân đoạn trước khi nối `concat`.
   - Khi đốt phụ đề bằng bộ lọc `ass=`, bắt buộc truyền `cwd` là thư mục chứa file `.ass` và dùng tên file tương đối `ass=captions.ass` để không bị lỗi escape dấu `:` trên Windows.
5. **Kiến trúc**: Tách rõ mã nguồn trong `src/` theo từng module (`config.py`, `schemas.py`, `script_gen.py`, `voice_gen.py`, `subtitle_gen.py`, `video_builder.py`) và giao diện trong `app.py`.
