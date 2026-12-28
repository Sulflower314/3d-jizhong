#!/usr/bin/env python3
"""扫描 data/raw_photos/，按秒级拍摄时间聚类照片并可更新证据索引。

纯 Python 3 标准库即可运行；若环境已安装 Pillow，则优先用 Pillow 读取 EXIF
DateTimeOriginal，否则使用内置轻量 JPEG EXIF 解析器与文件名时间戳兜底。

常用命令：
    python data/scripts/index_photos.py --dry-run
    python data/scripts/index_photos.py --cluster-window 120 --update-index
    python data/scripts/index_photos.py --assign C001=yixiantang:ground_front --dry-run

自动归属规则（用于 --update-index，避免未确认照片被误挂到楼栋）：
1. 显式 --assign CLUSTER_ID=BUILDING_ID[:photo_type]（可多次传入）；
2. data/raw_photos/photo_assignments.json（若存在），键为 cluster_id；
3. 照片所在相对目录中出现楼栋 ID（如 data/raw_photos/yixiantang/xxx.jpg），
   若更深层目录名为 ortho/aerial_45/ground_front/detail 则作为照片类别。

所有读写路径均被限制在工程根目录（本文件上溯两级）内，不会写到 C 盘临时目录。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path, PurePosixPath
import re
import struct
import sys
from typing import Any

# 防止可选加载第三方 Pillow 时向工程外 site-packages 写入 __pycache__
sys.dont_write_bytecode = True

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RAW_DIR = PROJECT_ROOT / "data" / "raw_photos"
DEFAULT_INDEX_PATH = PROJECT_ROOT / "data" / "evidence_index.json"
COORDS_PATH = PROJECT_ROOT / "data" / "campus_coords.json"

PHOTO_TYPES = ("ortho", "aerial_45", "ground_front", "detail")
IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp",
    ".heic", ".heif", ".dng", ".cr2", ".cr3", ".nef", ".arw", ".rw2",
}
EXIF_DATETIME_ORIGINAL = 0x9003
EXIF_DATETIME_DIGITIZED = 0x9004
EXIF_IFD_POINTER = 0x8769
TIFF_DATETIME = 0x0132

FILENAME_TS_PATTERN = re.compile(
    r"(?<!\d)((?:19|20)\d{2})[-_./年]?(\d{2})[-_./月]?(\d{2})"
    r"(?:[T _\-\.日:]*?)(\d{2})[-_:]?(\d{2})[-_:]?(\d{2})(?!\d)"
)


def resolve_in_project(raw_path: str | os.PathLike[str]) -> Path:
    """解析路径并确保位于工程目录内（含 junction/symlink 解析后的真实路径）。"""
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = PROJECT_ROOT / candidate
    resolved = candidate.resolve()
    try:
        resolved.relative_to(PROJECT_ROOT)
    except ValueError as exc:
        raise ValueError(f"路径越出工程目录，已拒绝访问: {resolved}") from exc
    return resolved


def to_project_posix(path: Path) -> str:
    return PurePosixPath(path.resolve().relative_to(PROJECT_ROOT).as_posix()).as_posix()


def parse_datetime_text(value: str) -> dt.datetime | None:
    if not value:
        return None
    text = value.strip().replace("\x00", "")
    for fmt in (
        "%Y:%m:%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
    ):
        try:
            return dt.datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    try:
        return dt.datetime.fromisoformat(text[:19])
    except ValueError:
        return None


def _read_tiff_datetime(tiff: bytes) -> dt.datetime | None:
    """最小化只读 TIFF/EXIF IFD 解析器，避免强制依赖第三方库。"""
    if len(tiff) < 8:
        return None
    if tiff[:2] == b"II":
        endian = "<"
    elif tiff[:2] == b"MM":
        endian = ">"
    else:
        return None

    def u16(offset: int) -> int | None:
        if offset < 0 or offset + 2 > len(tiff):
            return None
        return struct.unpack_from(endian + "H", tiff, offset)[0]

    def u32(offset: int) -> int | None:
        if offset < 0 or offset + 4 > len(tiff):
            return None
        return struct.unpack_from(endian + "I", tiff, offset)[0]

    magic = u16(2)
    ifd0_offset = u32(4)
    if magic != 42 or ifd0_offset is None:
        return None

    def read_ifd_string(offset: int, wanted_tags: tuple[int, ...]) -> dt.datetime | None:
        count = u16(offset)
        if count is None or count > 512:
            return None
        for i in range(count):
            entry = offset + 2 + i * 12
            tag = u16(entry)
            field_type = u16(entry + 2)
            value_count = u32(entry + 4)
            if tag in wanted_tags and field_type == 2 and value_count is not None:
                if value_count <= 4:
                    raw = tiff[entry + 8 : entry + 8 + value_count]
                elif value_count <= 64:
                    value_offset = u32(entry + 8)
                    if value_offset is None:
                        continue
                    raw = tiff[value_offset : value_offset + value_count]
                else:
                    continue
                parsed = parse_datetime_text(raw.decode("ascii", errors="ignore"))
                if parsed is not None:
                    return parsed
        return None

    exif_ptr = None
    count0 = u16(ifd0_offset)
    if count0 is not None and count0 <= 512:
        for i in range(count0):
            entry = ifd0_offset + 2 + i * 12
            if u16(entry) == EXIF_IFD_POINTER:
                exif_ptr = u32(entry + 8)
                break

    if exif_ptr is not None:
        found = read_ifd_string(exif_ptr, (EXIF_DATETIME_ORIGINAL, EXIF_DATETIME_DIGITIZED))
        if found is not None:
            return found
    return read_ifd_string(ifd0_offset, (TIFF_DATETIME,))


def read_exif_datetime_stdlib(path: Path) -> dt.datetime | None:
    """纯标准库从 JPEG APP1(EXIF) 或 TIFF 文件头提取拍摄时间。"""
    try:
        with path.open("rb") as fh:
            header = fh.read(2)
            if header in (b"II", b"MM"):
                fh.seek(0)
                return _read_tiff_datetime(fh.read(256 * 1024))
            if header != b"\xff\xd8":
                return None
            while True:
                marker_prefix = fh.read(2)
                if len(marker_prefix) < 2:
                    return None
                if marker_prefix[0] != 0xFF:
                    return None
                marker = marker_prefix[1]
                if marker == 0xD9 or marker == 0xDA:
                    return None
                if marker == 0xFF:
                    fh.seek(-1, os.SEEK_CUR)
                    continue
                length_raw = fh.read(2)
                if len(length_raw) < 2:
                    return None
                segment_length = struct.unpack(">H", length_raw)[0]
                if segment_length < 2:
                    return None
                payload = fh.read(segment_length - 2)
                if marker == 0xE1 and payload.startswith(b"Exif\x00\x00"):
                    return _read_tiff_datetime(payload[6:])
    except (OSError, struct.error):
        return None


def read_exif_datetime_pillow(path: Path) -> dt.datetime | None:
    try:
        from PIL import Image  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            candidates: list[Any] = []
            try:
                exif_ifd = exif.get_ifd(EXIF_IFD_POINTER)
                candidates.extend(
                    exif_ifd.get(tag) for tag in (EXIF_DATETIME_ORIGINAL, EXIF_DATETIME_DIGITIZED)
                )
            except Exception:
                pass
            candidates.extend(exif.get(tag) for tag in (EXIF_DATETIME_ORIGINAL, TIFF_DATETIME))
            for value in candidates:
                if isinstance(value, str):
                    parsed = parse_datetime_text(value)
                    if parsed is not None:
                        return parsed
    except Exception:
        return None
    return None


def read_filename_datetime(path: Path) -> dt.datetime | None:
    match = FILENAME_TS_PATTERN.search(path.name)
    if not match:
        return None
    year, month, day, hour, minute, second = (int(group) for group in match.groups())
    try:
        return dt.datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None


def extract_timestamp(path: Path) -> tuple[dt.datetime, str]:
    captured = read_exif_datetime_pillow(path)
    if captured is not None:
        return captured, "pillow_exif_datetime_original"
    captured = read_exif_datetime_stdlib(path)
    if captured is not None:
        return captured, "stdlib_exif_datetime_original"
    captured = read_filename_datetime(path)
    if captured is not None:
        return captured, "filename"
    mtime = dt.datetime.fromtimestamp(path.stat().st_mtime)
    return mtime, "file_mtime_fallback"


def scan_photos(raw_dir: Path) -> list[dict[str, Any]]:
    if not raw_dir.exists():
        return []
    files = sorted(
        p for p in raw_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS and not p.name.startswith(".")
    )
    records: list[dict[str, Any]] = []
    for file_path in files:
        timestamp, source = extract_timestamp(file_path)
        relative_posix = to_project_posix(file_path)
        rel_to_raw = PurePosixPath(file_path.relative_to(raw_dir).as_posix()).parts
        records.append({
            "path": relative_posix,
            "captured_at": timestamp.replace(microsecond=0).isoformat(),
            "second_timestamp": int(timestamp.replace(microsecond=0).timestamp()),
            "time_source": source,
            "relative_parts": rel_to_raw[:-1],
        })
    records.sort(key=lambda item: (item["second_timestamp"], item["path"]))
    return records


def build_clusters(records: list[dict[str, Any]], window_seconds: int) -> list[dict[str, Any]]:
    clusters: list[dict[str, Any]] = []
    current_items: list[dict[str, Any]] = []
    previous_ts: int | None = None

    def flush() -> None:
        if not current_items:
            return
        start_ts = current_items[0]["second_timestamp"]
        end_ts = current_items[-1]["second_timestamp"]
        public_items = [
            {k: v for k, v in item.items() if k != "relative_parts"} for item in current_items
        ]
        clusters.append({
            "cluster_id": f"C{len(clusters) + 1:03d}",
            "start_time": dt.datetime.fromtimestamp(start_ts).isoformat(),
            "end_time": dt.datetime.fromtimestamp(end_ts).isoformat(),
            "span_seconds": end_ts - start_ts,
            "count": len(current_items),
            "items": public_items,
        })

    for record in records:
        ts = record["second_timestamp"]
        if previous_ts is not None and ts - previous_ts > window_seconds and current_items:
            flush()
            current_items = []
        current_items.append(record)
        previous_ts = ts
    flush()

    # 内部辅助索引：photo path -> cluster_id
    for cluster in clusters:
        for item in cluster["items"]:
            item["cluster_id"] = cluster["cluster_id"]
    return clusters


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def make_skeleton_entry(building: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": building.get("name", building["id"]),
        "zone": building.get("zone", ""),
        "era": "待史料核实",
        "commemorates": "待史料核实",
        "floors": 1,
        "roof_style": "待实拍核实",
        "facade_orientation": "-Y",
        "openings_and_connections": [],
        "indoor_policy": "skeleton_only",
        "evidence_status": "public_reference_only",
        "photos": {kind: [] for kind in PHOTO_TYPES},
    }


def parse_assignment_spec(spec: str, photo_types: tuple[str, ...]) -> tuple[str, str, str]:
    if "=" not in spec:
        raise ValueError(f"--assign 格式应为 CLUSTER_ID=BUILDING_ID[:photo_type]，收到: {spec}")
    cluster_id, target = spec.split("=", 1)
    cluster_id = cluster_id.strip()
    parts = target.strip().split(":")
    if not cluster_id or not parts[0]:
        raise ValueError(f"--assign 参数不完整: {spec}")
    building_id = parts[0].strip()
    photo_type = parts[1].strip() if len(parts) > 1 else "ground_front"
    if len(parts) > 2 or photo_type not in photo_types:
        raise ValueError(f"无效照片类别（可选 {photo_types}）: {spec}")
    return cluster_id, building_id, photo_type


def resolve_assignments(
    clusters: list[dict[str, Any]],
    index: dict[str, Any],
    valid_building_ids: set[str],
    explicit_assignments: list[str],
    mapping_file: Path,
    raw_dir: Path,
    photo_types: tuple[str, ...] = PHOTO_TYPES,
) -> tuple[dict[str, dict[str, str]], list[str]]:
    """返回 {relative_photo_posix: (building_id, photo_type)} 及未归属照片列表。"""
    cluster_targets: dict[str, tuple[str, str]] = {}

    mapping = load_json(mapping_file, {})
    if mapping is not None and not isinstance(mapping, dict):
        raise ValueError(f"{mapping_file} 内容必须是 JSON 对象（cluster_id -> 目标）")
    for cluster_id, target in (mapping or {}).items():
        if isinstance(target, str):
            building_id, photo_type = target, "ground_front"
        elif isinstance(target, dict):
            building_id = str(target.get("building_id", ""))
            photo_type = str(target.get("photo_type", "ground_front"))
        else:
            raise ValueError(f"photo_assignments.json 中 {cluster_id} 的目标格式不正确")
        if photo_type not in photo_types:
            raise ValueError(f"无效 photo_type: {photo_type}")
        cluster_targets[str(cluster_id).strip()] = (building_id, photo_type)

    for spec in explicit_assignments:
        cluster_id, building_id, photo_type = parse_assignment_spec(spec, photo_types)
        cluster_targets[cluster_id] = (building_id, photo_type)

    for cluster_id, (building_id, _) in cluster_targets.items():
        if building_id not in valid_building_ids and building_id not in index:
            raise ValueError(f"照片归属目标楼栋 ID 不存在: {building_id}（cluster {cluster_id}）")

    assignment_by_photo: dict[str, tuple[str, str]] = {}
    unassigned: list[str] = []
    for cluster in clusters:
        cluster_target = cluster_targets.get(cluster["cluster_id"])
        for item in cluster["items"]:
            assigned: tuple[str, str] | None = cluster_target
            if assigned is None:
                # 目录名匹配楼栋 ID，支持 data/raw_photos/<building_id>/<photo_type>/IMG.jpg
                directory_parts = PurePosixPath(item["path"]).parts[:-1]
                matched_building = next(
                    (part for part in reversed(directory_parts)
                     if part in index or part in valid_building_ids),
                    None,
                )
                if matched_building is not None:
                    kind = next(
                        (part for part in reversed(directory_parts) if part in photo_types),
                        "ground_front",
                    )
                    assigned = (matched_building, kind)
            if assigned is None:
                unassigned.append(item["path"])
            else:
                assignment_by_photo[item["path"]] = assigned

    return assignment_by_photo, unassigned


def write_json_atomic(path: Path, payload: Any) -> None:
    """临时文件写在目标同级目录（工程内部），避免 Python tempfile 写 C 盘。"""
    temp_path = path.with_name(path.name + ".tmp")
    try:
        temp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="按 EXIF/秒级时间戳聚类 data/raw_photos 中的照片并可选更新证据索引。"
    )
    parser.add_argument(
        "--raw-dir", default="data/raw_photos",
        help="照片目录（必须在工程目录内），默认 data/raw_photos",
    )
    parser.add_argument(
        "--index", default="data/evidence_index.json",
        help="证据索引路径（必须在工程目录内），默认 data/evidence_index.json",
    )
    parser.add_argument(
        "--cluster-window", type=int, default=120,
        help="相邻照片时间聚类阈值（秒），默认 120；相邻间隔超过该值则另起一组",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="仅输出分组报告与索引变更预览，不写入任何文件",
    )
    parser.add_argument(
        "--update-index", action="store_true",
        help="将已归属照片（显式 --assign、映射文件或楼栋子目录）写入 evidence_index.json",
    )
    parser.add_argument(
        "--assign", action="append", default=[], metavar="CLUSTER=BUILDING[:TYPE]",
        help="指定某分组归属的楼栋 ID 与照片类别，可重复；类别默认 ground_front",
    )
    parser.add_argument(
        "--report-out", default=None,
        help="可选：将分组报告 JSON 另存到工程内指定路径（--dry-run 下忽略写入）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_argument_parser().parse_args(argv)
    try:
        if args.cluster_window < 0:
            raise ValueError("--cluster-window 不能为负数")
        raw_dir = resolve_in_project(args.raw_dir)
        index_path = resolve_in_project(args.index)
        report_out = resolve_in_project(args.report_out) if args.report_out else None
        mapping_file = raw_dir / "photo_assignments.json"
        if not mapping_file.resolve().is_relative_to(PROJECT_ROOT):
            raise ValueError("映射文件路径越界")

        index = load_json(index_path, {})
        if not isinstance(index, dict):
            raise ValueError(f"{index_path} 顶层必须是按楼栋 ID 索引的 JSON 对象")

        coords = load_json(resolve_in_project(COORDS_PATH), {})
        buildings = coords.get("buildings", []) if isinstance(coords, dict) else []
        valid_building_ids = {b["id"] for b in buildings if isinstance(b, dict) and "id" in b}

        pillow_available = True
        try:
            import PIL  # noqa: F401  # type: ignore[import-not-found]
        except ImportError:
            pillow_available = False

        records = scan_photos(raw_dir)
        clusters = build_clusters(records, args.cluster_window)
        assignment_by_photo, unassigned = resolve_assignments(
            clusters=clusters,
            index=index,
            valid_building_ids=valid_building_ids,
            explicit_assignments=args.assign,
            mapping_file=mapping_file,
            raw_dir=raw_dir,
        )

        preview_photos: dict[str, dict[str, list[str]]] = {
            bid: {kind: [] for kind in PHOTO_TYPES} for bid in index
        }
        for bid in valid_building_ids:
            preview_photos.setdefault(bid, {kind: [] for kind in PHOTO_TYPES})

        for photo_path, (building_id, photo_type) in sorted(assignment_by_photo.items()):
            preview_photos[building_id][photo_type].append(photo_path)

        assigned_ids = sorted(bid for bid, cats in preview_photos.items() if any(cats.values()))
        report = {
            "generated_at": dt.datetime.now().replace(microsecond=0).isoformat(),
            "project_root": to_project_posix(PROJECT_ROOT),
            "raw_dir": to_project_posix(raw_dir),
            "cluster_window_seconds": args.cluster_window,
            "cluster_rule": "相邻照片秒级时间戳之差 <= cluster_window_seconds 归为同组",
            "pillow_available": pillow_available,
            "dry_run": bool(args.dry_run),
            "index_updated": False,
            "photo_file_count": len(records),
            "cluster_count": len(clusters),
            "clusters": clusters,
            "assignment_preview": {
                "assigned_photo_count": len(assignment_by_photo),
                "unassigned_photo_count": len(unassigned),
                "unassigned_photos": unassigned,
                "target_building_ids": assigned_ids,
            },
        }

        if args.update_index and not args.dry_run:
            for building in buildings:
                if isinstance(building, dict) and "id" in building:
                    index.setdefault(building["id"], make_skeleton_entry(building))
            for building_id, entry in index.items():
                if not isinstance(entry, dict):
                    continue
                entry.setdefault("indoor_policy", "skeleton_only")
                entry.setdefault("evidence_status", "public_reference_only")
                entry.setdefault("facade_orientation", "-Y")
                entry.setdefault("name", building_id)
                entry.setdefault("zone", "")
                entry.setdefault("era", "待史料核实")
                entry.setdefault("commemorates", "待史料核实")
                entry.setdefault("floors", 1)
                entry.setdefault("roof_style", "待实拍核实")
                entry.setdefault("openings_and_connections", [])
                # 以本次扫描及归属结果为真相源重建照片列表，保持幂等与路径可迁移
                entry["photos"] = {
                    kind: preview_photos.get(building_id, {}).get(kind, [])
                    for kind in PHOTO_TYPES
                }
            write_json_atomic(index_path, index)
            report["index_updated"] = True

        if report_out is not None and not args.dry_run:
            report_out.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(report_out, report)

        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"index_photos.py 执行失败: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
