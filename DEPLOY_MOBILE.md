# Hướng dẫn truy cập Bắp Bối Studio Online trên Điện thoại

Bạn có **2 cách** để mở Bắp Bối Studio trên điện thoại (iPhone / Android):

---

## Cách 1: Tạo link Online tức thì trong 10 giây (khi máy tính này đang bật)
1. Nháy đúp file **`run_mobile_online.bat`** ở thư mục gốc dự án.
2. Đợi vài giây, cửa sổ màu đen sẽ hiện ra một đường link công khai có dạng:
   `https://something-random.trycloudflare.com`
3. Gửi/copy đường link đó mở trên trình duyệt điện thoại (4G/5G/Wi-Fi ở bất cứ đâu đều truy cập được).
   - Khi xong việc ở Tab 2, Tab 3 hoặc Tab 5, bấm nút **📥 Tải về** để lưu thẳng MP3/MP4 về máy điện thoại.
   - *(Tùy chọn)* Để tránh người lạ vào link, bạn có thể thêm dòng `APP_PASSWORD=mat_khau_cua_ban` vào file `.env`.

---

## Cách 2: Đưa lên GitHub + Streamlit Community Cloud (Online 24/7 miễn phí, tắt máy tính vẫn dùng được)
Dự án đã được khởi tạo sẵn Git (`main`) và cấu hình đủ `packages.txt` (`ffmpeg`, `fonts-dejavu-core`) tương thích Linux Cloud.

1. Tạo một repository mới trên [GitHub](https://github.com/new) (đặt tên ví dụ `bap-boi-studio`, chọn **Private** hoặc Public).
2. Mở PowerShell trong thư mục dự án và đẩy code lên GitHub:
   ```powershell
   git remote add origin https://github.com/<tai-khoan-cua-ban>/bap-boi-studio.git
   git push -u origin main
   ```
   *(File `.env` chứa API key đã được loại khỏi Git nên hoàn toàn bảo mật.)*
3. Truy cập [Streamlit Community Cloud](https://share.streamlit.io/), đăng nhập bằng GitHub → bấm **Create app** → chọn repo `bap-boi-studio`, branch `main`, file chính `app.py`.
4. Bấm **Advanced settings → Secrets** và dán:
   ```toml
   GEMINI_API_KEY = "AIza...khoa_cua_ban"
   APP_PASSWORD = "mat_khau_rieng_cua_ban"
   ```
5. Bấm **Deploy!** — sau ~2 phút bạn sẽ có link cố định dạng `https://bap-boi-studio.streamlit.app` dùng mọi lúc trên điện thoại!
   - *Lưu ý nhỏ:* Trên gói miễn phí Streamlit Cloud (1 GB RAM), ở Tab 4 hãy dùng model Whisper `tiny` hoặc `base` (đã đặt mặc định sẵn khi chạy trên Linux).
