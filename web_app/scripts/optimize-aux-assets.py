#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""辅助 Web 资产无损/高保真离线优化脚本。

读取只读源资产（绝不修改原文件）：
- web_app/public/assets/minimap_bg.png
- web_app/public/assets/terrain_contours.json

输出内容哈希命名的优化产物到 web_app/public/assets/optimized/：
- minimap_bg.<hash8>.webp      (640x1292 RGB WebP, quality=88, method=6)
- terrain_contours.<hash8>.json (0.1m 精度紧凑 JSON，无缩进)
- _aux_meta.json                (供 optimize-web-assets.mjs 汇总写入 assets-manifest.json)
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
from pathlib import Path
from PIL import Image


PROJECT_ROOT = Path(__file__).resolve().parents[2]
ASSETS_DIR = PROJECT_ROOT / "web_app" / "public" / "assets"
OPT_DIR = ASSETS_DIR / "optimized"

MINIMAP_SRC = ASSETS_DIR / "minimap_bg.png"
CONTOURS_SRC = ASSETS_DIR / "terrain_contours.json"
AUX_META_OUT = OPT_DIR / "_aux_meta.json"

MINIMAP_TARGET_SIZE = (640, 1292)
MINIMAP_WEBP_QUALITY = 88


def sha256_short(data: bytes, length: int = 8) -> str:
    return hashlib.sha256(data).hexdigest()[:length]


def clean_stale(pattern: str, keep_name: str) -> None:
    for old in OPT_DIR.glob(pattern):
        if old.name != keep_name and old.is_file():
            old.unlink()


def optimize_minimap() -> dict:
    if not MINIMAP_SRC.is_file():
        raise FileNotFoundError(f"缺少源小地图底图: {MINIMAP_SRC}")

    src_bytes = MINIMAP_SRC.stat().st_size
    with Image.open(MINIMAP_SRC) as im:
        src_size = im.size
        src_mode = im.mode
        # 原图 Alpha 通道全为 255，直接转 RGB 避免无意义 Alpha 体积
        rgb = im.convert("RGB")
        resized = rgb.resize(MINIMAP_TARGET_SIZE, Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        resized.save(
            buf,
            format="WEBP",
            quality=MINIMAP_WEBP_QUALITY,
            method=6,
        )
        webp_bytes = buf.getvalue()

    h = sha256_short(webp_bytes)
    filename = f"minimap_bg.{h}.webp"
    out_path = OPT_DIR / filename
    clean_stale("minimap_bg.*.webp", filename)
    out_path.write_bytes(webp_bytes)

    ratio = src_bytes / max(len(webp_bytes), 1)
    print(
        f"[aux] minimap: {src_size[0]}x{src_size[1]} {src_mode} ({src_bytes:,} B) -> "
        f"{MINIMAP_TARGET_SIZE[0]}x{MINIMAP_TARGET_SIZE[1]} RGB WebP q={MINIMAP_WEBP_QUALITY} "
        f"({len(webp_bytes):,} B, -{100 * (1 - len(webp_bytes) / src_bytes):.1f}%, {ratio:.2f}x) -> {filename}"
    )

    return {
        "url": f"optimized/{filename}",
        "fallbackUrl": "minimap_bg.png",
        "width": MINIMAP_TARGET_SIZE[0],
        "height": MINIMAP_TARGET_SIZE[1],
        "bytes": len(webp_bytes),
    }


def optimize_contours() -> dict:
    if not CONTOURS_SRC.is_file():
        raise FileNotFoundError(f"缺少源等高线文件: {CONTOURS_SRC}")

    src_raw = CONTOURS_SRC.read_bytes()
    src_bytes = len(src_raw)
    data = json.loads(src_raw.decode("utf-8"))

    # 原始数据来自约 30m 格网插值，保留 0.1m（1 位小数）视觉与精度完全无损
    contours = data.get("contours", [])
    compact_contours = []
    total_points = 0
    for item in contours:
        pts = item.get("points", [])
        rounded_pts = [[round(float(x), 1), round(float(z), 1)] for x, z in pts]
        total_points += len(rounded_pts)
        entry = dict(item)
        entry["points"] = rounded_pts
        compact_contours.append(entry)

    out_payload = {
        "source": data.get("source", ""),
        "interval": data.get("interval", 5),
        "contours": compact_contours,
    }
    out_bytes = json.dumps(out_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    h = sha256_short(out_bytes)
    filename = f"terrain_contours.{h}.json"
    out_path = OPT_DIR / filename
    clean_stale("terrain_contours.*.json", filename)
    out_path.write_bytes(out_bytes)

    ratio = src_bytes / max(len(out_bytes), 1)
    print(
        f"[aux] contours: {len(compact_contours)} lines / {total_points} pts | "
        f"{src_bytes:,} B -> {len(out_bytes):,} B (-{100 * (1 - len(out_bytes) / src_bytes):.1f}%, {ratio:.2f}x) -> {filename}"
    )

    return {
        "url": f"optimized/{filename}",
        "bytes": len(out_bytes),
    }


def main() -> int:
    OPT_DIR.mkdir(parents=True, exist_ok=True)
    minimap_meta = optimize_minimap()
    contours_meta = optimize_contours()

    aux_meta = {
        "minimap": minimap_meta,
        "contours": contours_meta,
    }
    AUX_META_OUT.write_text(
        json.dumps(aux_meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"[aux] wrote {AUX_META_OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
