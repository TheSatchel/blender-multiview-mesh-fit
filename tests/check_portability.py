"""Blender regression check: same semantic ID, different indices, rotated and scaled object."""
import sys
import tempfile
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import mesh_fit as engine


def exercise(folder, order, direct):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.file_preview_type = "NONE"
    scene = bpy.context.scene
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 640, 360, 100
    vertices = np.array([[-.6,-.4,-.4],[.7,-.4,-.4],[0,.6,-.4],[.12,-.1,.85]])
    mesh = bpy.data.meshes.new("Different topology")
    faces = [[0,2,1],[0,1,3],[1,2,3],[2,0,3]]
    remap = np.argsort(order)
    mesh.from_pydata(vertices[order].tolist(), [], [remap[f].tolist() for f in faces])
    mesh.update()
    obj = bpy.data.objects.new("Gauge", mesh)
    scene.collection.objects.link(obj)
    obj.scale = (1.2,.7,1.1)
    obj.rotation_euler = (.13,.2,-.15)
    obj.location = (.2,.1,.3)
    idx = int(remap[3])
    obj.vertex_groups.new(name="tip_socket").add([idx],1.,"REPLACE")
    for name, pos in [("North",(.4,-5,1.2)),("East",(2.4,-4,1.8))]:
        data = bpy.data.cameras.new(name); data.type = "ORTHO"; data.ortho_scale = 4
        cam = bpy.data.objects.new(name, data); scene.collection.objects.link(cam); cam.location = pos
        cam.rotation_euler = (-Vector(pos)).to_track_quat("-Z","Y").to_euler()
    bpy.context.view_layer.update()
    def uv(name):
        pos = world_to_camera_view(scene, scene.objects[name], obj.matrix_world @ mesh.vertices[idx].co)
        return [pos.x*640-.5,(1-pos.y)*360-.5]
    folder.mkdir()
    engine.write(folder/"common.json",{"bindings":{"tip":{"group":"tip_socket"}}})
    u,v = uv("North")
    case = {"mesh":"Gauge","binding_profile":"common.json","views":{"view-A":{"camera":"North","landmarks":{"tip":[u+4,v]}}},
            "holdout_max_regression_px":.3}
    if direct:
        case["bindings"] = {"tip":{"vertex":idx}}
    engine.write(folder/"fit.json",case)
    engine.write(folder/"held.json",{"views":{"view-B":{"camera":"East","landmarks":{"tip":uv("East")}}}})
    engine.fit(folder/"fit.json",folder/"run")
    result = engine.read(folder/"run/fit-results.json")
    a,b = [result[k]["view-A"]["landmarks"]["tip"] for k in ("initial","candidate")]
    assert a["visible"] and b["visible"] and abs(a["error_px"]-4)<.001
    assert b["error_px"]<1.2 and abs(b["delta"][1])<.001
    engine.evaluate(folder/"run",folder/"held.json")
    assert engine.read(folder/"run/holdout-results.json")["verdict"]=="rejected"
    engine.write(folder/"duplicate.json",{"views":case["views"]})
    try:
        engine.evaluate(folder/"run",folder/"duplicate.json")
    except ValueError as e:
        assert "duplicates" in str(e)
    else:
        raise AssertionError("A fit camera was accepted for holdout")
    return b["error_px"]


with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)
    a = exercise(p/"group",np.array([0,1,2,3]),False)
    b = exercise(p/"index",np.array([3,2,0,1]),True)
    assert abs(a-b)<.001
    print(f"Reordered mesh and both binding modes: 4 px -> {a:.3f} / {b:.3f} px")
