"""Apply positions from the v50 photo-based garden and canteen export."""

from argparse import ArgumentParser
from math import dist
import json
from pathlib import Path


ZONE = 'zone_02_campus_modern'
ASSET = 'assets/zones/academies_v50.glb'
GARDEN = (
    ('garden', 'shuxiang_garden', '从高一学堂正门外广场往南看，题名石后是红墙月洞门。进门可上三级石阶到雕像庭院和绿瓦廊亭，西侧水池上设白石拱桥。'),
    ('study', 'xiangshan_reading', '在高一学堂南侧、高二学堂西侧，临书香园池塘。书房用分格玻璃封窗，窗外可见白石拱桥与绿瓦亭。'),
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


def senior_positions(landmarks, terrain):
    science_footprint, *arts_footprints = terrain['source_footprints'][:5]
    features = (
        ('senior_science', terrain['science_grade_m'], [science_footprint], [-303,21,-279],
         terrain['court_route'][-1], '四层理科楼按第31版的凹形轮廓定位。门前场坪接女生宿舍方向的下层步道，往南经缓坡到文科楼。'),
        ('senior_arts', terrain['arts_grade_m'], arts_footprints, [-317,24,-202],
         terrain['court_route'][1], '三层文科楼按第31版总图围成回字形。北侧通道通往中央庭院，出门可沿缓坡前往理科楼。'),
    )
    for landmark_id, grade, footprints, camera, walk, description in features:
        item = landmarks[landmark_id]
        survey = item['survey']
        x,y = survey['projected_xy']
        update_pose(item, {'position': [x,grade,-y], 'camera_pos': camera,
                           'camera_target': [x,grade+4.7,-y], 'walk_pos': walk})
        item['description'] = description
        survey.update({'map_version': 31, 'offset_m': 0, 'footprints': footprints})
    if 'stairs' in terrain:
        segment = terrain['stairs']
        stair = landmarks['terrace_stairs']
        x,y,z = segment['position']
        update_pose(stair, {'position': segment['position'], 'camera_pos': [x-24,y+15,z+19],
                            'camera_target': [x,y+1.0,z], 'walk_pos': segment['start']})
        stair['description'] = (f'从男生三区上层广场下到高三理科楼方向的石阶，共 {segment["flight_count"]} 段、'
                                f'{segment["risers"]} 级。每段之间设休息平台，楼梯两侧设护栏。')
        stair['stair_route'] = segment
        stair['survey']['map_version'] = 31
        plaza = landmarks['upper_plaza']
        plaza['description'] = '第三饭堂与男生宿舍三区之间的上层广场。沿东北侧石阶下行，可接通高三理科楼和女生宿舍方向的步道。'


def upper_positions(data, landmarks, terrain):
    lift = terrain['landmark_lift_m']
    grade = terrain['upper_grade_m']
    sites = {
        'third_canteen': [-370.0, grade, -309.7],
        'upper_plaza': [-359.7, grade, -327.0],
        'boys_three_a': [-360.3, grade, -350.6],
        'boys_three_b': [-372.9, grade, -400.0],
        'hillside_courts': [-337.2, grade, -385.0],
    }
    for key, walk in sites.items():
        item = landmarks[key]
        poses = {'walk_pos': walk}
        for name in ('position', 'camera_pos', 'camera_target'):
            x,y,z = item[name]
            poses[name] = [x,y+lift,z]
        update_pose(item, poses)
        item['zone_asset'] = 'assets/zones/zone_02_campus_modern.glb'

    bounds = data['world_bounds']
    ymax = max(grade+27, bounds['max'][1])
    bounds['max'][1] = bounds['blender_max'][2] = round(ymax, 3)
    bounds['center'][1] = round((ymax+bounds['min'][1])/2, 3)
    bounds['size'][1] = round(ymax-bounds['min'][1], 3)
    data['local_revision']['upper_terrace'] = terrain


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
    if 'senior_terrain' in models:
        senior_positions(landmarks, models['senior_terrain'])
        data['local_revision']['senior_teaching_landmarks'] = [12, 16]
    if 'upper_terrain' in models:
        upper_positions(data, landmarks, models['upper_terrain'])
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
