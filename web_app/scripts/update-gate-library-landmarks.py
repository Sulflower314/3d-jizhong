"""Refresh the gate, academy, and library entries for the verified geometry."""

from argparse import ArgumentParser
from importlib import import_module
import json
from math import dist
from pathlib import Path


ASSET = 'assets/zones/academies_v50.glb'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def triplet(x,y,z):
    return [round(value,3) for value in (x,z,-y)]


def place(item, coordinates, *, asset=None):
    for name, values in coordinates.items():
        x,y,z = item[name] = values
        item[f'blender_{name}'] = [x,-z,y]
    if asset:
        item['zone_asset'] = asset
    item.pop('verification',None)


def gate(item):
    place(item,{'camera_pos':[0,9.8,44.0], 'camera_target':[0,5.4,0], 'walk_pos':[0,.09,8]})
    item['description'] = '老校区三连牌坊式山门，中门题有宋庆龄书写的校名。青瓦长廊西接皓东堂、东接寿屏堂，三座门洞南北贯通。'


def lobby(item, data):
    entry = triplet(*data['position'])
    forward = triplet(*data['forward'])
    x,y,z = entry
    dx,_,dz = forward
    place(item,{'camera_pos':[round(x+dx*34,3),12.6,round(z+dz*34,3)],
                'camera_target':[x,y+4.2,z],'walk_pos':triplet(*data['stair_foot'])})
    item['description'] = '大堂正门居中，面向状元桥。门前有三级灰石台阶，二楼朝桥一侧是办公室，院侧有带护栏的连通走廊。'
    item['entrance'] = {'position':entry,'forward':forward,'bridge_approach':triplet(*data['approach']),
                        'stair_treads_m':data['stair_tread_heights_m']}
    room = data['lobby']
    item['lobby'] = {'level_m':round(room['level_m'],3), 'clear_width_m':round(room['clear_width_m'],3),
                     'cross_gallery':[triplet(*point) for point in room['cross_gallery']]}


def surveyed(item, data, description):
    keys = ('position','camera_pos','camera_target','walk_pos')
    place(item,{key:data[key] for key in keys},asset=ASSET)
    item['description'] = description
    anchor = item['survey'].get('projected_xy')
    x,_,z = item['position']
    item['survey'].update({'map_version':31,'footprints':data['source_footprints'],
                           'offset_m':round(dist((x,-z),anchor),3) if anchor else 0})


def pavilion(item):
    place(item,{'position':[-225.55,.61,-175.0], 'camera_pos':[-207,10.3,-161.0],
                'camera_target':[-225.55,3.61,-175.0], 'walk_pos':[-233,.16,-174.3]})
    item['description'] = '在逸仙湖西岸校道旁，隔湖可望图书馆。亭址沿第31版西岸示意校正。'
    x,_,z = item['position']
    item['survey'].update({'map_version':31,'offset_m':round(dist((x,-z),item['survey']['projected_xy']),3)})


def main():
    parser = ArgumentParser(description=__doc__)
    for argument in ('previous','export','assets','output'):
        parser.add_argument(argument,type=Path)
    args = parser.parse_args()
    data, models = read(args.previous), read(args.export)
    landmarks = {item['id']: item for item in data['landmarks']}
    data['landmarks'] = [item for item in data['landmarks'] if item['id'] != 'lakeside_teaching']
    gate(landmarks['gate_paifang'])
    lobby(landmarks['junior_academy'],models['grade_two_front'])
    surveyed(landmarks['campus_library'],models['library'],'图书馆紧贴湖的东岸。红砖外墙、连续横窗和临水楼梯塔连成一体，陆侧校道通往入口。')
    surveyed(landmarks['yixian_lake'],models['yixian_lake'],'第31版确认图的46号水域，湖东岸紧贴图书馆，西岸校道可望向临水楼梯塔。')
    pavilion(landmarks['huanxia_pavilion'])
    turn = next(frame for frame in data['tour_keyframes'] if frame['id'] == 'tour_07_turn_to_lake')
    turn['name'] = '俯瞰逸仙湖与图书馆'
    turn['target'] = turn['camera_target'] = [-190.0,4.5,-142.5]
    turn['blender_target'] = [-190.0,142.5,4.5]
    turn['description'] = '镜头从文保中轴升起，望向逸仙湖及贴着东岸的图书馆。'
    align = import_module('align-lake-north')
    reader = align.read_helpers()
    for path in align.BASELINES:
        content = (args.assets/path).read_bytes()
        graph, _ = reader.read_glb(content)
        data['export_stats'][path.name] = align.statistics(content,graph,data['export_stats'][path.name])
    data['local_revision']['gate_gallery_halls'] = ['皓东堂','寿屏堂']
    data['local_revision']['lakeside_library'] = [6,46]
    args.output.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    main()
