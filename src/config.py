"""Cấu hình đường dẫn, hằng số video/audio và tiện ích môi trường cho Bắp Bối Studio."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = BASE_DIR / "assets"
CHARACTERS_DIR = ASSETS_DIR / "characters"
BGM_DIR = ASSETS_DIR / "bgm"
FONTS_DIR = ASSETS_DIR / "fonts"
INTRO_DIR = ASSETS_DIR / "intro"
DEFAULT_INTRO_PATH = INTRO_DIR / "default_intro.mp4"
EPISODES_DIR = BASE_DIR / "episodes"
PROFILE_PATH = CHARACTERS_DIR / "bap_boi_profile.json"
ENV_PATH = BASE_DIR / ".env"
ENV_EXAMPLE_PATH = BASE_DIR / ".env.example"

# Chuẩn video YouTube Shorts 9:16
VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920
VIDEO_FPS = 30
SCENE_DURATION_SEC = 15.0
TOTAL_SCENES = 4
TOTAL_DURATION_SEC = 60.0

# Chuẩn âm thanh
AUDIO_SAMPLE_RATE = 48000
AUDIO_CHANNELS = 2
AUDIO_BITRATE = "192k"

# Vùng an toàn YouTube Shorts (tránh nút Like/Comment bên phải và mô tả bên dưới)
SAFE_MARGIN_BOTTOM = 460
SAFE_MARGIN_RIGHT = 180
SAFE_MARGIN_LEFT = 80

# Gemini API mặc định
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
FALLBACK_GEMINI_MODEL = "gemini-3.5-flash-lite"

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg"}
FONT_EXTENSIONS = {".ttf", ".otf"}


def is_windows() -> bool:
    """Kiểm tra ứng dụng đang chạy trên Windows hay Linux/Cloud."""
    return sys.platform == "win32"


def get_default_subtitle_font() -> str:
    """Trả về font chữ phụ đề mặc định phù hợp với hệ điều hành."""
    return "Arial" if is_windows() else "DejaVu Sans"


def _read_streamlit_secret(key: str) -> str:
    """Đọc cấu hình từ Streamlit Secrets khi chạy trên Streamlit Community Cloud."""
    try:
        import streamlit as st

        val = st.secrets.get(key, "")
        return str(val).strip() if val else ""
    except Exception:
        return ""


def load_env() -> None:
    """Nạp biến môi trường từ file .env ở gốc dự án."""
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH, override=True)


def get_gemini_api_key() -> str:
    """Trả về GEMINI_API_KEY hiện tại (ưu tiên .env/env, rồi tới Streamlit Secrets)."""
    load_env()
    env_key = os.getenv("GEMINI_API_KEY", "").strip()
    if env_key:
        return env_key
    return _read_streamlit_secret("GEMINI_API_KEY")


def get_app_password() -> str:
    """Trả về mật khẩu khóa truy cập web (nếu cấu hình APP_PASSWORD)."""
    load_env()
    env_pw = os.getenv("APP_PASSWORD", "").strip()
    if env_pw:
        return env_pw
    return _read_streamlit_secret("APP_PASSWORD")


def get_gemini_models() -> tuple[str, str]:
    """Trả về cặp (model_chinh, model_du_phong)."""
    load_env()
    primary = os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    fallback = os.getenv("GEMINI_FALLBACK_MODEL", FALLBACK_GEMINI_MODEL).strip() or FALLBACK_GEMINI_MODEL
    return primary, fallback


def get_fal_api_key() -> str:
    """Trả về FAL_KEY hiện tại (ưu tiên .env/env, rồi tới Streamlit Secrets)."""
    load_env()
    env_key = os.getenv("FAL_KEY", "").strip()
    if env_key:
        return env_key
    return _read_streamlit_secret("FAL_KEY")


def _save_env_var(var_name: str, value: str) -> None:
    """Lưu hoặc cập nhật một biến môi trường vào .env (an toàn cả trên cloud)."""
    clean_val = value.strip()
    os.environ[var_name] = clean_val
    try:
        if ENV_PATH.exists():
            lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
        elif ENV_EXAMPLE_PATH.exists():
            lines = ENV_EXAMPLE_PATH.read_text(encoding="utf-8").splitlines()
        else:
            lines = [
                f"GEMINI_MODEL={DEFAULT_GEMINI_MODEL}",
                f"GEMINI_FALLBACK_MODEL={FALLBACK_GEMINI_MODEL}",
            ]

        updated = False
        new_lines: list[str] = []
        for line in lines:
            if line.strip().startswith(f"{var_name}="):
                new_lines.append(f"{var_name}={clean_val}")
                updated = True
            else:
                new_lines.append(line)
        if not updated:
            new_lines.insert(0, f"{var_name}={clean_val}")

        ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def save_api_key_to_env(api_key: str) -> None:
    """Lưu hoặc cập nhật GEMINI_API_KEY vào biến môi trường và file .env."""
    _save_env_var("GEMINI_API_KEY", api_key)


def save_fal_key_to_env(fal_key: str) -> None:
    """Lưu hoặc cập nhật FAL_KEY vào biến môi trường và file .env."""
    _save_env_var("FAL_KEY", fal_key)


def _find_binary(binary_name: str) -> str | None:
    """Tìm ffmpeg/ffprobe ưu tiên trong bin/ đi kèm bộ cài, rồi tới PATH và winget."""
    bundled = BASE_DIR / "bin" / f"{binary_name}.exe"
    if bundled.is_file():
        bin_dir = str(bundled.parent)
        current_path = os.environ.get("PATH", "")
        if bin_dir not in current_path:
            os.environ["PATH"] = bin_dir + os.pathsep + current_path
        return str(bundled)

    found = shutil.which(binary_name)
    if found:
        return found

    candidates: list[Path] = []
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        winget_pkg_dir = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        if winget_pkg_dir.exists():
            for pkg in winget_pkg_dir.glob("Gyan.FFmpeg*"):
                candidates.extend(pkg.rglob(f"{binary_name}.exe"))

    candidates.extend([
        Path(rf"C:\ffmpeg\bin\{binary_name}.exe"),
        Path(rf"C:\Program Files\ffmpeg\bin\{binary_name}.exe"),
    ])

    for path in candidates:
        if path.is_file():
            bin_dir = str(path.parent)
            current_path = os.environ.get("PATH", "")
            if bin_dir not in current_path:
                os.environ["PATH"] = bin_dir + os.pathsep + current_path
            return str(path)
    return None


def find_ffmpeg() -> str | None:
    """Trả về đường dẫn thực thi ffmpeg nếu có."""
    return _find_binary("ffmpeg")


def find_ffprobe() -> str | None:
    """Trả về đường dẫn thực thi ffprobe nếu có."""
    return _find_binary("ffprobe")


def check_ffmpeg_available() -> tuple[bool, str]:
    """Kiểm tra FFmpeg và FFprobe đã sẵn sàng trên hệ thống chưa."""
    ffmpeg_bin = find_ffmpeg()
    ffprobe_bin = find_ffprobe()
    if not ffmpeg_bin or not ffprobe_bin:
        return (
            False,
            "Không tìm thấy FFmpeg/FFprobe. Hãy cài đặt bằng lệnh: "
            "`winget install -e --id Gyan.FFmpeg` rồi khởi động lại ứng dụng.",
        )
    try:
        res = subprocess.run(
            [ffmpeg_bin, "-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
        first_line = res.stdout.splitlines()[0] if res.stdout else "FFmpeg sẵn sàng"
        return True, first_line
    except Exception as exc:
        return False, f"Lỗi khi kiểm tra FFmpeg: {exc}"


def is_valid_media_file(path: Path | None, min_bytes: int = 256) -> bool:
    """Kiểm tra file tồn tại và có dung lượng hợp lệ (tránh file 0 byte)."""
    return path is not None and path.is_file() and path.stat().st_size >= min_bytes


def list_episodes() -> list[str]:
    """Liệt kê tất cả mã tập phim trong thư mục episodes/ (mới nhất lên đầu)."""
    EPISODES_DIR.mkdir(parents=True, exist_ok=True)
    dirs = [
        p.name
        for p in EPISODES_DIR.iterdir()
        if p.is_dir() and not p.name.startswith(".")
    ]
    return sorted(dirs, reverse=True)


def get_episode_paths(ep_id: str) -> dict[str, Path]:
    """Trả về bản đồ đường dẫn chuẩn của một tập phim."""
    root = EPISODES_DIR / ep_id
    audio_dir = root / "audio"
    output_dir = root / "output"
    return {
        "root": root,
        "script": root / "script.json",
        "references": root / "references",
        "inbox": root / "inbox",
        "audio": audio_dir,
        "work": root / "work",
        "output": output_dir,
        "voice_full": audio_dir / "voice_full.mp3",
        "captions_ass": audio_dir / "captions.ass",
        "final_video": output_dir / f"{ep_id}_final_60s.mp4",
    }


def create_episode_dirs(ep_id: str) -> dict[str, Path]:
    """Tạo đầy đủ các thư mục con (references, inbox, audio, work, output) cho một tập phim."""
    paths = get_episode_paths(ep_id)
    for key in ("root", "references", "inbox", "audio", "work", "output"):
        paths[key].mkdir(parents=True, exist_ok=True)
    return paths


def list_reference_images(ep_id: str) -> list[Path]:
    """Liệt kê các ảnh AI gốc đã lưu trong episodes/<ep_id>/references/."""
    ref_dir = get_episode_paths(ep_id)["references"]
    if not ref_dir.exists():
        return []
    return sorted(
        p for p in ref_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    )


def list_bgm_files() -> list[Path]:
    """Liệt kê các file nhạc nền có trong assets/bgm/."""
    BGM_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(
        p for p in BGM_DIR.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS
    )


def list_font_files() -> list[Path]:
    """Liệt kê các file font (.ttf/.otf) có trong assets/fonts/."""
    FONTS_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(
        p for p in FONTS_DIR.iterdir() if p.is_file() and p.suffix.lower() in FONT_EXTENSIONS
    )


def list_intro_files() -> list[Path]:
    """Liệt kê các video Intro trong assets/intro/ (ưu tiên default_intro.mp4 lên đầu)."""
    INTRO_DIR.mkdir(parents=True, exist_ok=True)
    files = [
        p for p in INTRO_DIR.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    ]
    return sorted(files, key=lambda p: (0 if p.name == DEFAULT_INTRO_PATH.name else 1, p.name))
