"""Match the school gate's photographed proportions on a common facade line.

blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
  --python scripts/connect-heritage-gate.py -- <source-assets> <output-assets>
"""

from argparse import ArgumentParser
from copy import deepcopy
from pathlib import Path
from struct import pack
import sys
from tempfile import TemporaryDirectory

from mathutils import Matrix, Vector
import bpy


SIDE_GATE_BASE_X = 8.36
SIDE_GATE_X = 9.55
SIDE_GATE_WIDTH_SCALE = 1.05
SIDE_GATE_HEIGHT_SCALE = 1.07
INNER_GALLERY_START = 3.32
INNER_GALLERY_BASE_END = 5.71
INNER_GALLERY_END = 6.78
OUTER_GALLERY_START = 12.20

PALETTE = {
    'brick': '烧结红砖 · 错缝',
    'stone': '花岗岩 · 浅米',
    'cream': '暖黄灰批荡',
    'roof': '孔雀绿 · 板瓦',
    'tile': '孔雀绿 · 筒瓦',
    'ridge': '孔雀绿 · 正脊',
}


def build_connectors(scene, geometry, hall_spans, *, collision):
    palette = {key: bpy.data.materials.new(name) for key, name in PALETTE.items()}
    for side, hall, wall_index in ((-1, '皓东堂', 1), (1, '寿屏堂', 0)):
        end = abs(hall_spans[hall][wall_index]) + .50
        width = end - OUTER_GALLERY_START
        center = (OUTER_GALLERY_START + end) / 2
        mesh = geometry.Mesh()
        frame = geometry.Frame((side*center,0),(0,1))
        for fraction in (.32, .72):
            x = side*(fraction-.5)*width
            base = frame.rect(x,0,.70,.78)
            post = frame.rect(x,0,.52,.59)
            mesh.prism(base,.025,.23,'stone')
            mesh.prism(post,.22,3.22,'brick')
            mesh.prism(base,3.12,3.26,'stone')
        mesh.prism(frame.rect(0,0,width,2.09),-.075,.102,'stone')
        mesh.prism(frame.rect(0,0,width,1.94),3.12,3.665,'stone')
        if not collision:
            mesh.prism(frame.rect(0,0,width,2.07),3.66,3.895,'cream')
            geometry.roof(mesh,frame,width+.06,2.77,3.88,.91)
            count = int(width/.70)-1
            for y in (-.98,.98):
                for index in range(count):
                    x = (index-(count-1)/2)*.70
                    diamond = [frame.point(x+t,y,3.39+h) for t,h in
                               ((-.13,0),(0,-.12),(.13,0),(0,.12))]
                    for a,b in geometry.edges(diamond):
                        geometry.tube(mesh,a,b,.021,'cream',5)
        obj = mesh.object(scene,f'校门连廊 · 接{hall}',None if collision else palette)
        obj['source_collection'] = '01  山门 · 牌坊与连廊'
        obj['layout_source'] = '校门正面实拍，沿牌坊东西轴加长外侧低檐廊'

        if collision:
            mesh = geometry.Mesh()
            inside = (INNER_GALLERY_START + INNER_GALLERY_END) / 2
            frame = geometry.Frame((side*inside,0),(0,1))
            mesh.prism(frame.rect(0,0,INNER_GALLERY_END-INNER_GALLERY_START,1.74),3.12,3.655,'stone')
            mesh.object(scene,f'校门连廊 · 坊间石枋接{hall}')


def build_hall_signs(scene, geometry, hall_spans, forward):
    palette = {key:bpy.data.materials.new(name) for key,name in
               (('wood','柚木 · 暗红'),('green','墨绿 · 彩画'))}
    font = bpy.data.fonts.load('/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc',
                               check_existing=True)
    for hall, (left, right) in hall_spans.items():
        frame = geometry.Frame(((left+right)/2,4.76-forward),(0,-1))
        plaque = geometry.Mesh()
        plaque.prism(frame.rect(0,0,.70,.18),8.22,9.53,'green')
        plaque.prism(frame.rect(0,.093,.52,.07),8.35,9.39,'wood')
        plaque.prism(frame.rect(0,.025,.83,.25),9.46,9.59,'green')
        plaque.object(scene,f'{hall} · 廊檐竖匾',palette)
        orientation = Matrix((frame.right.to_3d(),Vector((0,0,1)),
                              frame.front.to_3d())).transposed()
        for index,character in enumerate(hall):
            text = bpy.data.curves.new(f'{hall}匾字{index+1}','FONT')
            text.body, text.font, text.size = character, font, .32
            text.align_x = text.align_y = 'CENTER'
            text.extrude = .007
            text.materials.append(palette['green'])
            obj = bpy.data.objects.new(text.name,text)
            scene.collection.objects.link(obj)
            obj.matrix_world = Matrix.Translation(frame.point(0,.132,9.23-index*.35)) @ orientation.to_4x4()


def align_gate(helpers, original, *, collision):
    graph, binary = helpers.read_glb(original)
    hall_fits = {hall:helpers.gate_hall_fit(hall) for hall in helpers.GATE_HALL_SPANS}
    side_gates = {'西门':-1, '东门':1}
    lanterns = {}
    for hall,fit in hall_fits.items():
        first = helpers.HALLS[hall][2]
        for number in range(first,first+6):
            name = f'{helpers.LANTERN}.{number:03d}' if number else helpers.LANTERN
            lanterns[name] = fit
    replaced = {'连廊 · 石枋与菱纹.001','连廊 · 石枋与菱纹.003'}
    inner_sides = {'连廊 · 石枋与菱纹':-1, '连廊 · 石枋与菱纹.002':1}
    inner_scale = (INNER_GALLERY_END-INNER_GALLERY_START)/(INNER_GALLERY_BASE_END-INNER_GALLERY_START)
    hall_count = side_gate_count = inner_count = 0
    nodes = []
    indices = {}
    for index,node in enumerate(graph['nodes']):
        source = node.get('extras',{}).get('source_object',node['name'])
        building = source.partition(' · ')[0]
        if source in replaced:
            continue
        fit = hall_fits.get(building) or lanterns.get(source)
        if fit:
            if 'matrix' not in node:
                raise ValueError(f'Expected rotated hall component {source}')
            scale, shift = fit
            matrix = node['matrix']
            matrix[0:16:4] = [value*scale for value in matrix[0:16:4]]
            matrix[12] += shift
            matrix[14] += helpers.GATE_HALL_FORWARD_M
            hall_count += 1
        elif building in side_gates:
            side = side_gates[building]
            scale = [SIDE_GATE_WIDTH_SCALE,SIDE_GATE_HEIGHT_SCALE,1]
            shift = [side*(SIDE_GATE_X-SIDE_GATE_BASE_X*SIDE_GATE_WIDTH_SCALE),0,0]
            helpers.set_root_transform(graph,index,'scale',scale)
            node['translation'] = shift
            side_gate_count += 1
        elif source in inner_sides:
            helpers.set_root_transform(graph,index,'scale',[inner_scale,1,1])
            node['translation'] = [inner_sides[source]*INNER_GALLERY_START*(1-inner_scale),0,0]
            inner_count += 1
        indices[index] = len(nodes)
        nodes.append(node)
    counts = (hall_count, side_gate_count, inner_count)
    if counts != ((2,2,0) if collision else (26,8,2)):
        raise ValueError(f'Unexpected hall, side gate or inner gallery node counts: {counts}')
    graph['nodes'] = nodes
    for scene in graph['scenes']:
        if 'nodes' in scene:
            scene['nodes'] = [indices[index] for index in scene['nodes'] if index in indices]
    return helpers.write_glb(graph,binary)


def graft(helpers, original, supplement):
    base, binary = helpers.read_glb(original)
    addon, payload = helpers.read_glb(supplement)
    if len(base['buffers']) != 1 or len(addon['buffers']) != 1 or 'images' in addon:
        raise ValueError('Expected embedded geometry with the existing gate materials')
    name_set = {node.get('name') for node in base['nodes']}
    if name_set & {node['name'] for node in addon['nodes']}:
        raise ValueError('The gate already contains the new connectors')
    columns = {name: len(base[name]) for name in ('bufferViews','accessors','meshes','nodes')}
    material_indices = {material['name']: index for index, material in enumerate(base.get('materials', []))}
    binary, payload = binary[8:], payload[8:]
    for view in addon['bufferViews']:
        base['bufferViews'].append({**view, 'byteOffset': len(binary)+view.get('byteOffset',0)})
    for accessor in addon['accessors']:
        accessor = dict(accessor)
        if 'bufferView' in accessor:
            accessor['bufferView'] += columns['bufferViews']
        base['accessors'].append(accessor)
    for mesh in addon['meshes']:
        mesh = deepcopy(mesh)
        for primitive in mesh['primitives']:
            primitive['attributes'] = {key: value+columns['accessors'] for key,value in primitive['attributes'].items()}
            primitive['indices'] += columns['accessors']
            draco = primitive.get('extensions',{}).get('KHR_draco_mesh_compression')
            if draco:
                draco['bufferView'] += columns['bufferViews']
            if 'material' in primitive:
                name = addon['materials'][primitive['material']]['name']
                primitive['material'] = material_indices[name]
        base['meshes'].append(mesh)
    roots = addon['scenes'][addon['scene']]['nodes']
    base['scenes'][base['scene']]['nodes'].extend(index+columns['nodes'] for index in roots)
    for node in addon['nodes']:
        if 'children' in node or 'mesh' not in node:
            raise ValueError('Expected static gate meshes')
        base['nodes'].append({**node, 'mesh': node['mesh']+columns['meshes']})
    size = len(binary)+len(payload)
    base['buffers'][0]['byteLength'] = size
    return helpers.write_glb(base,pack('<I4s',size,b'BIN\0')+binary+payload)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('destination',type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import importlib
    geometry = importlib.import_module('v50-garden')
    helpers = importlib.import_module('rotate-heritage-halls')
    for relative, collision in ((helpers.HERITAGE,False),(helpers.COLLIDER,True)):
        output = args.destination/relative
        if output.exists() or output.is_symlink():
            raise FileExistsError(output)
        output.parent.mkdir(parents=True,exist_ok=True)
        scene = bpy.data.scenes.new('Gate gallery additions')
        bpy.context.window.scene = scene
        build_connectors(scene,geometry,helpers.GATE_HALL_SPANS,collision=collision)
        if not collision:
            build_hall_signs(scene,geometry,helpers.GATE_HALL_SPANS,helpers.GATE_HALL_FORWARD_M)
        with TemporaryDirectory(dir=args.destination) as temp:
            glb = Path(temp)/'gate.glb'
            bpy.ops.export_scene.gltf(filepath=str(glb),use_active_scene=True,export_extras=True,
                                      export_animations=False,export_materials='NONE' if collision else 'EXPORT',
                                      export_draco_mesh_compression_enable=True,
                                      export_draco_position_quantization=16)
            original = align_gate(helpers,(args.source/relative).read_bytes(),collision=collision)
            data = graft(helpers,original,glb.read_bytes())
        with output.open('xb') as stream:
            stream.write(data)
        print(f'{relative}: aligned halls, wider gate and continuous galleries ({len(data)} bytes)',flush=True)


if __name__ == '__main__':
    main()
