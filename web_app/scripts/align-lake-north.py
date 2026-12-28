"""Align the two retained halls and remove the O13 geometry replaced by the v50 export."""

from argparse import ArgumentParser
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import re


BASELINES = {
    Path('zones/zone_01_heritage_core.glb'): '366f5706e350ff21dbc7cb7ba93be1028ed4acbbb728a208a3a3e356a467821a',
    Path('zones/zone_02_campus_modern.glb'): 'dba2146c78c10c672752dd254cc17ec86cc347da91aa3d9bd4e88b254940ce18',
    Path('zones/zone_03_foliage.glb'): 'b5dbe469591cadbf60fda978048d3084438ab254bc4b7e7e58f9efa9a0656382',
    Path('colliders/campus_collider.glb'): 'd276abe5a967711fa2557fbc4f90c3393c29e7aae5ddc899349903286825e8f5',
}
# V31 location anchors 58 and 43, translated from the O13 scene into Three X/Y/Z.
SHIFTS = {'初静堂': (26.845, 0, -53.317), '科学馆': (27.588, 0, -33.356)}
SOURCE_SHIFTS = {
    '校道 · 弧臂路灯.032': (3.3, 0, 0),
    '校道 · 弧臂路灯.036': (-50.10, 0, 0),
    '校道 · 弧臂路灯.037': (-29.50, 0, 0),
    '校道 · 弧臂路灯.038': (-7.35, 0, 0),
    '校道 · 弧臂路灯.045': (0, 0, 12.4),
    '校道 · 弧臂路灯.047': (0, 0, 17.25),
    'O6 · 浣霞亭': (66.45, 0, -68),
    'O6 · 浣霞亭 · 细部': (66.45, 0, -68),
}
UPPER_TERRACE = re.compile(
    r'^O6 · (?:第三饭堂|男生三区上层广场|男生宿舍三区[AB]座|山地球场步道|球场连接廊)(?:$| · )'
)
REBUILT_UPPER_DORMS = re.compile(r'^O6 · 男生宿舍三区(?:A座|B座(?: · (?:折翼|连廊))?)(?: · 细部)?$')
REPLACED_FOLIAGE_BATCHES = {
    'Foliage_木麻黄_-3_3_0', 'Foliage_榕荫_-2_3_0', 'Foliage_小叶榕_-2_3_0', 'Foliage_南洋杉_-3_3_0',
}
# Old mesh centers and measured Three.js X/Z bounds from the v31 plan.
SPORT_LOCATIONS = {
    'O6 · 网球场': ((-341, 25.5), (-274.76, -12.61), (.920, .881)),
    'O6 · 小球馆': ((-331, 54.0), (-266.42, 25.03), (.962, 1.013)),
}
REPLACED = re.compile(
    r'^(?:(?:新华学堂|艺术楼|天象馆(?:细部)?|星穹|北区 · 临湖公寓|北区 · 公寓 0[1-5]|膳堂与综合楼(?:\.001)?|'
    r'映波 · 逸仙湖|石岸 · 逸仙湖|湖东 · 教学楼|逸仙湖 · 东翼|湖畔连楼|湖亭 · 湾岸|生活区 · 楼栋 0[123]|'
    r'(?:映波|石岸) · 北区 · 心镜湖|心境湖 · 2026 (?:集散运动广场|广场路缘)|'
    r'西北区 · (?:学生公寓|宿舍侧翼) 0[12]|北山 · 教工宿舍(?:\.00[12])?|篮球场组|网球场组\.002|'
    r'O6 · (?:新科学馆|书香园(?:林径)?|香山书房|红柱水亭|高三理科楼|高三文科楼|文理楼间庭院|广场下行楼梯|图书馆|'
    r'女生宿舍[二三]区|男生三区旁篮球场))'
    r'(?:$| · )|Foliage_新华学堂_)'
)


def read_helpers():
    spec = importlib.util.spec_from_file_location('heritage_glb', Path(__file__).with_name('rotate-heritage-halls.py'))
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    return helpers


def edit(data, helpers):
    document, binary = helpers.read_glb(data)
    if document.get('skins') or document.get('animations') or any(node.get('children') for node in document['nodes']):
        raise ValueError('Expected a flat, static exported scene')
    roots = document['scenes'][document['scene']]['nodes']
    removed = []
    translated = []
    for index in roots:
        node = document['nodes'][index]
        source = node.get('extras', {}).get('source_object', node.get('name', ''))
        if REPLACED.match(source) or REBUILT_UPPER_DORMS.fullmatch(source) or node.get('name') in REPLACED_FOLIAGE_BATCHES:
            removed.append(index)
            continue
        structure = source.removesuffix(' · 细部')
        if structure in SPORT_LOCATIONS:
            (x,z), (new_x,new_z), (sx,sz) = SPORT_LOCATIONS[structure]
            transform = [sx,0,0,0, 0,1,0,0, 0,0,sz,0, new_x-sx*x,0,new_z-sz*z,1]
            helpers.set_root_transform(document,index,'matrix',transform)
            translated.append(index)
            continue
        building = source.partition(' · ')[0]
        shift = SOURCE_SHIFTS.get(source, SHIFTS.get(building))
        if UPPER_TERRACE.match(source):
            shift = (0, 28.10, 0)
        if shift:
            helpers.set_root_transform(document, index, 'translation', list(shift))
            translated.append(index)
    excluded = set(removed)
    kept = [index for index in range(len(document['nodes'])) if index not in excluded]
    remapped = {old: new for new, old in enumerate(kept)}
    document['nodes'] = [document['nodes'][index] for index in kept]
    for scene in document['scenes']:
        if 'nodes' in scene:
            scene['nodes'] = [remapped[index] for index in scene['nodes'] if index in remapped]
    result = helpers.write_glb(document, binary)
    if helpers.read_glb(result)[1] != binary:
        raise ValueError('The Draco payload changed')
    return result, document, removed, translated


def statistics(binary, document, previous):
    active = document['scenes'][document['scene']]['nodes']
    if any('children' in document['nodes'][index] for index in active):
        raise ValueError('Expected a flat exported scene')
    primitives = [primitive for idx in active if 'mesh' in document['nodes'][idx]
                  for primitive in document['meshes'][document['nodes'][idx]['mesh']]['primitives']]
    faces = sum(document['accessors'][primitive.get('indices', primitive['attributes']['POSITION'])]['count'] // 3
                for primitive in primitives if primitive.get('mode', 4) == 4)
    return {**previous, 'bytes': len(binary), 'size_mb': round(len(binary) / 1048576, 3),
            'size_mb_decimal': round(len(binary) / 1000000, 3), 'faces': faces, 'objects': len(active)}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('source_assets', type=Path)
    parser.add_argument('output_assets', type=Path)
    args = parser.parse_args()
    if args.source_assets.resolve() == args.output_assets.resolve():
        parser.error('Use a separate output directory')
    helpers = read_helpers()
    stats = {}
    previous = json.loads((args.source_assets / 'landmarks.json').read_text(encoding='utf-8'))['export_stats']
    for path, expected in BASELINES.items():
        original = (args.source_assets / path).read_bytes()
        if sha256(original).hexdigest() != expected:
            raise ValueError(f'Unexpected O13 baseline for {path}')
        result, document, removed, translated = edit(original, helpers)
        output = args.output_assets / path
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open('xb') as stream:
            stream.write(result)
        stats[path.name] = statistics(result, document, previous[path.name])
        print(f'{path}: {len(removed)} placeholder nodes removed, {len(translated)} real-building nodes aligned')
    (args.output_assets / 'export-stats.json').write_text(json.dumps(stats, indent=2) + '\n')


if __name__ == '__main__':
    main()
