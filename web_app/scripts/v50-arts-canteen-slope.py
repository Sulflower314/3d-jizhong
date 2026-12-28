"""Grade the path from the arts hall's southwest side to the third canteen."""

from bisect import bisect_right
import importlib.util
import json
from math import ceil
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


LOWER_PATH = 628947537
UPPER_PATH = 628947538
BOUNDARY = 628857219
CANTEEN_DOOR = (-370.0, 309.70, 31.82)
ARTS_START = (-306.8, 209.9, .22)
ROAD_WIDTH = 4.35
LOW_GROUND = -.16
SURFACE_NAMES = {
    '14–61 第三饭堂及男生三区 · 山坡台地',
    '14–61 第三饭堂及男生三区 · 山坡碰撞',
}
MATERIALS = {
    'paving': ('弯坡校道暖灰铺地', (.316,.308,.272), .86),
    'edge': ('弯坡校道浅石边', (.357,.345,.304), .88),
    'ground': ('台缘和缓坡草地', (.142,.205,.095), .94),
    'scrub': ('山坡厚草', (.112,.172,.078), .96),
    'soil': ('边坡褐土', (.213,.196,.139), .92),
}


def upper_tools():
    path=Path(__file__).with_name('v50-upper-terrain.py')
    spec=importlib.util.spec_from_file_location('v50_upper_for_arts_slope',path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def get_shapes(path, projected):
    needed={LOWER_PATH,UPPER_PATH,BOUNDARY}
    shapes={key:[(projected @ Vector((x,y,0))).to_2d() for x,y in points]
            for key,_,points in json.loads(Path(path).read_text(encoding='utf-8-sig')) if key in needed}
    if shapes.keys()!=needed or len(shapes[UPPER_PATH])<14:
        raise ValueError('Missing the arts hall road or campus boundary from the v31 map')
    return shapes


def smooth(value):
    t=max(0.0,min(1.0,value))
    return t*t*(3-2*t)


def point(xy,z):
    return Vector((xy.x,xy.y,z))


def ring_contains(ring,x,y):
    return sum((ay>y)!=(by>y) and x < ax+(bx-ax)*(y-ay)/(by-ay)
               for (ax,ay),(bx,by) in zip(ring,ring[1:]))%2!=0


def adjusted_route(shapes):
    lower_end=shapes[UPPER_PATH][0]
    if min((p-lower_end).length for p in shapes[LOWER_PATH])>.08:
        raise ValueError('The two surveyed arts hall paths no longer join')
    walk=[Vector(ARTS_START[:2]),Vector((-307.2,201.2)),Vector((-308.9,192.9)),Vector((-310.7,187.5))]
    walk.extend(shapes[UPPER_PATH][3:14])
    # The next surveyed straight grade enters the legacy canteen walls. Bend
    # east around the present footprint and finish on the known north apron.
    walk.extend(Vector(xy) for xy in ((-359.7,263.0),(-354.5,271.0),(-350.65,279.0),
                                     (-348.8,288.9),(-348.6,302.8),(-350.15,308.25),
                                     (-358.1,311.85),(-365.9,311.05),CANTEEN_DOOR[:2]))
    for _ in range(3):
        curve=[walk[0]]
        for a,b in zip(walk,walk[1:]):
            curve.extend((a.lerp(b,.22),a.lerp(b,.78)))
        curve.append(walk[-1])
        walk=curve
    cumulative=[0.0]
    for a,b in zip(walk,walk[1:]):
        cumulative.append(cumulative[-1]+(a-b).length)
    length=cumulative[-1]
    # Reach the upper apron before its south edge at Y303.8. The flat
    # final turn crosses that paving instead of running into its wall.
    apron_index=min(range(len(walk)),key=lambda i:(walk[i]-Vector((-348.65,298))).length_squared)
    uphill_run=cumulative[apron_index]-14.2
    stations=[]
    for index in range(ceil(length/.64)+1):
        s=min(length,index*.64)
        i=min(len(walk)-2,bisect_right(cumulative,s)-1)
        xy=walk[i].lerp(walk[i+1],(s-cumulative[i])/(cumulative[i+1]-cumulative[i]))
        travel=max(0,min(1,(s-14.2)/uphill_run))
        # A near-linear rise with rounded ends limits the grade change around
        # the lower junction and the flat apron at the real door.
        ease=.73*travel+.27*smooth(travel)
        stops=1-smooth((s-3.5)/9.4)
        z=.19+.03*stops+(CANTEEN_DOOR[2]-.19)*ease
        stations.append(point(xy,z))
    return stations


def normals(stations):
    axis=[(b-a).to_2d().normalized() for a,b in zip(stations,stations[1:])]
    result=[]
    for index in range(len(stations)):
        left,right=axis[max(0,index-1)],axis[min(index,len(axis)-1)]
        average=(left+right).normalized()
        result.append(Vector((-average.y,average.x))/max(.83,left.dot(average)))
    return result


def path_mesh(mesh, stations, width):
    entry=(stations[0]-stations[1]).to_2d().normalized()*1.2
    stations=[point(stations[0].xy+entry,stations[0].z),*stations]
    sections=[]
    for position,normal in zip(stations,normals(stations)):
        sections.append([point(position.xy+normal*offset,position.z+(.02 if abs(offset)<width*.46 else 0))
                         for offset in (width/2,width/2-.125,-width/2+.125,-width/2)])
    for a,b in zip(sections,sections[1:]):
        for i,key in enumerate(('edge','paving','edge')):
            mesh.face((a[i],a[i+1],b[i+1],b[i]),key)


def terrain_bvh(scene):
    for obj in scene.objects:
        if obj.get('source_object') in SURFACE_NAMES:
            coords=[obj.matrix_world @ vertex.co for vertex in obj.data.vertices]
            return BVHTree.FromPolygons(coords,[tuple(poly.vertices) for poly in obj.data.polygons])
    return None


class Slope:
    def __init__(self, stations, grid, boundary, base):
        self.segments=[]
        # The terrain interpolant uses coarser samples than the road so its
        # contour changes read as slopes, without following every paving seam.
        coarse=stations[::3]
        if coarse[-1]!=stations[-1]:
            coarse.append(stations[-1])
        for a,b in zip(coarse,coarse[1:]):
            dx,dy=b.x-a.x,b.y-a.y
            self.segments.append((a.x,a.y,a.z,dx,dy,b.z-a.z,1/(dx*dx+dy*dy)))
        self.grid=grid
        self.boundary=[tuple(p) for p in boundary]
        if self.boundary[-1]!=self.boundary[0]:
            self.boundary.append(self.boundary[0])
        self.base=base
        # Only the northbound side of the bend belongs to the canteen slope.
        self.uphill=[p for p in stations if p.x < -336 and 193 < p.y < 308]
        self.uphill_north=[p.y for p in self.uphill]

    def nearest(self,x,y):
        best,dz,cx,cy=float('inf'),0.0,0.0,0.0
        for ax,ay,az,dx,dy,dheight,inverse in self.segments:
            t=max(0.0,min(1.0,((x-ax)*dx+(y-ay)*dy)*inverse))
            footx,footy=ax+dx*t,ay+dy*t
            distance=(x-footx)**2+(y-footy)**2
            if distance<best:
                best,dz,cx,cy=distance,az+dheight*t,footx,footy
        return best**.5,dz,cx,cy

    def before(self,x,y):
        if self.base is None:
            return LOW_GROUND
        location,*_=self.base.ray_cast(Vector((x,y,70)),Vector((0,0,-1)),95)
        return max(LOW_GROUND,location.z) if location is not None else LOW_GROUND

    def west_slope(self,x,y):
        if not (207 < y < 317):
            return None
        i=min(len(self.uphill)-2,bisect_right(self.uphill_north,y)-1)
        a,b=self.uphill[i:i+2]
        cross=a.lerp(b,min(1,(y-a.y)/(b.y-a.y)))
        if x>=cross.x-2.4:
            return None
        edges=[ax+(bx-ax)*(y-ay)/(by-ay) for (ax,ay),(bx,by) in zip(self.boundary,self.boundary[1:])
               if (ay>y)!=(by>y)]
        west=max(edge for edge in edges if edge<x)
        foot=max(west,cross.x-57)
        spread=cross.x-2.4-foot
        if x<=foot or spread<=0:
            return None
        inward=smooth((x-foot)/spread)
        height=LOW_GROUND+(cross.z-.10-LOW_GROUND)*inward
        # Carry the floor beneath the old building, then spread its southern
        # slope downhill across the space between the surveyed boundary and path.
        foundation=(smooth((x+407.0)/16.9)*smooth((-353.75-x)/4.5)*smooth((y-263.0)/21.7))
        height+=(31.795-height)*foundation
        influence=smooth((y-207.0)/14.0)*smooth((317.0-y)/8.0)
        return height,influence

    def ground(self,x,y):
        distance,grade,cx,cy=self.nearest(x,y)
        if not ring_contains(self.boundary,x,y):
            return None
        # Keep the arts hall platform and the strips below the high canteen's
        # existing masonry intact, except for the new path's exact shoulder.
        protection=1.0
        if x>-307 and 201<y<249:
            protection*=smooth((-303.2-x)/4.0)
        if y>309.9:
            protection*=smooth((318.2-y)/8.3)
        if distance<3.25 and y<312.7:
            protection=1.0
        weight=protection*(1-smooth((distance-2.6)/21.9))
        west=self.west_slope(x,y)
        if west is not None:
            west_grade,west_weight=west
            west_weight*=smooth((distance-2.55)/6.75)
        else:
            west_grade,west_weight=0,0
        weight=max(weight,west_weight)
        if weight<.006:
            return None
        old=self.before(x,y)
        contour=0
        if distance>3.4:
            raw=self.grid.atlas_elevation(Vector((x,y)))
            local=self.grid.atlas_elevation(Vector((cx,cy)))
            contour=max(-1.4,min(1.4,.42*(raw-local)))*smooth((distance-3.4)/8.0)
        target=max(LOW_GROUND,grade-.10-max(0,distance-2.35)*.193+contour)
        if 284.8<y<306.8 and -390.1<x<-353.8 and distance>3.25:
            target=max(target,31.795)
        if west_weight>0:
            target+=(west_grade-target)*west_weight
        if distance<3.2:
            target=min(target,grade-.099)
        return old+(target-old)*weight,weight


def reshape_old_surface(scene,slope):
    for obj in scene.objects:
        if obj.get('source_object') not in SURFACE_NAMES:
            continue
        world=obj.matrix_world
        inverse=world.inverted()
        for vertex in obj.data.vertices:
            p=world @ vertex.co
            if not (-430 < p.x < -282 and 233 < p.y < 318.2):
                continue
            updated=slope.ground(p.x,p.y)
            if updated is not None:
                elevation,weight=updated
                p.z=min(p.z,elevation-.135*smooth(weight*3.0))
                vertex.co=inverse @ p
        obj.data.update()


def build_ground(mesh,slope):
    step=1.4
    east=sorted(set(range(-430,-279,2)) | {-354.6,-350.9,-307.0,-303.2})
    north=sorted(set(range(166,320,2)) | {184.0,232.9,233.0,284.8,306.8,309.9,312.7,318.2})
    # Add stations between grid rows where the paved road could cross a tile
    # diagonally. This keeps natural terrain below the pavers at the bend.
    east=sorted(set(east) | {round(-430+i*step,2) for i in range(108)})
    north=sorted(set(north) | {round(166+i*step,2) for i in range(110)})
    rows=[]
    for y in north:
        row=[]
        for x in east:
            result=slope.ground(x,y)
            z,weight=result if result is not None else (slope.before(x,y)-.035,0)
            row.append((Vector((x,y,z)),weight))
        rows.append(row)
    for first,last in zip(rows,rows[1:]):
        for i,(a,wa) in enumerate(first[:-1]):
            b,wb=first[i+1]
            c,wc=last[i+1]
            d,wd=last[i]
            for (p,q,r),weight in (((a,b,c),max(wa,wb,wc)),((a,c,d),max(wa,wc,wd))):
                if weight==0 or not all(ring_contains(slope.boundary,n.x,n.y) for n in (p,q,r)):
                    continue
                up=(q-p).cross(r-p).normalized().z
                key='soil' if up<.74 else 'scrub' if up<.9 else 'ground'
                mesh.face((p,q,r),key)


def make_materials():
    palette={}
    for key,(label,color,roughness) in MATERIALS.items():
        material=bpy.data.materials.new(label)
        material.diffuse_color=(*color,1)
        material.use_nodes=True
        shader=material.node_tree.nodes.get('Principled BSDF')
        shader.inputs['Base Color'].default_value=(*color,1)
        shader.inputs['Roughness'].default_value=roughness
        palette[key]=material
    return palette


def xyz(position):
    return [round(value,3) for value in (position[0],position[2],-position[1])]


def build_arts_canteen_slope(visible_scene,collision_scene,map_path,projected,geometry):
    """Add a continuous uphill path and trim its local grade into the hillside."""
    map_path=Path(map_path)
    shapes=get_shapes(map_path,projected)
    station=adjusted_route(shapes)
    measured=upper_tools()
    grid=measured.HeightGrid(map_path.parent.parent/'地形'/'XYZ.csv',projected.inverted())
    slope=Slope(station,grid,shapes[BOUNDARY],terrain_bvh(collision_scene))
    if slope.base is None:
        raise ValueError('Build the third canteen upper terrain before its arts hall approach')

    ground,road=geometry.Mesh(),geometry.Mesh()
    build_ground(ground,slope)
    path_mesh(road,station,ROAD_WIDTH)
    palette=make_materials()
    for scene,collision in ((visible_scene,False),(collision_scene,True)):
        reshape_old_surface(scene,slope)
        land=ground.object(scene,'16–14 文科楼至第三饭堂 · 渐进山坡',None if collision else palette)
        paving=road.object(scene,'16–14 文科楼至第三饭堂 · 弯坡步道',None if collision else palette)
        measured.join_surface(land,smooth=not collision)
        measured.join_surface(paving,smooth=False)
        for obj in (land,paving):
            obj['source_collection']=measured.COLLECTION
            obj['layout_source']='第31版地图道路628947537、628947538及随附XYZ格网，接文科楼现有地面和第三饭堂入口'

    samples=[(b-a).to_2d().length for a,b in zip(station,station[1:])]
    route=station[::6]
    if route[-1]!=station[-1]:
        route.append(station[-1])
    return {
        'source_paths':[LOWER_PATH,UPPER_PATH],
        'route':[xyz(p) for p in route],
        'width_m':ROAD_WIDTH,
        'run_m':round(sum(samples),2),
        'rise_m':round(station[-1].z-station[0].z,2),
        'max_grade_percent':round(100*max((b.z-a.z)/run for a,b,run in zip(station,station[1:],samples)),1),
        'approach_origin':xyz(station[0]),
        'door':xyz(station[-1]),
    }
