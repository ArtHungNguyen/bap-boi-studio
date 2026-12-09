"""Xử lý Watch Folder, Ken Burns ảnh động, chuẩn hóa và ghép YouTube Shorts 60s bằng FFmpeg."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Callable

from src.config import (
    AUDIO_BITRATE,
    AUDIO_CHANNELS,
    AUDIO_SAMPLE_RATE,
    IMAGE_EXTENSIONS,
    SCENE_DURATION_SEC,
    TOTAL_DURATION_SEC,
    TOTAL_SCENES,
    VIDEO_EXTENSIONS,
    VIDEO_FPS,
    VIDEO_HEIGHT,
    VIDEO_WIDTH,
    find_ffmpeg,
    find_ffprobe,
    get_episode_paths,
    is_valid_media_file,
    list_font_files,
)


def _run_ffmpeg(cmd: list[str], cwd: Path | None = None, step_label: str = "FFmpeg") -> None:
    """Thực thi lệnh FFmpeg và ném lỗi tiếng Việt rõ ràng nếu thất bại."""
    res = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        tail = "\n".join(res.stderr.splitlines()[-20:]) if res.stderr else "Không rõ lỗi"
        raise RuntimeError(f"Lỗi {step_label}:\n{tail}")


def probe_media(path: Path) -> dict:
    """Đọc thông số kỹ thuật (độ phân giải, fps, codec, thời lượng) qua ffprobe."""
    ffprobe_bin = find_ffprobe()
    if not ffprobe_bin:
        raise RuntimeError("Không tìm thấy ffprobe trên hệ thống.")
    if not path.exists():
        raise FileNotFoundError(f"Không tìm thấy file media: {path}")

    cmd = [
        ffprobe_bin,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    data = json.loads(res.stdout)
    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    fps = 0.0
    if v_stream:
        rate_str = v_stream.get("r_frame_rate") or v_stream.get("avg_frame_rate") or "0/1"
        if "/" in rate_str:
            num, den = rate_str.split("/", 1)
            if float(den) > 0:
                fps = float(num) / float(den)

    return {
        "duration": float(data.get("format", {}).get("duration", 0.0) or 0.0),
        "width": int(v_stream.get("width", 0)) if v_stream else 0,
        "height": int(v_stream.get("height", 0)) if v_stream else 0,
        "fps": round(fps, 2),
        "video_codec": v_stream.get("codec_name", "") if v_stream else "",
        "pix_fmt": v_stream.get("pix_fmt", "") if v_stream else "",
        "has_audio": a_stream is not None,
        "audio_codec": a_stream.get("codec_name", "") if a_stream else "",
        "sample_rate": int(a_stream.get("sample_rate", 0)) if a_stream else 0,
        "channels": int(a_stream.get("channels", 0)) if a_stream else 0,
    }


def scan_inbox(ep_id: str) -> list[dict]:
    """Quét thư mục inbox/ của tập phim và phân loại chế độ cho 4 cảnh (pure/hybrid/images/missing)."""
    inbox_dir = get_episode_paths(ep_id)["inbox"]
    inbox_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict] = []
    for idx in range(1, TOTAL_SCENES + 1):
        prefix = f"scene_{idx:02d}"
        video_file: Path | None = None
        for ext in sorted(VIDEO_EXTENSIONS):
            candidate = inbox_dir / f"{prefix}{ext}"
            if candidate.is_file():
                video_file = candidate
                break

        image_files: list[Path] = sorted(
            p
            for p in inbox_dir.iterdir()
            if p.is_file()
            and p.suffix.lower() in IMAGE_EXTENSIONS
            and p.stem.lower().startswith(f"{prefix}_")
        )

        if video_file and image_files:
            mode = "hybrid"
            mode_label = f"Chế độ lai (1 video + {len(image_files)} ảnh Ken Burns)"
        elif video_file:
            mode = "pure_video"
            mode_label = "Thuần video (chuẩn hóa đủ 15 giây)"
        elif image_files:
            mode = "images_only"
            mode_label = f"Chỉ ảnh động ({len(image_files)} ảnh Ken Burns 15 giây)"
        else:
            mode = "missing"
            mode_label = "Chưa có nguyên liệu trong inbox/"

        results.append({
            "scene_index": idx,
            "prefix": prefix,
            "video_file": video_file,
            "image_files": image_files,
            "mode": mode,
            "mode_label": mode_label,
            "ready": mode != "missing",
        })
    return results


def make_ken_burns_clip(
    image_path: Path,
    output_path: Path,
    duration_sec: float,
    motion: str = "zoom_in",
) -> Path:
    """Tạo đoạn video chuyển động mượt (zoom/pan) từ ảnh tĩnh, scale >= 4000px trước zoompan để chống giật."""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError("Không tìm thấy FFmpeg.")

    frames = max(1, int(round(duration_sec * VIDEO_FPS)))
    # Phóng to ảnh trung gian lên 4050x7200 (>= 4000px) theo đúng tỷ lệ 9:16 trước zoompan
    if motion == "zoom_out":
        zoom_expr = f"z='1.12-0.12*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    else:
        zoom_expr = f"z='1+0.12*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"

    vf = (
        f"scale=4050:7200:force_original_aspect_ratio=increase,"
        f"crop=4050:7200,"
        f"zoompan={zoom_expr}:d={frames}:s={VIDEO_WIDTH}x{VIDEO_HEIGHT}:fps={VIDEO_FPS},"
        f"setsar=1,format=yuv420p"
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(image_path),
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=channel_layout=stereo:sample_rate={AUDIO_SAMPLE_RATE}",
        "-vf",
        vf,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-t",
        f"{duration_sec:.3f}",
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
        str(output_path),
    ]
    _run_ffmpeg(cmd, step_label=f"tạo hiệu ứng Ken Burns cho {image_path.name}")
    return output_path


def normalize_video_clip(
    input_path: Path,
    output_path: Path,
    target_duration: float,
) -> Path:
    """Chuẩn hóa clip bất kỳ về 1080x1920, 30fps, yuv420p, audio 48kHz stereo và đúng thời lượng."""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError("Không tìm thấy FFmpeg.")

    info = probe_media(input_path)
    src_duration = info["duration"]

    vf_parts = [
        f"scale={VIDEO_WIDTH}:{VIDEO_HEIGHT}:force_original_aspect_ratio=increase",
        f"crop={VIDEO_WIDTH}:{VIDEO_HEIGHT}",
        f"fps={VIDEO_FPS}",
        "setsar=1",
        "format=yuv420p",
    ]
    if src_duration > 0 and src_duration < target_duration - 0.04:
        pad_sec = target_duration - src_duration + 0.2
        vf_parts.append(f"tpad=stop_mode=clone:stop_duration={pad_sec:.3f}")

    vf = ",".join(vf_parts)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Dùng track âm thanh im lặng đồng nhất (vì voice_full.mp3 sẽ được trộn ở bước xuất cuối)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(input_path),
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=channel_layout=stereo:sample_rate={AUDIO_SAMPLE_RATE}",
        "-vf",
        vf,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-t",
        f"{target_duration:.3f}",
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
        str(output_path),
    ]
    _run_ffmpeg(cmd, step_label=f"chuẩn hóa video {input_path.name}")
    return output_path


def concat_clips(clip_paths: list[Path], output_path: Path, work_dir: Path) -> Path:
    """Nối các đoạn clip đã chuẩn hóa thành một file MP4 liền mạch."""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError("Không tìm thấy FFmpeg.")

    work_dir.mkdir(parents=True, exist_ok=True)
    list_file = work_dir / f"concat_{output_path.stem}.txt"
    lines: list[str] = []
    for clip in clip_paths:
        rel_path = clip.resolve().relative_to(work_dir.resolve()).as_posix()
        lines.append(f"file '{rel_path}'")
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        list_file.name,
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
        str(output_path.resolve()),
    ]
    _run_ffmpeg(cmd, cwd=work_dir, step_label=f"nối clip ra {output_path.name}")
    return output_path


def build_scene_15s(scene_info: dict, work_dir: Path) -> Path:
    """Dựng đúng 15 giây chuẩn hóa cho 1 cảnh từ pure_video, hybrid hoặc images_only."""
    idx = scene_info["scene_index"]
    mode = scene_info["mode"]
    video_file: Path | None = scene_info["video_file"]
    image_files: list[Path] = scene_info["image_files"]
    out_scene = work_dir / f"scene_{idx:02d}_15s.mp4"

    if mode == "missing":
        raise FileNotFoundError(f"Cảnh {idx:02d} chưa có file nào trong thư mục inbox/.")

    if mode == "pure_video" and video_file is not None:
        return normalize_video_clip(video_file, out_scene, SCENE_DURATION_SEC)

    if mode == "hybrid" and video_file is not None:
        info = probe_media(video_file)
        raw_dur = info["duration"] if info["duration"] > 0.5 else 5.0
        # Nếu clip AI dài hơn 13s trong chế độ lai thì cắt giữ tối đa 13s để chừa ít nhất 2s cho ảnh
        clip_dur = min(raw_dur, 13.0)
        remaining_dur = SCENE_DURATION_SEC - clip_dur

        segments: list[Path] = []
        v_norm = work_dir / f"scene_{idx:02d}_part0_video.mp4"
        normalize_video_clip(video_file, v_norm, clip_dur)
        segments.append(v_norm)

        per_img = remaining_dur / len(image_files)
        for img_idx, img_path in enumerate(image_files):
            motion = "zoom_in" if img_idx % 2 == 0 else "zoom_out"
            img_clip = work_dir / f"scene_{idx:02d}_part{img_idx + 1}_img.mp4"
            make_ken_burns_clip(img_path, img_clip, per_img, motion=motion)
            segments.append(img_clip)

        return concat_clips(segments, out_scene, work_dir)

    # images_only
    per_img = SCENE_DURATION_SEC / len(image_files)
    segments = []
    for img_idx, img_path in enumerate(image_files):
        motion = "zoom_in" if img_idx % 2 == 0 else "zoom_out"
        img_clip = work_dir / f"scene_{idx:02d}_img{img_idx + 1}.mp4"
        make_ken_burns_clip(img_path, img_clip, per_img, motion=motion)
        segments.append(img_clip)
    return concat_clips(segments, out_scene, work_dir)


def _mix_audio_with_video(
    merged_video: Path,
    voice_path: Path | None,
    bgm_path: Path | None,
    bgm_volume: float,
    output_path: Path,
) -> Path:
    """Trộn lời thoại voice_full.mp3 và nhạc nền vào video 60s."""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError("Không tìm thấy FFmpeg.")

    has_voice = is_valid_media_file(voice_path)
    has_bgm = is_valid_media_file(bgm_path) and bgm_volume > 0.0

    cmd = [ffmpeg_bin, "-y", "-i", str(merged_video)]

    if has_voice and has_bgm:
        cmd.extend(["-i", str(voice_path), "-stream_loop", "-1", "-i", str(bgm_path)])
        filter_complex = (
            f"[1:a]aresample={AUDIO_SAMPLE_RATE},apad=whole_dur={TOTAL_DURATION_SEC:.3f},volume=1.0[v];"
            f"[2:a]aresample={AUDIO_SAMPLE_RATE},volume={bgm_volume:.3f}[b];"
            f"[v][b]amix=inputs=2:duration=first:normalize=0[aout]"
        )
        cmd.extend(["-filter_complex", filter_complex, "-map", "0:v:0", "-map", "[aout]"])
    elif has_voice:
        cmd.extend(["-i", str(voice_path)])
        filter_complex = f"[1:a]aresample={AUDIO_SAMPLE_RATE},apad=whole_dur={TOTAL_DURATION_SEC:.3f}[aout]"
        cmd.extend(["-filter_complex", filter_complex, "-map", "0:v:0", "-map", "[aout]"])
    elif has_bgm:
        cmd.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
        filter_complex = f"[1:a]aresample={AUDIO_SAMPLE_RATE},volume={bgm_volume:.3f}[aout]"
        cmd.extend(["-filter_complex", filter_complex, "-map", "0:v:0", "-map", "[aout]"])
    else:
        cmd.extend(["-map", "0:v:0", "-map", "0:a:0"])

    cmd.extend([
        "-t",
        f"{TOTAL_DURATION_SEC:.3f}",
        "-c:v",
        "copy",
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
        str(output_path),
    ])
    _run_ffmpeg(cmd, step_label="trộn giọng đọc và nhạc nền")
    return output_path


def _burn_ass_subtitles(
    input_video: Path,
    captions_ass: Path,
    output_video: Path,
) -> Path:
    """Đốt phụ đề .ass với cwd đặt tại thư mục chứa file .ass để tránh lỗi dấu ':' trên Windows."""
    ffmpeg_bin = find_ffmpeg()
    if not ffmpeg_bin:
        raise RuntimeError("Không tìm thấy FFmpeg.")

    audio_dir = captions_ass.parent.resolve()
    copied_fonts: list[Path] = []
    for font_file in list_font_files():
        dest = audio_dir / font_file.name
        if not dest.exists():
            shutil.copy2(font_file, dest)
            copied_fonts.append(dest)

    vf_filter = (
        f"ass={captions_ass.name}:fontsdir=."
        if list_font_files()
        else f"ass={captions_ass.name}"
    )

    output_video.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(input_video.resolve()),
        "-vf",
        vf_filter,
        "-t",
        f"{TOTAL_DURATION_SEC:.3f}",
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
        str(output_video.resolve()),
    ]
    try:
        _run_ffmpeg(cmd, cwd=audio_dir, step_label="đốt phụ đề karaoke .ass")
    finally:
        for temp_font in copied_fonts:
            if temp_font.exists():
                temp_font.unlink(missing_ok=True)
    return output_video


def build_final_video(
    ep_id: str,
    bgm_path: Path | None = None,
    bgm_volume: float = 0.12,
    burn_subtitles: bool = True,
    cleanup_work: bool = False,
    progress_cb: Callable[[str, int], None] | None = None,
) -> Path:
    """Chạy toàn bộ pipeline: kiểm tra 4 cảnh -> dựng 4x15s -> ghép 60s -> trộn audio -> đốt phụ đề."""

    def _report(msg: str, pct: int) -> None:
        if progress_cb:
            progress_cb(msg, pct)

    paths = get_episode_paths(ep_id)
    work_dir = paths["work"]
    output_dir = paths["output"]
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    _report("Đang quét nguyên liệu 4 cảnh trong inbox/...", 5)
    scenes = scan_inbox(ep_id)
    missing = [f"scene_{s['scene_index']:02d}" for s in scenes if not s["ready"]]
    if missing:
        raise FileNotFoundError(
            f"Thiếu nguyên liệu trong thư mục inbox/ cho các cảnh: {', '.join(missing)}"
        )

    scene_clips: list[Path] = []
    for idx, scene_info in enumerate(scenes, start=1):
        _report(f"Đang xử lý Cảnh {idx}/4 ({scene_info['mode_label']})...", 10 + idx * 15)
        scene_clips.append(build_scene_15s(scene_info, work_dir))

    _report("Đang nối 4 cảnh 15 giây thành 60 giây...", 75)
    merged_60s = work_dir / "merged_60s.mp4"
    concat_clips(scene_clips, merged_60s, work_dir)

    _report("Đang trộn giọng lồng tiếng và nhạc nền...", 85)
    voice_file = paths["voice_full"] if is_valid_media_file(paths["voice_full"]) else None
    audio_mixed = work_dir / "mixed_60s.mp4"
    _mix_audio_with_video(
        merged_video=merged_60s,
        voice_path=voice_file,
        bgm_path=bgm_path,
        bgm_volume=bgm_volume,
        output_path=audio_mixed,
    )

    final_video = paths["final_video"]
    captions_ass = paths["captions_ass"]
    if burn_subtitles and is_valid_media_file(captions_ass, min_bytes=64):
        _report("Đang đốt phụ đề karaoke chuẩn vùng an toàn Shorts...", 93)
        _burn_ass_subtitles(audio_mixed, captions_ass, final_video)
    else:
        _report("Đang xuất file MP4 chuẩn YouTube Shorts...", 93)
        shutil.copy2(audio_mixed, final_video)

    if cleanup_work and work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)
        work_dir.mkdir(parents=True, exist_ok=True)

    _report("Hoàn tất xuất video Shorts 60 giây!", 100)
    return final_video
