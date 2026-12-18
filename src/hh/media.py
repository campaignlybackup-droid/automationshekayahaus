"""Edit intake and spec checks with ffprobe/ffmpeg (Workflow 3)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Any

from . import config, store

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mxf", ".avi", ".mkv"}
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff", ".dng", ".cr3", ".arw"}


def tools() -> dict[str, str | None]:
    return {"ffprobe": shutil.which("ffprobe"), "ffmpeg": shutil.which("ffmpeg")}


def probe(path: str) -> dict[str, Any]:
    if not tools()["ffprobe"]:
        raise RuntimeError("ffprobe not found. Install with: brew install ffmpeg")
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {r.stderr.strip()[:300]}")
    data = json.loads(r.stdout)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    out: dict[str, Any] = {"path": path, "has_video": v is not None, "has_audio": a is not None,
                           "duration": float(data.get("format", {}).get("duration") or 0)}
    if v:
        w, h = int(v.get("width", 0)), int(v.get("height", 0))
        rot = 0
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = abs(int(sd["rotation"]))
        if v.get("tags", {}).get("rotate"):
            rot = abs(int(v["tags"]["rotate"]))
        if rot in (90, 270):
            w, h = h, w
        fr = v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1"
        try:
            fps = float(Fraction(fr)) if fr != "0/0" else 0.0
        except (ValueError, ZeroDivisionError):
            fps = 0.0
        out.update({"width": w, "height": h, "codec": v.get("codec_name"), "fps": round(fps, 3),
                    "pix_fmt": v.get("pix_fmt")})
    if a:
        out.update({"audio_codec": a.get("codec_name"), "sample_rate": int(a.get("sample_rate", 0) or 0)})
    return out


def loudness(path: str) -> float | None:
    """Integrated loudness in LUFS (EBU R128)."""
    if not tools()["ffmpeg"]:
        raise RuntimeError("ffmpeg not found. Install with: brew install ffmpeg")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-af", "ebur128=framelog=quiet",
                        "-f", "null", "-"], capture_output=True, text=True, timeout=600)
    m = re.findall(r"I:\s+(-?[\d.]+|-inf)\s+LUFS", r.stderr)
    if not m or m[-1] == "-inf":
        return None
    return float(m[-1])


def _aspect_ok(w: int, h: int, target: str) -> bool:
    if target == "any" or not w or not h:
        return True
    a, b = (int(x) for x in target.split(":"))
    return abs(w / h - a / b) <= 0.02


def check_name(name: str) -> dict[str, Any]:
    pat = config.get("editing.naming_pattern")
    ok = bool(re.match(pat, Path(name).name))
    return {"name": Path(name).name, "ok": ok,
            "rule": "CLIENT_YYYYMMDD_Format_NN_vX.ext, e.g. HEKAYAHAUS_20261218_Reel_01_v2.mp4"}


def spec_check(path: str, platform: str, check_loudness: bool = True) -> dict[str, Any]:
    plats = config.get("editing.platforms", {})
    if platform not in plats:
        return {"ok": False, "failures": [f"Unknown platform '{platform}'. Known: {', '.join(plats)}"]}
    spec = plats[platform]
    info = probe(path)
    failures: list[str] = []
    warnings: list[str] = []
    name = check_name(path)
    if not name["ok"]:
        failures.append(f"File name '{name['name']}' breaks the naming rule ({name['rule']}).")
    if not info["has_video"]:
        failures.append("No video stream.")
    else:
        if not _aspect_ok(info["width"], info["height"], spec["aspect"]):
            failures.append(f"Aspect {info['width']}x{info['height']} is not {spec['aspect']} for {platform}.")
        if info["duration"] > float(spec["max_seconds"]):
            failures.append(f"{info['duration']:.1f}s is over {platform}'s {spec['max_seconds']}s.")
        if spec["aspect"] == "9:16" and info["height"] < 1920:
            warnings.append(f"Height {info['height']}px: 1080x1920 is the usual vertical export.")
    lufs = None
    if not info["has_audio"]:
        warnings.append("No audio track (fine only for silent posts).")
    elif check_loudness:
        lufs = loudness(path)
        target = float(config.get("editing.loudness_target_lufs", -14.0))
        tol = float(config.get("editing.loudness_tolerance", 2.0))
        if lufs is None:
            failures.append("Audio is silent.")
        elif abs(lufs - target) > tol:
            failures.append(f"Loudness {lufs:.1f} LUFS; target {target} ± {tol}.")
    return {"ok": not failures, "platform": platform, "failures": failures, "warnings": warnings,
            "loudness_lufs": lufs, "probe": info,
            "human_signoff_needed": True, "note": "Automated check only. A human editor signs off before approval."}


def scan(roots: list[str] | None = None, client: str | None = None) -> list[dict[str, Any]]:
    """New or changed media files under the configured folders since the last scan."""
    roots = roots or list(config.get("editing.media_roots", []))
    new: list[dict[str, Any]] = []
    with store.tx() as c:
        for root in roots:
            rp = Path(root).expanduser()
            if not rp.is_dir():
                continue
            for p in rp.rglob("*"):
                if not p.is_file() or p.name.startswith("."):
                    continue
                ext = p.suffix.lower()
                if ext not in VIDEO_EXT | PHOTO_EXT:
                    continue
                st = p.stat()
                row = c.execute("SELECT size, mtime FROM media_seen WHERE path=?", (str(p),)).fetchone()
                if row and row["size"] == st.st_size and abs(row["mtime"] - st.st_mtime) < 1:
                    continue
                # Client = first folder under the root, unless given.
                rel = p.relative_to(rp)
                who = client or (rel.parts[0] if len(rel.parts) > 1 else "")
                c.execute("INSERT OR REPLACE INTO media_seen(path, size, mtime, client, first_seen) VALUES (?,?,?,?,?)",
                          (str(p), st.st_size, st.st_mtime, who, store.now()))
                new.append({"path": str(p), "client": who, "kind": "video" if ext in VIDEO_EXT else "photo",
                            "size_mb": round(st.st_size / 1e6, 1), "changed": bool(row)})
    return new


def next_version(client: str, date: str, fmt: str, nn: int, ext: str = "mp4") -> str:
    base = f"{re.sub(r'[^A-Za-z0-9]', '', client).upper()}_{date.replace('-', '')}_{re.sub(r'[^A-Za-z0-9]', '', fmt)}_{int(nn):02d}_v"
    rows = store.rows("SELECT file_name FROM edit_versions WHERE file_name LIKE ?", (base + "%",))
    nums = [int(m.group(1)) for r in rows if (m := re.search(r"_v(\d+)\.", r["file_name"]))]
    return f"{base}{(max(nums) + 1) if nums else 1}.{ext.lstrip('.')}"
