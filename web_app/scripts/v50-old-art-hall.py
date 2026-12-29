"""Model the old art hall across from the senior arts building, from plan and photo."""

import json
from pathlib import Path

import bpy
from mathutils import Matrix, Vector


FOOTPRINT = 630760450
GRADE = .24
EAVES = 7.2
PALETTE = {
    'brick': ('红砖', '#a85b42', .84),
    'stone': ('浅灰基脚与压顶', '#9c9b91', .89),
    'glass': ('灰蓝玻璃', '#3c5960', .36),
    'frame': ('灰白钢窗框', '#c2c1b6', .72),
    'roof': ('内收青绿瓦', '#346752', .61),
    'tile': ('青绿瓦陇', '#517762', .59),
    'ridge': ('绿瓦收边', '#305642', .68),
}


def materials(geometry):
    result = {}
    for key,(label,color,roughness) in PALETTE.items():
        material = bpy.data.materials.new(f'旧艺术馆 · {label}')
        rgba = (*(geometry.linear(int(color[k:k+2],16)/255) for k in (1,3,5)),1)
        material.diffuse_color = rgba
        material.use_nodes = True
        shader = material.node_tree.nodes['Principled BSDF']
        shader.inputs['Base Color'].default_value = rgba
        shader.inputs['Roughness'].default_value = roughness
        result[key] = material
    return result


def add_facade(mesh, geometry, a, b, *, photo_face):
    direction = (b-a).normalized()
    outward = Vector((direction.y,-direction.x))
    span = (b-a).length

    def point(u, z, offset=0):
        xy = a + direction*u + outward*offset
        return Vector((xy.x,xy.y,z))

    def strip(lo,hi,low,high,offset,key,width=.06):
        geometry.beam(mesh,point(lo,high,offset),point(hi,high,offset),width,high-low,key)

    def windows(lo,hi,low,high,bays,rows,depth):
        strip(lo,hi,low,high,depth,'glass',.055)
        for i in range(bays+1):
            u = lo+(hi-lo)*i/bays
            strip(u-.029,u+.029,low,high,depth+.045,'frame')
        for j in range(rows+1):
            z = low+(high-low)*j/rows
            strip(lo,hi,z-.030,z+.030,depth+.045,'frame')

    strip(0,span,GRADE-.24,GRADE+.36,.064,'stone',.13)
    strip(0,span,EAVES-.41,EAVES-.20,.068,'stone',.135)
    if not photo_face:
        for i in range(1,max(1,round(span/4.0))):
            center = span*i/round(span/4.0)
            windows(center-.64,center+.64,GRADE+3.65,GRADE+5.28,2,2,.088)
        return

    windows(span*.29,span*.97,GRADE+.24,GRADE+2.47,12,2,.10)
    for i in range(4):
        center = span*(.66+i*.092)
        windows(center-.30,center+.30,GRADE+3.61,GRADE+5.83,1,4,.11)
    for u in (span*.29,span*.57,span*.98):
        strip(u-.12,u+.12,GRADE,GRADE+2.53,.21,'frame',.24)

def curved_sign_wall(visible, collision, geometry, a, b):
    span = (b-a).length
    axis = (b-a).normalized()
    front = Vector((axis.y,-axis.x))
    origin = a+axis*(span*.06)
    width = span*.41

    def normal(u):
        slope = -5.8*(1-2*u)/width
        return (front-axis*slope).normalized()

    def point(u, z, thickness):
        xy = origin+axis*(width*u)+front*(1.85-5.8*u*(1-u))+normal(u)*thickness
        return Vector((xy.x,xy.y,z))

    def wall_strip(mesh,start,end,bottom,top,inside,outside,material):
        def section(u):
            return [point(u,z,side) for z,side in ((bottom(u),inside),(top(u),inside),
                                                    (top(u),outside),(bottom(u),outside))]

        count = max(1,round((end-start)*40))
        rings = [section(start+(end-start)*i/count) for i in range(count+1)]
        mesh.face(rings[0][::-1],material)
        for left,right in zip(rings,rings[1:]):
            for i in range(4):
                j = (i+1)%4
                mesh.face((left[i],left[j],right[j],right[i]),material)
        mesh.face(rings[-1],material)

    def crown(u):
        return 10.72-1.10*u

    # Leave an actual opening through the brick and carry the gray band across its lintel.
    cut_start,cut_end = .56,.90
    for mesh in (visible,collision):
        for lo,hi,bottom,top in ((0,1,lambda u: GRADE,lambda u: 7.48),
                                (0,cut_start,lambda u: 7.48,crown),
                                (cut_end,1,lambda u: 7.48,crown),
                                (cut_start,cut_end,lambda u: 8.71,crown)):
            wall_strip(mesh,lo,hi,bottom,top,-.17,.20,'brick')
        for u in (0,1):
            end = point(u,EAVES-.025,0)
            back = (origin+axis*(width*u)-front*.15).to_3d()
            back.z = end.z
            geometry.beam(mesh,back,end,.32,end.z-GRADE,'brick')
    wall_strip(visible,0,1,lambda u:crown(u)-.51,lambda u:crown(u)-.27,
               .198,.229,'stone')
    wall_strip(visible,0,1,lambda u:crown(u)-.025,lambda u:crown(u)+.03,
               -.18,.225,'stone')
    u = .185
    outward = normal(u)
    return point(u,6.76,.238), Vector((-outward.y,outward.x)), outward


def place_letters(scene, spec, material):
    point,direction,outward = spec
    font = next((item for item in bpy.data.fonts if item.packed_file and
                 any(tag in item.name.casefold() for tag in ('hei','cjk','simsun','思源','宋','楷'))),None)
    if font is None:
        path = Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')
        if not path.is_file():
            return
        font = bpy.data.fonts.load(str(path),check_existing=True)
    x,z = direction.to_3d(),outward.to_3d()
    up = Vector((0,0,1))
    rotation = Matrix((x,up,z)).transposed().to_4x4()
    for i,glyph in enumerate('艺术馆'):
        shape = bpy.data.curves.new(f'旧艺术馆 · {glyph}','FONT')
        shape.body,shape.font,shape.size = glyph,font,1.13
        shape.align_x,shape.align_y = 'CENTER','CENTER'
        shape.extrude = .024
        shape.materials.append(material)
        obj = bpy.data.objects.new(shape.name,shape)
        scene.collection.objects.link(obj)
        obj.matrix_world = Matrix.Translation(point-up*i*.95) @ rotation


def build_old_art_hall(visible_scene, collision_scene, map_path, projected, geometry):
    source = next(points for key,_,points in json.loads(Path(map_path).read_text(encoding='utf-8-sig'))
                  if key == FOOTPRINT)
    if source[0] != source[-1]:
        raise ValueError('Expected the closed old arts group footprint')
    ring = [(projected @ Vector((x,y,0))).to_2d() for x,y in source[:-1]]
    if geometry.signed_area(ring) < 0:
        ring.reverse()
    faces = list(geometry.edges(ring))
    facade = max((pair for pair in faces if (pair[0]+pair[1]).x/2 < -202
                  and (pair[1]-pair[0]).normalized().x > .8),key=lambda pair:(pair[0]-pair[1]).length)
    a,b = facade
    front = Vector(((b-a).y,-(b-a).x)).normalized()
    center = a.lerp(b,.52)
    axis = (b-a).normalized()
    visible, collision = geometry.Mesh(),geometry.Mesh()
    visible.prism(ring,GRADE-.48,EAVES,'brick')
    visible.polygon(ring,EAVES+.013,'stone')
    collision.prism(ring,GRADE-.45,EAVES,'brick')
    for start,end in faces:
        add_facade(visible,geometry,start,end,photo_face=(start,end)==facade)
    letters = curved_sign_wall(visible,collision,geometry,a,b)
    frame = geometry.Frame(center-front*6,front)
    geometry.roof(visible,frame,(a-b).length*.69,8.4,EAVES-.46,.84)
    apron = geometry.Frame(center+front*1.8,front).rect(0,0,(a-b).length*.71,3.6)
    visible.prism(apron,-.37,GRADE-.016,'stone')
    collision.prism(apron,-.37,GRADE-.016,'stone')
    palette = materials(geometry)
    for scene,mesh,suffix,mats in ((visible_scene,visible,'红砖立面及前坪',palette),
                                  (collision_scene,collision,'建筑碰撞',None)):
        obj = mesh.object(scene,f'旧艺术馆 · {suffix}',mats)
        obj['source_collection'] = '13  北区 · 教学与生活区'
        obj['layout_source'] = '第31版旧艺术馆片区轮廓，用户实拍 IMG_8772'
    place_letters(visible_scene,letters,palette['frame'])

    def three(xy,z):
        return [round(xy.x,3),round(z,3),round(-xy.y,3)]

    return {'position':three(center-front*6,GRADE), 'camera_pos':three(center+front*22-axis*18,9.5),
            'camera_target':three(center,4.6), 'walk_pos':three(center+front*2.4,GRADE),
            'source_footprints':[FOOTPRINT]}
