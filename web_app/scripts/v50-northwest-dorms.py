"""Build northwest residential blocks from the user-verified v31 footprints.

【重要：后续精修资产与可复现说明】
本模块生成的是 v50 基线导出阶段的西北片区宿舍体块。当前发布资产
`web_app/public/assets/zones/academies_v50.glb` 与
`web_app/public/assets/colliders/academies_v50_collider.glb` 在此基线之上
叠加了以下人工/脚本精修提交，直接重跑全量导出将会覆盖这些精细模型：

1. `2a89ac4`（B 座恢复与山体外壳清理）：
   - 将 `59 男生宿舍三区B座`（`630760512`）恢复为 O6/O13 精细 6 层架空层 + L 形折翼
     外廊 + 绿瓦屋顶模型（可视节点 6 个：`O6 · 男生宿舍三区B座.001` 及其细部/折翼/连廊；
     碰撞节点 3 个），并补全山体外壳、清理山内残留（同步更新 `zone_01_heritage_core.glb`
     与 `zone_03_foliage.glb`）。
2. `49bdee8`（A 座重建，可由脚本幂等复现）：
   - 运行 `web_app/scripts/rebuild-boys-dorm-3a.py` 重建 `60 男生宿舍三区A座`（`-1`）
     为摆正的 5 层回字形红砖精细模型及可步入中庭（含石质花坛/石桌/石凳碰撞）。
3. `f98704b`（新科学馆中庭精修，可由脚本幂等复现）：
   - 运行 `web_app/scripts/refine-science-courtyard.py` 重建科学馆中庭景观与外廊砖柱碰撞。
4. `ea269c1`（职工宿舍片区 3 栋 10 层高层红砖住宅楼）：
   - 按实拍图在 Blender 中将 3 栋职工宿舍重建为 10 层红砖绿瓦高层住宅（替换原有 3 层体块）：
     - `49 职工宿舍 · 外观` / `· 碰撞`（`630760516`，底标高 16.30 m，屋顶 54.37 m / 碰撞顶 51.12 m，9,950 三角面）
     - `职工宿舍片区相邻楼（中段） · 外观` / `· 碰撞`（`630760514`，底标高 15.65 m，屋顶 53.72 m / 碰撞顶 50.47 m，9,950 三角面）
     - `职工宿舍片区相邻楼（南段） · 外观` / `· 碰撞`（`630760513`，底标高 15.81 m，屋顶 53.88 m / 碰撞顶 50.63 m，9,922 三角面）
     - 材质集：`职工宿舍 · 深砖红外墙`、`琉璃绿瓦`、`灰石基座`、`浅灰混凝土框`、`浅灰窗框`、
       `灰绿窗玻璃`、`阳台内壁`、`白色立管`、`深灰屋面`、`屋顶储罐金属`。
   - 若基于本脚本重新导出基线，请务必从已发布 GLB 中保留或重新移植上述 `ea269c1` 与 `2a89ac4`
     节点，再按顺序重跑 `rebuild-boys-dorm-3a.py` 与 `refine-science-courtyard.py`。
"""

import json
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.geometry import tessellate_polygon


GYM = 630760547
UPPER_DORMS = {630760512, -1}
STAFF_HIGHRISE_SITES = {630760516, 630760514, 630760513}
POST_EXPORT_OVERRIDES = {
    630760516: 'ea269c1（10层红砖绿瓦职工宿舍主楼）',
    630760514: 'ea269c1（10层红砖绿瓦职工宿舍中段）',
    630760513: 'ea269c1（10层红砖绿瓦职工宿舍南段）',
    630760512: '2a89ac4（O6/O13 精细 6 层男生宿舍三区B座）',
    -1: '49bdee8（rebuild-boys-dorm-3a.py 5 层回字形男生宿舍三区A座）',
}
UPPER_GRADE = 31.82
SITES = {
    GYM: (9, 'jianjun_gym', '建军大球馆', 1),
    630760516: (49, 'staff_residence', '职工宿舍', 10),
    630760514: (None, None, '职工宿舍片区相邻楼（中段）', 10),
    630760513: (None, None, '职工宿舍片区相邻楼（南段）', 10),
    630760478: (50, 'boys_dorm_two', '男生宿舍二区', 5),
    630760483: (51, 'boys_dorm_one', '男生宿舍一区', 5),
    630760452: (52, 'girls_dorm_one', '女生宿舍一区', 5),
    630760454: (53, 'girls_dorm_two', '女生宿舍二区', 4),
    630760455: (54, 'girls_dorm_three', '女生宿舍三区', 4),
    630760456: (None, None, '女生宿舍以北建筑（南段）', 4),
    630760457: (None, None, '女生宿舍以北建筑（中段）', 4),
    630760458: (None, None, '女生宿舍以北建筑（北段）', 4),
    630760482: (None, None, '男生宿舍一区北侧建筑', 3),
    630760512: (59, 'boys_dorm_three_b', '男生宿舍三区B座', 6),
    -1: (60, 'boys_dorm_three_a', '男生宿舍三区A座', 6),
}
DORM_SITES = frozenset(SITES)
WALKWAYS = {
    628947521, 628947532, 628947538, 1178251463, 1178251464, 1178251465,
    1312371945, 1312371949, 1315522576, 1315522578, 1315522581,
}
STOREY_HEIGHT = 3.15
COLLECTION = '13  北区 · 教学与生活区'


def make_palette(geometry):
    palette = {}
    for key, title, color, roughness in (
        ('brick', '红砖外墙', (177, 98, 82), .87),
        ('pink', '浅砖外墙', (179, 124, 107), .87),
        ('cap', '暖灰混凝土', (188, 181, 163), .85),
        ('base', '灰石基脚', (132, 129, 119), .9),
        ('roof', '灰绿屋面', (94, 116, 107), .85),
        ('frame', '浅灰窗框', (159, 165, 153), .72),
        ('glass', '暗青窗玻璃', (58, 86, 90), .37),
        ('door', '深褐入口', (73, 59, 51), .66),
    ):
        material = bpy.data.materials.new(f'西北宿舍及周边建筑 · {title}')
        rgba = (*[geometry.linear(value/255) for value in color], 1)
        material.diffuse_color = rgba
        material.use_nodes = True
        shader = material.node_tree.nodes['Principled BSDF']
        shader.inputs['Base Color'].default_value = rgba
        shader.inputs['Roughness'].default_value = roughness
        palette[key] = material
    return palette


def survey_coordinates(map_path, transform, geometry):
    paths = []
    rings = {}
    for key, _, points in json.loads(Path(map_path).read_text(encoding='utf-8-sig')):
        if key in DORM_SITES:
            if points[0] != points[-1]:
                raise ValueError(f'Open northwest building outline {key}')
            ring = [(transform @ Vector((x,y,0))).to_2d() for x,y in points[:-1]]
            rings[key] = ring if geometry.signed_area(ring)>0 else ring[::-1]
        if key in WALKWAYS:
            line = [(transform @ Vector((x,y,0))).to_2d() for x,y in points]
            paths.extend(zip(line, line[1:]))
    if rings.keys()!=DORM_SITES or not paths:
        raise ValueError('The v31 map is missing northwest building outlines or their paths')
    return rings, paths


def frontage(ring, paths, geometry):
    def distance(a, b):
        direction = (b-a).normalized()
        outward = Vector((direction.y,-direction.x))
        middle = (a+b)/2
        nearest = float('inf')
        for lo,hi in paths:
            edge = hi-lo
            if edge.length_squared<1e-6:
                continue
            factor = min(1,max(0,(middle-lo).dot(edge)/edge.length_squared))
            offset = lo+edge*factor-middle
            if offset.dot(outward)>0:
                nearest = min(nearest,offset.length_squared)
        return nearest

    edges = list(geometry.edges(ring))
    candidates = [(a,b) for a,b in edges if (b-a).length>=5.0] or edges
    return min(candidates,key=lambda edge:distance(*edge))


def footprint_dimensions(ring, geometry, scale):
    def box(a,b):
        axis = (b-a).normalized()
        lateral = Vector((axis.y,-axis.x))
        sides = []
        for direction in (axis,lateral):
            projected = [position.dot(direction) for position in ring]
            sides.append(max(projected)-min(projected))
        return sides[0]*sides[1],sides

    _, sides = min((box(a,b) for a,b in geometry.edges(ring)),key=lambda item:item[0])
    return [round(value/scale,2) for value in sorted(sides,reverse=True)]


def facade(geometry, mesh, a, b, grade, floors, storey_height, *, entry):
    axis = (b-a).normalized()
    outward = Vector((axis.y,-axis.x))
    span = (b-a).length
    if span<2.2:
        return

    def strip(lo,hi,z,height,offset,width,material):
        ends = [(a+axis*u+outward*offset).to_3d() for u in (lo,hi)]
        for point in ends:
            point.z = z
        geometry.beam(mesh,*ends,width,height,material)

    count = max(1,round((span-.65)/3.15))
    bay = (span-.46)/count
    for index in range(floors):
        deck = grade+index*storey_height
        if index:
            strip(.065,span-.065,deck+.12,.21,.015,.115,'cap')
        for i in range(count):
            window = .23+(i+.5)*bay
            half = min(.88,bay*.33)
            if entry and index==0 and i==(count-1)//2:
                strip(window-.69,window+.69,deck+2.45,2.45,.034,.09,'frame')
                strip(window-.63,window+.63,deck+2.38,2.38,.082,.033,'door')
                strip(window-.63,window+.63,deck+2.35,.34,.103,.022,'glass')
                continue
            strip(window-half,window+half,deck+2.51,1.54,.029,.085,'frame')
            strip(window-half+.06,window+half-.06,deck+2.45,1.42,.078,.03,'glass')
            strip(window-.032,window+.032,deck+2.48,1.48,.099,.025,'frame')
            strip(window-half,window+half,deck+.97,.105,.061,.13,'cap')


def rounded(point, height):
    return [round(point.x,3),round(height,3),round(-point.y,3)]


def triangulated(ring):
    loop = [p.to_3d() for p in ring]
    triangles = tessellate_polygon([loop])
    if isinstance(triangles[0][0],int):
        return [[loop[index] for index in triangle] for triangle in triangles]
    return triangles


def anchor(ring):
    a,b,c = max(triangulated(ring),key=lambda t:(t[1]-t[0]).cross(t[2]-t[0]).length_squared)
    return ((a+b+c)/3).to_2d()


def tiled_roof(geometry,mesh,ring,eave,rise):
    # Clip the two tiled slopes to the revised outline, including B's folded bay.
    a,b = max(geometry.edges(ring),key=lambda edge:(edge[1]-edge[0]).length_squared)
    direction = (b-a).normalized()
    normal = Vector((direction.y,-direction.x))
    limits = [point.dot(normal) for point in ring]
    ridge = (min(limits)+max(limits))/2
    run = (max(limits)-min(limits))/2

    def ridge_distance(point):
        return point.to_2d().dot(normal)-ridge

    def roof_point(point):
        point = point.to_3d()
        point.z = eave+rise*(1-abs(ridge_distance(point))/run)
        return point

    for triangle in triangulated(ring):
        for side in (-1,1):
            clipped = []
            for p,q in geometry.edges(triangle):
                ep,eq = side*ridge_distance(p),side*ridge_distance(q)
                if ep>=0:
                    clipped.append(roof_point(p))
                if (ep>0)!=(eq>0):
                    clipped.append(roof_point(p.lerp(q,ep/(ep-eq))))
            if len(clipped)>=3:
                if (clipped[1]-clipped[0]).cross(clipped[2]-clipped[0]).z<0:
                    clipped.reverse()
                mesh.face(clipped,'roof')
    for p,q in geometry.edges(ring):
        ep,eq = ridge_distance(p),ridge_distance(q)
        edge = [p,p.lerp(q,ep/(ep-eq)),q] if ep*eq<0 else [p,q]
        for start,end in zip(edge,edge[1:]):
            lower = [Vector((*point,eave-.02)) for point in (start,end)]
            mesh.face((*lower,roof_point(end),roof_point(start)),'brick')


def gym_hall(geometry, render, physics, ring, ground):
    if len(ring)!=4:
        raise ValueError('Expected the rectangular v31 ball hall outline')
    offset = max(range(4),key=lambda i:(ring[(i+1)%4]-ring[i]).length_squared)
    a,b,c,d = ring[offset:]+ring[:offset]
    eave = ground+7.8
    ridge = eave+1.65
    r1,r2 = b.lerp(c,.5),d.lerp(a,.5)
    render.prism(ring,ground-.52,ground+.30,'base')
    render.prism(ring,ground+.30,eave,'brick')
    physics.prism(ring,ground-.52,eave,'brick')

    def at(point,z):
        return Vector((point.x,point.y,z))

    for p,q,r,s in ((a,b,r1,r2),(c,d,r2,r1)):
        render.face((at(p,eave),at(q,eave),at(r,ridge),at(s,ridge)),'roof')
    render.face((at(b,eave),at(c,eave),at(r1,ridge)),'brick')
    render.face((at(d,eave),at(a,eave),at(r2,ridge)),'brick')

    for p,q in ((a,b),(c,d),(b,c),(d,a)):
        direction = (q-p).normalized()
        front = Vector((direction.y,-direction.x))
        span = (q-p).length

        def band(lo,hi,height,depth,material):
            ends = [at(p+direction*u+front*.065,ground+height) for u in (lo,hi)]
            geometry.beam(render,*ends,.13,depth,material)

        band(.15,span-.15,7.76,.24,'cap')
        if span>30:
            for fraction in (.19,.40,.60,.81):
                center = span*fraction
                band(center-2.75,center+2.75,6.4,1.38,'frame')
                band(center-2.65,center+2.65,6.30,1.18,'glass')
                for shift in (-1.30,0,1.30):
                    u = center+shift
                    band(u-.035,u+.035,6.40,1.38,'frame')
        else:
            band(span/2-2.2,span/2+2.2,3.3,3.3,'frame')
            band(span/2-2.1,span/2+2.1,3.16,3.16,'door')
    return ridge


def guard_against_overwrite(output_dir=None, *, allow_legacy_overwrite=False):
    """防止误跑基线脚本把 ea269c1（10 层职工宿舍）与 2a89ac4（精细 B 座）覆盖回简化版。"""
    if allow_legacy_overwrite:
        return
    published_assets = (Path(__file__).resolve().parents[1] / 'public' / 'assets').resolve()
    if output_dir is not None:
        target = Path(output_dir).resolve()
        if target == published_assets or published_assets in target.parents:
            summary = '；'.join(f'{k}: {v}' for k, v in POST_EXPORT_OVERRIDES.items())
            raise RuntimeError(
                '已阻止直接覆盖发布资产目录（web_app/public/assets）：\n'
                f'当前发布 GLB 包含以下后续精修资产：{summary}。\n'
                '如确需重新生成基线，请输出到独立临时目录，或显式传入 --allow-legacy-overwrite '
                '并在导出后移植 ea269c1/2a89ac4 节点并重跑 rebuild-boys-dorm-3a.py 与 refine-science-courtyard.py。'
            )


def build_northwest_dorms(
    visible_scene, collision_scene, map_path, projected, geometry, grade,
    *, allow_legacy_overwrite=False, output_dir=None,
):
    guard_against_overwrite(output_dir, allow_legacy_overwrite=allow_legacy_overwrite)
    rings, paths = survey_coordinates(map_path,projected,geometry)
    palette = make_palette(geometry)
    scale = (projected.to_3x3() @ Vector((1,0,0))).length
    exports = {}
    for key, (number, landmark, name, floors) in SITES.items():
        ring = rings[key]
        on_upper_terrace = key in UPPER_DORMS
        ground = UPPER_GRADE if on_upper_terrace else grade.building_grades[key]
        prefix = f'{number:02d} ' if number else ''
        model_name = f'{prefix}{name}'
        render, physics = geometry.Mesh(),geometry.Mesh()
        front = frontage(ring,paths,geometry)
        if key==GYM:
            roof = gym_hall(geometry,render,physics,ring,ground)
            front = min(geometry.edges(ring),key=lambda edge:(edge[1]-edge[0]).length)
        else:
            storey_height = 3.6 if on_upper_terrace else STOREY_HEIGHT
            roof = ground+floors*storey_height+.26
            render.prism(ring,ground-.52,ground+.20,'base')
            render.prism(ring,ground+.20,roof-.15,'pink' if number in (52,53,54) else 'brick')
            render.prism(ring,roof-.15,roof,'cap')
            physics.prism(ring,ground-.52,roof,'brick')
            if on_upper_terrace:
                tiled_roof(geometry,render,ring,roof,4.1)
                tiled_roof(geometry,physics,ring,roof,4.1)
                roof += 4.1
            else:
                render.polygon(ring,roof+.004,'roof')
            for a,b in geometry.edges(ring):
                facade(geometry,render,a,b,ground,floors,storey_height,entry=(a,b)==front)

        for stage, label, mesh, materials in (
            (visible_scene, '外观', render, palette), (collision_scene, '碰撞', physics, None),
        ):
            obj = mesh.object(stage,f'{model_name} · {label}',materials)
            obj['source_collection'] = COLLECTION
            obj['layout_source'] = f'第31版确认图建筑轮廓 {key}；层数和外墙细节为示意'
            obj['survey_footprint'] = key
        a,b = front
        axis = (b-a).normalized()
        outward = Vector((axis.y,-axis.x))
        middle = (a+b)/2
        walk = middle+outward*1.4
        center = anchor(ring)
        info = {
            'footprint': key, 'map_id':number, 'id':landmark, 'name':name,
            'inferred_name': key==GYM,
            'position':rounded(center,ground), 'camera_target':rounded(center,ground+(roof-ground)*.46),
            'camera_pos':rounded(middle+outward*38+axis*19,ground+24),
            'walk_pos':rounded(walk,ground-.05 if on_upper_terrace else grade(walk.x,walk.y)),
            'map_dimensions_m':footprint_dimensions(ring,geometry,scale),
            'map_footprint_m2':round(geometry.signed_area(ring)/(2*scale*scale),2),
            'estimated_floors':floors,
        }
        exports[key] = info
    return {'sites':exports, 'landmarks':[info for info in exports.values() if info['id']]}
