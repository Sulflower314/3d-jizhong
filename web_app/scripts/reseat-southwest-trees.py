"""Raise only the trees whose roots are covered by the new southwest terrain."""

from argparse import ArgumentParser
from importlib import import_module
from math import hypot
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree


TREES = {
    "Foliage_凤凰木_-3_2_0": (-432.19, 301.978, 154),
    "Foliage_南洋杉_-3_1_0": (-363.738, 257.868, 101),
    "Foliage_榕荫_-3_2_0": (-432.014, 325.605, 154),
    "Foliage_黄槐_-3_1_0": (-432.208, 290.052, 154),
}


def only_tree_nodes(doc):
    nodes = doc["nodes"]
    scene = doc["scenes"][doc["scene"]]
    groups={}
    reachable=set()

    def branch(index, path):
        node=nodes[index]
        label=node.get("extras",{}).get("source_object",node.get("name"))
        trail=path+(index,)
        if "mesh" in node and label in TREES:
            if label in groups:
                raise ValueError(f"More than one active mesh for tree batch {label}")
            groups[label]=index
            reachable.update(trail)
        for child in node.get("children",[]):
            branch(child,trail)
    for index in scene["nodes"]:
        branch(index,())

    if groups.keys() != TREES.keys():
        raise ValueError(f"Missing active batches: {sorted(TREES.keys()-groups.keys())}")
    positions={original:index for index,original in enumerate(sorted(reachable))}
    subset=doc.copy()
    subset["nodes"]=[]
    for index in positions:
        node=nodes[index].copy()
        if "children" in node:
            node["children"]=[positions[child] for child in node["children"] if child in positions]
        subset["nodes"].append(node)
    subset["scenes"]=[{"nodes":[positions[index] for index in scene["nodes"] if index in positions]}]
    subset["scene"]=0
    return subset,set(groups.values())


def tree_radii(mesh, x, y, expected):
    coordinates=[vertex.co for vertex in mesh.vertices]
    distance=[hypot(p.x-x,p.y-y) for p in coordinates]
    # The batch exporter has known per-species triangle counts. Choose a radius
    # which includes exactly one whole tree and does not divide any triangle.
    valid=[]
    for index in range(15,65):
        radius=index/10
        flags=[d<radius for d in distance]
        counts=[sum(flags[i] for i in p.vertices) for p in mesh.polygons]
        if counts.count(3)==expected and all(count in (0,3) for count in counts):
            valid.append((radius,flags))
    if not valid:
        raise ValueError(f"No complete tree disk {expected} triangles around {x,y}")
    radius,flags=valid[len(valid)//2]
    return radius,[i for i,selected in enumerate(flags) if selected]


def main():
    parser=ArgumentParser(description=__doc__)
    for key in ("foliage","terrain","output","scripts"):
        parser.add_argument(key,type=Path)
    args=parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    sys.path.insert(0,str(args.scripts))
    helpers=import_module("rotate-heritage-halls")
    graft=import_module("connect-heritage-gate").graft
    document,binary=helpers.read_glb(args.foliage.read_bytes())
    portion,indices=only_tree_nodes(document)

    bpy.context.window.scene=bpy.data.scenes.new("Southwest ground height")
    bpy.ops.import_scene.gltf(filepath=str(args.terrain))
    bpy.context.view_layer.update()
    slope_object,=(obj for obj in bpy.context.scene.objects if obj.type=="MESH")
    terrain=BVHTree.FromPolygons([slope_object.matrix_world @ p.co for p in slope_object.data.vertices],
                                 [tuple(face.vertices) for face in slope_object.data.polygons])
    with TemporaryDirectory(dir=args.output.parent) as folder:
        folder=Path(folder)
        input_path,output_path=folder/"trees.glb",folder/"updated.glb"
        input_path.write_bytes(helpers.write_glb(portion,binary))
        scene=bpy.data.scenes.new("Roots following southwest ground")
        bpy.context.window.scene=scene
        bpy.ops.import_scene.gltf(filepath=str(input_path))
        bpy.context.view_layer.update()
        for obj in tuple(scene.objects):
            if obj.type!="MESH":
                continue
            label=obj.get("source_object",obj.name)
            obj.data=obj.data.copy()
            obj.data.transform(obj.matrix_world)
            obj.parent=None
            obj.matrix_world=Matrix.Identity(4)
            x,y,n=TREES[label]
            radius, selected=tree_radii(obj.data,x,y,n)
            points=[obj.data.vertices[i].co for i in selected]
            old_z=min(point.z for point in points)
            position=terrain.ray_cast(Vector((x,y,100)),Vector((0,0,-1)),130)[0]
            if position is None or position.z<=old_z+.35:
                print("TREE_GROUNDED",label,round(old_z,3),round(position.z,3) if position else None,flush=True)
            else:
                delta=position.z-old_z-.025
                for point in points:
                    point.z+=delta
                obj.data.update()
                print("TREE_ROOT_RAISED",label,radius,n,round(old_z,3),round(position.z,3),round(delta,3),flush=True)
            obj.name=f"西南坡乔木 · {label}"
        for obj in tuple(scene.objects):
            if obj.type!="MESH":
                scene.collection.objects.unlink(obj)
        bpy.ops.export_scene.gltf(
            filepath=str(output_path),use_active_scene=True,export_extras=True,
            export_animations=False,export_draco_mesh_compression_enable=True,export_draco_position_quantization=18)
        # No other tree batch or visual layer is regenerated.
        for node in document["nodes"]:
            if "children" in node:
                node["children"]=[i for i in node["children"] if i not in indices]
        for scene in document["scenes"]:
            if "nodes" not in scene:
                continue
            scene["nodes"]=[i for i in scene["nodes"] if i not in indices]
        args.output.write_bytes(graft(helpers,helpers.write_glb(document,binary),output_path.read_bytes()))


if __name__=="__main__":
    main()
