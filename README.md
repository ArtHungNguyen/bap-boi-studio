# Bắp Bối Studio — Gói 1 (Watch Folder siêu tiết kiệm)

Ứng dụng desktop chạy local trên Windows (`Python + Streamlit + FFmpeg`) giúp sản xuất video **YouTube Shorts 60 giây** (ghép từ 4 cảnh × 15 giây) cho kênh hoạt hình 3D **Bắp Bối Channel**.

## 1. Cấu trúc thư mục
- `GEMINI.md`: Quy tắc kỹ thuật dự án cho Antigravity.
- `app.py`: Giao diện điều khiển 5 Tab trên trình duyệt (`http://localhost:8501`).
- `src/`: Các module xử lý độc lập (`config.py`, `schemas.py`, `script_gen.py`, `voice_gen.py`, `subtitle_gen.py`, `video_builder.py`).
- `assets/characters/`: Lưu ảnh tham chiếu gốc `bap_ref.png`, `boi_ref.png` và hồ sơ `bap_boi_profile.json`.
- `assets/bgm/`: Lưu nhạc nền không bản quyền (tải từ Thư viện âm thanh YouTube Studio).
- `assets/fonts/`: (Tùy chọn) Lưu font chữ tiếng Việt `.ttf` / `.otf`.
- `episodes/`: Lưu từng tập phim (`script.json`, `inbox/`, `audio/`, `work/`, `output/`).

## 2. Chuẩn bị trước khi chạy
1. **Lấy GEMINI_API_KEY miễn phí**:
   - Truy cập [Google AI Studio](https://aistudio.google.com/), tạo API key bậc miễn phí (không cần thẻ tín dụng).
   - Mở file `.env` ở thư mục gốc và dán key vào dòng `GEMINI_API_KEY=...` (hoặc nhập trực tiếp ở thanh bên trái khi mở ứng dụng).
2. **Thêm ảnh gốc & nhạc nền**:
   - Chép `bap_ref.png` và `boi_ref.png` vào `assets/characters/`.
   - Chép nhạc nền `.mp3` từ YouTube Audio Library vào `assets/bgm/`.

## 3. Khởi chạy ứng dụng
- Cách 1: Nháy đúp file **`run_studio.bat`**.
- Cách 2: Mở PowerShell tại thư mục dự án và chạy:
```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

## 4. Kiểm thử hệ thống (Smoke Test)
```powershell
.\.venv\Scripts\python.exe tests\smoke_test.py
```
