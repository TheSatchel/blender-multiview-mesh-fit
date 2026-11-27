"""Generate a self-contained reference fixture with Blender; no external assets."""
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

out = Path(sys.argv[sys.argv.index("--")+1]).resolve()
if out.exists() and any(out.iterdir()):
    raise ValueError("Choose an empty demo directory")
out.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
s = bpy.context.scene
s.render.resolution_x, s.render.resolution_y, s.render.resolution_percentage = 560, 440, 100
rings = [(-1.1,.60),(-1.04,.68),(-.82,.70),(-.52,.73),(-.20,.82),(.10,.85),
         (.38,.81),(.58,.72),(.74,.51),(.84,.39),(.98,.39),(1.03,.44),(1.11,.44),(1.12,.35)]
n = 48
vertices = np.array([[r*math.cos(i*math.tau/n), .78*r*math.sin(i*math.tau/n), z] for z,r in rings for i in range(n)])
faces = [[j*n+i,j*n+(i+1)%n,(j+1)*n+(i+1)%n,(j+1)*n+i] for j in range(len(rings)-1) for i in range(n)]
faces += [list(reversed(range(n))),list(range((len(rings)-1)*n,len(rings)*n))]
mesh = bpy.data.meshes.new("Ring loft")
mesh.from_pydata(vertices.tolist(), [], faces)
mesh.update()
obj = bpy.data.objects.new("Vessel", mesh)
s.collection.objects.link(obj)
for f in mesh.polygons: f.use_smooth=True
ids = {"rim.near": 12*n+42, "shoulder.outer": 7*n+46, "base.near": n+42}
for name,i in ids.items():
    obj.vertex_groups.new(name=name).add([i], 1., "REPLACE")
for name,loc in [("Elevation",(.2,-5,.35)),("Across",(4.8,-.55,.15)),("Inspection",(2.7,-4,1.15))]:
    cam = bpy.data.cameras.new(name); cam.type = "ORTHO"; cam.ortho_scale = 3.45
    o = bpy.data.objects.new(name,cam); s.collection.objects.link(o); o.location = loc
    o.rotation_euler = (-Vector(loc)).to_track_quat("-Z","Y").to_euler()
s.camera = s.objects["Inspection"]
bpy.context.view_layer.objects.active = obj
obj.select_set(True)
for area in bpy.context.screen.areas:
    if area.type == "VIEW_3D":
        area.spaces.active.region_3d.view_perspective = "CAMERA"
        area.spaces.active.overlay.show_overlays = False
bpy.context.view_layer.update()
bpy.context.preferences.filepaths.file_preview_type = "NONE"
bpy.ops.wm.save_as_mainfile(filepath=str(out/"scene.blend"))
# Reference-only virtual shape, discarded after projecting. It never enters the saved scene.
target = vertices.copy()
for i,(x,y,z) in enumerate(vertices):
    falloff = math.exp(-((z-.64)/.52)**2)
    target[i] += [falloff*(.045+.06*x), -.044*falloff, .038*falloff]
edges = np.array([e.vertices[:] for e in mesh.edges])
def observations(camera):
    def project(p):
        q = world_to_camera_view(s,s.objects[camera],Vector(p))
        return [560*q.x-.5,440*(1-q.y)-.5]
    uv = np.array([project(p) for p in target])
    curves = {}
    for key,extreme in [("left",min),("right",max)]:
        samples = []
        for v in range(142,255,8):
            us = []
            for a,b in uv[edges]:
                if min(a[1],b[1]) <= v <= max(a[1],b[1]) and abs(b[1]-a[1])>1e-8:
                    us.append(a[0]+(v-a[1])/(b[1]-a[1])*(b[0]-a[0]))
            samples.append([round(float(extreme(us)),4),v])
        curves["wall."+key] = {"edge":key,"points":samples}
    return {"camera":camera, "landmarks":{k:uv[i].round(4).tolist() for k,i in ids.items()}, "contours":curves}
def save(name,data):
    (out/name).write_text(json.dumps(data, indent=2)+"\n")
save("fit.json", {"mesh":"Vessel","bindings":{k:{"group":k} for k in ids},
     "holdout_max_regression_px":2., "views":{"elevation":observations("Elevation"),"cross":observations("Across")}})
save("holdout.json", {"views":{"inspection":observations("Inspection")}})
