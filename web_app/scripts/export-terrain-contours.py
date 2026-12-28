#!/usr/bin/env python3
"""Generate regional contours for the web map from the migration package's elevation grid."""

import argparse
import csv
import json
import math
from pathlib import Path

import contourpy
import numpy as np


INTERVAL = 5
ASSETS = Path(__file__).resolve().parent.parent / 'public' / 'assets'
SOURCE = 'v50 迁移包地形 XYZ.csv，经第 31 版中轴配准。随附地形图署名 AWS Terrain Tiles / Skadi，约 30 米格网插值。'


def read_table(path):
    with path.open(encoding='utf-8-sig', newline='') as file:
        return list(csv.DictReader(file))


def read_elevation_grid(path):
    rows = read_table(path)
    samples = {
        (float(row['East_m']), float(row['North_m'])): float(row['Elevation_m'])
        for row in rows
    }
    east = sorted({x for x, _ in samples})
    north = sorted({y for _, y in samples})
    if (len(east) < 2 or len(north) < 2
            or len(samples) != len(rows) or len(samples) != len(east) * len(north)):
        raise ValueError('Elevation samples must form a complete grid without duplicate positions.')
    grid = np.array([[samples[x, y] for x in east] for y in north])
    if not np.isfinite(grid).all():
        raise ValueError('Elevation grid contains a non-finite value.')
    return east, north, grid


def map_registration(reference, landmarks):
    survey = {
        row['编号']: complex(float(row['向东米']), float(row['向北米']))
        for row in reference
    }
    scene = {
        row['id']: complex(row['position'][0], -row['position'][2])
        for row in landmarks
    }
    origin = survey['1']
    destination = scene['gate_paifang']
    factor = (scene['yixiantang'] - destination) / (survey['2'] - origin)
    return origin, destination, factor


def clip_segment(start, end, bounds):
    enter, leave = 0.0, 1.0
    for value, next_value, (lower, upper) in zip(start, end, bounds):
        delta = next_value - value
        if delta == 0:
            if not lower <= value <= upper:
                return None
            continue
        a, b = sorted(((lower - value) / delta, (upper - value) / delta))
        enter = max(enter, a)
        leave = min(leave, b)
        if enter >= leave:
            return None

    return tuple(
        tuple(
            min(upper, max(lower, round(a + t * (b - a), 1)))
            for a, b, (lower, upper) in zip(start, end, bounds)
        )
        for t in (enter, leave)
    )


def clip_line(points, bounds):
    line = []
    for start, end in zip(points, points[1:]):
        segment = clip_segment(start, end, bounds)
        if segment is None:
            if len(line) > 1:
                yield line
            line = []
            continue
        a, b = segment
        if line and line[-1] != a:
            if len(line) > 1:
                yield line
            line = []
        if not line:
            line.append(a)
        if a != b:
            line.append(b)
    if len(line) > 1:
        yield line


def build_contours(grid, registration, bounds):
    east, north, elevations = grid
    origin, destination, factor = registration
    generator = contourpy.contour_generator(east, north, elevations, line_type='Separate')
    first = math.ceil(float(elevations.min()) / INTERVAL) * INTERVAL
    last = math.floor(float(elevations.max()) / INTERVAL) * INTERVAL
    for level in range(first, last + 1, INTERVAL):
        for line in generator.lines(level):
            projected = [(complex(x, y) - origin) * factor + destination for x, y in line]
            points = [(value.real, -value.imag) for value in projected]
            for clipped in clip_line(points, bounds):
                yield {'elevation': level, 'points': clipped}


def main():
    parser = argparse.ArgumentParser(
        description='Export 5 m contours from the unpacked v50 migration package (requires numpy and contourpy).'
    )
    parser.add_argument('migration_directory', type=Path)
    parser.add_argument('--landmarks', type=Path, default=ASSETS / 'landmarks.json')
    parser.add_argument('--output', type=Path, default=ASSETS / 'terrain_contours.json')
    args = parser.parse_args()

    reference = args.migration_directory / '03_模型参考'
    grid = read_elevation_grid(reference / '地形' / 'XYZ.csv')
    survey = read_table(reference / '第31版_确认定位图' / '地标对照.csv')
    with args.landmarks.open(encoding='utf-8') as file:
        scene = json.load(file)
    registration = map_registration(survey, scene['landmarks'])
    limits = scene['world_bounds']
    bounds = tuple((limits['min'][axis], limits['max'][axis]) for axis in (0, 2))
    contours = list(build_contours(grid, registration, bounds))
    if not contours:
        raise ValueError('No contours intersect the web map bounds.')
    result = {'source': SOURCE, 'interval': INTERVAL, 'contours': contours}
    content = json.dumps(result, ensure_ascii=False, separators=(',', ':'))
    args.output.write_text(content + '\n', encoding='utf-8')
    print(f'{len(contours)} contour lines at {INTERVAL} m intervals → {args.output}')


if __name__ == '__main__':
    main()
