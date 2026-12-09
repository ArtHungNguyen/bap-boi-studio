"""Tạo thước phim chuyển động 15 giây bằng các API giá rẻ nhất trên fal.ai."""

from __future__ import annotations

import os
import subprocess
import urllib.request
from pathlib import Path
from typing import Callable

import fal_client

from src.config import (
    AUDIO_BITRATE,
    AUDIO_CHANNELS,
    AUDIO_SAMPLE_RATE,
    CHARACTERS_DIR,
    VIDEO_FPS,
    VIDEO_HEIGHT,
    VIDEO_WIDTH,
    find_ffmpeg,
    get_fal_api_key,
    is_valid_media_file,
)
from src.media_gen import generate_scene_image_gemini, get_character_ref_paths
from src.video_builder import normalize_video_clip, probe_media

FAL_VIDEO_MODELS: dict[str, dict] = {
    "fal-ai/minimax/hailuo-02-fast/image-to-video": {
        "label": "MiniMax Hailuo-02 Fast (~$0.017/giây ≈ 6.500đ/cảnh 15s — RẺ NHẤT, khuyên dùng)",
        "clip_durations": (10, 6),
        "duration_type": "str",
    },
    "fal-ai/kling-video/v2.5-turbo/standard/image-to-video": {
        "label": "Kling 2.5 Turbo Standard (~$0.042/giây ≈ 16.000đ/cảnh 15s — Giữ mặt 3D mượt)",
        "clip_durations": (10, 5),
        "duration_type": "str",
    },
    "wan/v2.6/image-to-video/flash": {
        "label": "Alibaba Wan 2.6 Flash (~$0.05/giây ≈ 19.000đ/cảnh 15s — Xuất thẳng 1 cú 15s)",
        "clip_durations": (15,),
        "duration_type": "int",
    },
    "fal-ai/minimax/hailuo-02/standard/image-to-video": {
        "label": "MiniMax Hailuo-02 Standard (~$0.045/giây — Chất lượng điện ảnh cao)",
        "clip_durations": (10, 6),
        "duration_type": "str",
    },
    "fal-ai/ltx-video-v095/image-to-video": {
        "label": "LTX-Video Fast (~$0.04/clip — Tạo chuyển động siêu tốc)",
        "clip_durations": (5, 5, 5),
        "duration_type": "none",
    },
}


def extract_last_frame(video_path: Path, output_png: Path) -> Path:
    """Trích xuất khung hình cuối cùng của đoạn video để nối chuyển động liền mạch sang cảnh sau."""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError("Không tìm thấy FFmpeg để trích khung hình cuối.")
    if not is_valid_media_file(video_path):
        raise FileNotFoundError(f"Không tìm thấy video hợp lệ: {video_path}")

    output_png.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-sseof",
        "-0.15",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        str(output_png),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0 or not is_valid_media_file(output_png, min_bytes=256):
        raise RuntimeError(f"Không trích được khung hình cuối từ {video_path.name}:\n{res.stderr}")
    return output_png


def _download_url_to_file(url: str, dest_path: Path) -> Path:
    """Tải file từ URL về đĩa theo kiểu nguyên tử qua file tạm."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_name(f"{dest_path.stem}.tmp{dest_path.suffix}")
    tmp_path.unlink(missing_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "BapBoiStudio/1.0"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        tmp_path.write_bytes(resp.read())
    if not is_valid_media_file(tmp_path, min_bytes=512):
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError("File tải về từ fal.ai bị rỗng hoặc lỗi.")
    tmp_path.replace(dest_path)
    return dest_path


def _extract_fal_video_url(result: dict) -> str:
    """Tìm URL video từ payload trả về của fal_client.subscribe."""
    if not isinstance(result, dict):
        raise RuntimeError(f"Phản hồi fal.ai không hợp lệ: {result}")
    if isinstance(result.get("video"), dict) and result["video"].get("url"):
        return str(result["video"]["url"])
    if isinstance(result.get("data"), dict):
        vid = result["data"].get("video")
        if isinstance(vid, dict) and vid.get("url"):
            return str(vid["url"])
    raise RuntimeError(f"Không tìm thấy URL video trong phản hồi fal.ai: {result}")


def _extract_fal_image_url(result: dict) -> str:
    """Tìm URL ảnh từ payload trả về của fal.ai Flux."""
    if not isinstance(result, dict):
        raise RuntimeError(f"Phản hồi fal.ai không hợp lệ: {result}")
    images = result.get("images") or (result.get("data") or {}).get("images") or []
    if images and isinstance(images[0], dict) and images[0].get("url"):
        return str(images[0]["url"])
    raise RuntimeError(f"Không tìm thấy URL ảnh trong phản hồi fal.ai: {result}")


def generate_fal_scene_keyframe(image_prompt_en: str, output_png: Path) -> Path:
    """Tạo ảnh nền/cảnh 3D dọc 9:16 siêu rẻ (~$0.003) qua fal-ai/flux/schnell."""
    fal_key = get_fal_api_key()
    if not fal_key:
        raise ValueError("Chưa cấu hình FAL_KEY. Hãy nhập FAL_KEY ở thanh bên trái.")
    os.environ["FAL_KEY"] = fal_key

    result = fal_client.subscribe(
        "fal-ai/flux/schnell",
        arguments={
            "prompt": image_prompt_en.strip(),
            "image_size": "portrait_16_9",
            "num_images": 1,
        },
    )
    img_url = _extract_fal_image_url(result)
    return _download_url_to_file(img_url, output_png)


def _run_fal_i2v_clip(
    model_id: str,
    prompt_en: str,
    image_path: Path,
    duration_val: int | str | None,
    duration_type: str,
    out_mp4: Path,
) -> Path:
    """Gọi fal.ai Image-to-Video cho 1 phân đoạn chuyển động và tải MP4 về máy."""
    fal_key = get_fal_api_key()
    if not fal_key:
        raise ValueError(
            "Chưa cấu hình FAL_KEY. Hãy lấy API key tại https://fal.ai/dashboard/keys "
            "và nhập ở thanh bên trái."
        )
    os.environ["FAL_KEY"] = fal_key

    uploaded_url = fal_client.upload_file(str(image_path))
    arguments: dict = {
        "prompt": prompt_en.strip(),
        "image_url": uploaded_url,
    }
    if duration_val is not None and duration_type != "none":
        arguments["duration"] = str(duration_val) if duration_type == "str" else int(duration_val)

    # Wan 2.6 hỗ trợ aspect_ratio, còn đa số model I2V tự theo tỷ lệ ảnh đầu vào
    if model_id.startswith("wan/"):
        arguments["aspect_ratio"] = "9:16"

    result = fal_client.subscribe(model_id, arguments=arguments)
    video_url = _extract_fal_video_url(result)
    return _download_url_to_file(video_url, out_mp4)


def _stitch_shots_smoothly(shot_paths: list[Path], output_path: Path, fade_sec: float = 0.4) -> Path:
    """Ghép 2-3 đoạn clip chuyển động thành đúng >=15s thước phim liền mạch bằng xfade."""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError("Không tìm thấy FFmpeg để ghép các cú máy.")

    if len(shot_paths) == 1:
        return normalize_video_clip(shot_paths[0], output_path, 15.5)

    durations = [max(2.0, probe_media(p)["duration"]) for p in shot_paths]
    # Đảm bảo tổng thời lượng sau khi trừ overlap >= 15.2s
    inputs: list[str] = []
    filter_parts: list[str] = []
    for i, p in enumerate(shot_paths):
        inputs.extend(["-i", str(p)])
        filter_parts.append(
            f"[{i}:v]scale={VIDEO_WIDTH}:{VIDEO_HEIGHT}:force_original_aspect_ratio=increase,"
            f"crop={VIDEO_WIDTH}:{VIDEO_HEIGHT},fps={VIDEO_FPS},settb=AVTB,setsar=1,format=yuv420p[v{i}]"
        )

    cum_dur = durations[0]
    prev_label = "v0"
    for i in range(1, len(shot_paths)):
        offset = max(0.5, cum_dur - fade_sec)
        out_label = "vout" if i == len(shot_paths) - 1 else f"vx{i}"
        filter_parts.append(
            f"[{prev_label}][v{i}]xfade=transition=fade:duration={fade_sec:.3f}:offset={offset:.3f}[{out_label}]"
        )
        cum_dur = offset + durations[i]
        prev_label = out_label

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")
    tmp_out.unlink(missing_ok=True)

    cmd = [
        ffmpeg_bin,
        "-y",
        *inputs,
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=channel_layout=stereo:sample_rate={AUDIO_SAMPLE_RATE}",
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        "[vout]",
        "-map",
        f"{len(shot_paths)}:a",
        "-t",
        f"{max(15.2, cum_dur):.3f}",
        "-c:v",
        "libx264",
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(VIDEO_FPS),
        "-c:a",
        "aac",
        "-ar",
        str(AUDIO_SAMPLE_RATE),
        "-ac",
        str(AUDIO_CHANNELS),
        "-b:a",
        AUDIO_BITRATE,
        "-movflags",
        "+faststart",
        str(tmp_out),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0 or not is_valid_media_file(tmp_out, min_bytes=2048):
        tmp_out.unlink(missing_ok=True)
        raise RuntimeError(f"FFmpeg ghép các cú máy fal.ai thất bại:\n{res.stderr}")
    tmp_out.replace(output_path)
    return output_path


def _pick_default_start_image(
    scene_index: int,
    image_prompt_en: str,
    inbox_dir: Path,
    work_dir: Path,
    image_source_mode: str,
) -> Path:
    """Chọn hoặc tạo ảnh keyframe đầu tiên cho thước phim chuyển động 15s."""
    # Ưu tiên ảnh đã có sẵn trong inbox cho cảnh này (scene_0X_a.*)
    existing = sorted(inbox_dir.glob(f"scene_{scene_index:02d}_a.*"))
    if existing and is_valid_media_file(existing[0]):
        return existing[0]

    if image_source_mode == "flux":
        kf_path = work_dir / f"scene_{scene_index:02d}_flux_kf.png"
        return generate_fal_scene_keyframe(image_prompt_en, kf_path)

    # Thử Gemini Image miễn phí trước; nếu hết quota thì dùng ảnh tham chiếu nhân vật hoặc Flux
    kf_path = work_dir / f"scene_{scene_index:02d}_gemini_kf.png"
    refs = get_character_ref_paths()
    try:
        generate_scene_image_gemini(
            prompt_en=image_prompt_en,
            output_path=kf_path,
            ref_image_paths=refs,
        )
        return kf_path
    except Exception:
        pass

    bap_ref = CHARACTERS_DIR / "bap_ref.png"
    boi_ref = CHARACTERS_DIR / "boi_ref.png"
    lower_p = image_prompt_en.lower()
    if "boi" in lower_p and "bap" not in lower_p and boi_ref.is_file():
        return boi_ref
    if bap_ref.is_file():
        return bap_ref
    if boi_ref.is_file():
        return boi_ref

    return generate_fal_scene_keyframe(image_prompt_en, kf_path)


def generate_cinematic_scene_15s_fal(
    scene_index: int,
    video_prompt_en: str,
    image_prompt_en: str,
    inbox_dir: Path,
    work_dir: Path,
    model_id: str = "fal-ai/minimax/hailuo-02-fast/image-to-video",
    shot_style: str = "continuity_chain",
    image_source_mode: str = "character_or_gemini",
    start_image_path: Path | None = None,
    second_image_path: Path | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> Path:
    """Tạo trọn vẹn thước phim AI chuyển động >=15s cho Cảnh 0X và lưu vào inbox/scene_0X.mp4."""

    def _say(msg: str) -> None:
        if progress_cb:
            progress_cb(msg)

    if model_id not in FAL_VIDEO_MODELS:
        raise ValueError(f"Model fal.ai không hỗ trợ: {model_id}")

    spec = FAL_VIDEO_MODELS[model_id]
    durations: tuple[int, ...] = spec["clip_durations"]
    dur_type: str = spec["duration_type"]

    inbox_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    _say(f"Đang chuẩn bị khung hình mở đầu cho Cảnh {scene_index:02d}...")
    img1 = start_image_path or _pick_default_start_image(
        scene_index=scene_index,
        image_prompt_en=image_prompt_en,
        inbox_dir=inbox_dir,
        work_dir=work_dir,
        image_source_mode=image_source_mode,
    )

    shot_paths: list[Path] = []
    current_img = img1

    for s_idx, dur in enumerate(durations, start=1):
        _say(f"Đang render cú máy {s_idx}/{len(durations)} ({dur}s) cho Cảnh {scene_index:02d}...")
        shot_out = work_dir / f"fal_scene_{scene_index:02d}_shot{s_idx}.mp4"

        if s_idx == 1:
            shot_prompt = f"Cinematic 3D animation, fluid character motion, expressive face, smooth camera movement: {video_prompt_en}"
        else:
            shot_prompt = f"Continuation of the scene, natural lively reaction and expressive motion, smooth cinematic camera: {video_prompt_en}"
            if shot_style == "two_angle_cut":
                if second_image_path and is_valid_media_file(second_image_path):
                    current_img = second_image_path
                else:
                    existing_b = sorted(inbox_dir.glob(f"scene_{scene_index:02d}_b.*"))
                    if existing_b and is_valid_media_file(existing_b[0]):
                        current_img = existing_b[0]
                    else:
                        bap_ref = CHARACTERS_DIR / "bap_ref.png"
                        boi_ref = CHARACTERS_DIR / "boi_ref.png"
                        if current_img == bap_ref and boi_ref.is_file():
                            current_img = boi_ref
                        elif current_img == boi_ref and bap_ref.is_file():
                            current_img = bap_ref
                        else:
                            current_img = extract_last_frame(
                                shot_paths[-1],
                                work_dir / f"fal_scene_{scene_index:02d}_last{s_idx - 1}.png",
                            )
            else:
                # Chế độ mặc định: trích khung hình cuối cú máy trước để chuyển động nối tiếp hoàn hảo
                current_img = extract_last_frame(
                    shot_paths[-1],
                    work_dir / f"fal_scene_{scene_index:02d}_last{s_idx - 1}.png",
                )

        _run_fal_i2v_clip(
            model_id=model_id,
            prompt_en=shot_prompt,
            image_path=current_img,
            duration_val=dur,
            duration_type=dur_type,
            out_mp4=shot_out,
        )
        shot_paths.append(shot_out)

    _say(f"Đang ghép hoàn thiện thước phim 15 giây cho Cảnh {scene_index:02d}...")
    final_scene_mp4 = inbox_dir / f"scene_{scene_index:02d}.mp4"
    return _stitch_shots_smoothly(shot_paths, final_scene_mp4, fade_sec=0.4)
