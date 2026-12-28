"""Apply positions from the v50 photo-based garden and canteen export."""

from argparse import ArgumentParser
from math import dist
import json
from pathlib import Path


ZONE = 'zone_02_campus_modern'
ASSET = 'assets/zones/academies_v50.glb'
GARDEN = (
    ('garden', 'shuxiang_garden', '从高一学堂正门外广场往南看，题名石后是红墙月洞门。进门可上三级石阶到雕像庭院和绿瓦廊亭，西侧水池上设白石拱桥。'),
    ('study', 'xiangshan_reading', '在高一学堂南侧、高二学堂西侧的书香园一带。园内有水池、白石拱桥和临水阅读廊。'),
    ('pavilion', 'waterside_pavilion', '位于书香园池畔。朱柱和彩梁托起青绿瓦顶，深色花栏围住临水的亭台。'),
)
CANTEENS = (
    ('56', 'student_canteen_one', '学生第一餐厅', '面向哲生广场，宽石阶通向入口柱廊。餐厅是红砖和大格窗立面，上方男生宿舍有三排可见的连续阳台。'),
    ('55', 'student_canteen_two', '学生第二餐厅', '位于生活区，紧邻学生第一餐厅。'),
)


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def update_pose(item, pose):
    for key in ('position', 'camera_pos', 'camera_target', 'walk_pos'):
        x, y, z = item[key] = pose[key]
        item[f'blender_{key}'] = [x, -z, y]
    item['zone_asset'] = ASSET
    item.pop('verification', None)


def main():
    parser = ArgumentParser(description=__doc__)
    for arg in ('base', 'export', 'base_asset_stats', 'output'):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    data, models = load(args.base), load(args.export)
    landmarks = {item['id']: item for item in data['landmarks']}

    for key, landmark_id, description in GARDEN:
        item = landmarks[landmark_id]
        update_pose(item, models['garden'][key])
        item['description'] = description
        if 'survey' in item:
            survey = item['survey']
            x, _, z = item['position']
            survey['map_version'] = 31
            survey['offset_m'] = round(dist((x, -z), survey['projected_xy']), 3)

    anchor = landmarks['third_canteen']
    for number, landmark_id, name, description in CANTEENS:
        if landmark_id not in landmarks:
            item = {'id': landmark_id, 'name': name, 'category': 'dining', 'zone': ZONE}
            data['landmarks'].insert(data['landmarks'].index(anchor), item)
        else:
            item = landmarks[landmark_id]
        pose = models['canteen'][number]
        update_pose(item, pose)
        item['description'] = description
        item['survey'] = {'id': int(number), 'map_version': 31, 'footprints': pose['source_footprints']}

    science = landmarks['new_science_hall']
    science['description'] = '位于状元桥北侧较高的场坪。馆舍按第31版的五处轮廓和兰溪湖实拍校对。红砖钟塔有青绿翘檐、相邻两面钟盘和高竖窗，桥北端经坡道接入口。'
    data['export_stats'].update(load(args.base_asset_stats))
    data['local_revision']['photo_landmarks'] = [20, 21, 55, 56]
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
