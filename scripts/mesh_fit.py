"""One orthographic multiview mesh update, or an independent frozen-pair evaluation."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    def encode(value):
        if isinstance(value, np.ndarray):
            return value.tolist()
        if isinstance(value, np.generic):
            return value.item()
        raise TypeError(type(value).__name__)
    path.write_text(json.dumps(data, default=encode, indent=2, allow_nan=False) + "\n")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def image_size(scene):
    render = scene.render
    return (max(1, render.resolution_x * render.resolution_percentage // 100),
            max(1, render.resolution_y * render.resolution_percentage // 100))


def projection(scene, cam):
    if cam.type != "CAMERA" or cam.data.type != "ORTHO":
        raise ValueError(f"{cam.name}: an orthographic camera is required")
    render = scene.render
    if render.use_border:
        raise ValueError("Use full-frame camera images without a render border")
    width, height = image_size(scene)
    def uv(p):
        v = world_to_camera_view(scene, cam, Vector(p))
        return np.array([v.x * width - .5, (1 - v.y) * height - .5])
    # Sample around the mesh/camera working volume to avoid cancellation at a distant origin.
    origin = np.array(cam.matrix_world.translation)
    offset = uv(origin)
    step = cam.data.ortho_scale
    jac = np.column_stack([(uv(origin + axis * step) - offset) / step for axis in np.eye(3)])
    return jac, offset - jac @ origin


def nearest(source, curve):
    """Closest positions on continuous segments of curve, one per source sample."""
    edges = np.diff(curve, axis=0)
    dr = source[:, None] - curve[:-1]
    t = np.clip(np.sum(dr * edges, axis=2) / np.maximum(np.sum(edges**2, axis=1), 1e-15), 0, 1)
    delta = t[:, :, None] * edges - dr
    row = np.arange(len(source))
    seg = np.argmin(np.sum(delta**2, axis=2), axis=1)
    return delta[row, seg], seg, t[row, seg]


def sample_arc(points, count=32):
    if points.ndim != 2 or points.shape[1] != 2 or len(points) < 2 or not np.isfinite(points).all():
        raise ValueError("A contour needs at least two finite pixel pairs")
    arc = np.r_[0, np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))]
    if np.any(np.diff(arc) <= 0):
        raise ValueError("Remove repeated consecutive contour samples")
    return np.column_stack([np.interp(np.linspace(0, arc[-1], count), arc, col) for col in points.T])


def outline(vertices, edges, uv, ref, side):
    fixed, extreme = {"left": (1, np.argmin), "right": (1, np.argmax),
                      "top": (0, np.argmin), "bottom": (0, np.argmax)}[side]
    free = 1 - fixed
    u0, u1 = uv[edges[:, 0], fixed], uv[edges[:, 1], fixed]
    anchors = []
    if np.ptp(ref[:, fixed]) <= 1e-6:
        raise ValueError("Contour must span scanlines along its selected edge")
    for t in np.linspace(ref[:, fixed].min(), ref[:, fixed].max(), len(ref)):
        valid = (np.minimum(u0, u1) <= t) & (t <= np.maximum(u0, u1)) & (np.abs(u1-u0) > 1e-9)
        if not np.any(valid):
            raise ValueError("Contour scanline misses mesh; select a shorter visible arc or improve initialization")
        segment = edges[valid]
        f = (t-u0[valid]) / (u1[valid]-u0[valid])
        crossing = (1-f) * uv[segment[:, 0], free] + f * uv[segment[:, 1], free]
        i = extreme(crossing)
        anchors.append((1-f[i]) * vertices[segment[i, 0]] + f[i] * vertices[segment[i, 1]])
    return np.array(anchors)


def mesh_data(case):
    obj = bpy.context.scene.objects[case["mesh"]]
    if obj.type != "MESH" or obj.data.shape_keys or any(m.show_render or m.show_viewport for m in obj.modifiers):
        raise ValueError("Select a static base mesh; bake modifiers and shape keys on a copy first")
    if obj.data.users != 1 or obj.library or obj.data.library:
        raise ValueError("Make the target mesh local and single-user first")
    vertices = np.array([list(obj.matrix_world @ v.co) for v in obj.data.vertices])
    span = np.linalg.norm(np.ptp(vertices, axis=0))
    if not np.isfinite(span) or span <= 1e-10 or not obj.data.polygons:
        raise ValueError("Mesh requires a finite nonzero span and surface faces")
    edges = np.array([e.vertices[:] for e in obj.data.edges])
    return obj, vertices, edges, span


def vertex_id(obj, spec):
    if set(spec) == {"vertex"}:
        i = spec["vertex"]
        if type(i) is int and 0 <= i < len(obj.data.vertices):
            return i
    if set(spec) == {"group"}:
        group = obj.vertex_groups.get(spec["group"])
        if group:
            ids = [v.index for v in obj.data.vertices if any(g.group == group.index and g.weight > 0 for g in v.groups)]
            if len(ids) == 1:
                return ids[0]
    raise ValueError(f"Landmark must bind to one vertex index or one single-vertex group: {spec}")


def measure(case, views):
    obj, pts, edges, span = mesh_data(case)
    tree = BVHTree.FromPolygons(pts.tolist(), [f.vertices[:] for f in obj.data.polygons])
    result, constraints = {}, []
    for name, view in views.items():
        scene = bpy.context.scene
        cam = scene.objects[view["camera"]]
        jac, offset = projection(scene, cam)
        uv = pts @ jac.T + offset
        toward = cam.matrix_world.to_quaternion() @ Vector((0, 0, 1))
        entries = {"landmarks": {}, "contours": {}}
        result[name] = entries
        for label, target in view.get("landmarks", {}).items():
            idx = vertex_id(obj, case.get("bindings", {})[label])
            target = np.asarray(target, dtype=float)
            if target.shape != (2,) or not np.isfinite(target).all():
                raise ValueError(f"{name}/{label}: expected a finite pixel pair")
            pos = Vector(pts[idx])
            hit = tree.ray_cast(pos + toward * span * 1e-5, toward)[0]
            depth = -(cam.matrix_world.inverted() @ pos).z
            w, h = image_size(scene)
            u, v = uv[idx]
            visible = (hit is None and cam.data.clip_start <= depth <= cam.data.clip_end
                       and -.5 <= u < w-.5 and -.5 <= v < h-.5)
            delta = target - uv[idx]
            entries["landmarks"][label] = dict(predicted=uv[idx], target=target, delta=delta,
                                                 error_px=np.linalg.norm(delta), visible=visible)
            if visible:
                constraints.append((pts[idx], jac, delta, 1.))
        for label, arc in view.get("contours", {}).items():
            target = sample_arc(np.asarray(arc["points"], dtype=float))
            anchors = outline(pts, edges, uv, target, arc["edge"])
            observed = anchors @ jac.T + offset
            forward, _, _ = nearest(observed, target)
            reverse, i, t = nearest(target, observed)
            pair = anchors[i] * (1-t[:, None]) + anchors[i+1] * t[:, None]
            dist = [np.linalg.norm(d, axis=1).mean() for d in (forward, reverse)]
            entries["contours"][label] = dict(model_to_target_px=dist[0], target_to_model_px=dist[1],
                                              error_px=np.mean(dist), predicted=observed, target=target)
            for locations, residuals in ((anchors, forward), (pair, -reverse)):
                for p, d in zip(locations[::4], residuals[::4]):
                    constraints.append((p, jac, d, .5))
    return result, constraints


def deform(points, obs, span, settings):
    if not obs:
        raise ValueError("No visible fit observations")
    # Build a bounded set of centres by farthest-point sampling, independent of names and topology.
    anchors = np.array([p for p, _, _, _ in obs])
    centres = [anchors[0]]
    distances = np.sum((anchors-anchors[0])**2, axis=1)
    while len(centres) < 96 and distances.max() > (span * .01)**2:
        p = anchors[distances.argmax()]
        centres.append(p)
        distances = np.minimum(distances, np.sum((anchors-p)**2, axis=1))
    centres = np.array(centres)
    radius = settings["radius_fraction"] * span
    def basis(p):
        return np.exp(-.5 * np.sum(((p[:, None]-centres)/radius)**2, axis=2))
    # Unknown coefficients are XYZ fractions of the mesh bounding-box diagonal.
    rows, rhs = [], []
    for k, (_, jac, delta, weight) in zip(basis(anchors), obs):
        rows.append((k[None, :, None] * jac[:, None, :] * span * weight).reshape(2, -1))
        rhs.extend(delta * weight)
    matrix = np.vstack(rows)
    # Scale ridge strength to a typical projected mesh span (in pixels).
    scale_px = np.median([np.linalg.norm(jac[0]) * span for _, jac, _, _ in obs])
    regularizer = settings["ridge"] * scale_px**2
    coeff = np.linalg.solve(matrix.T @ matrix + regularizer * np.eye(matrix.shape[1]),
                            matrix.T @ rhs).reshape(-1, 3)
    disp = np.vstack([basis(points[i:i+1024]) @ coeff for i in range(0, len(points), 1024)])
    disp *= span * settings["gain"]
    lengths = np.linalg.norm(disp, axis=1)
    return disp * np.minimum(1, settings["max_step_fraction"] * span / np.maximum(lengths, 1e-20))[:, None]


def camera_signature(cam):
    jac, offset = projection(bpy.context.scene, cam)
    return np.column_stack((jac, offset))


def fit(case_path, out):
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError("Choose a new or empty run directory")
    case = read(case_path)
    profile_path = case.pop("binding_profile", None)
    if profile_path is not None:
        profile = read(case_path.parent / profile_path)
        case["bindings"] = {**profile["bindings"], **case.get("bindings", {})}
    threshold = case["holdout_max_regression_px"]
    if not np.isfinite(threshold) or threshold < 0:
        raise ValueError("Invalid holdout threshold")
    cfg = {"gain": .75, "radius_fraction": .2, "max_step_fraction": .025, "ridge": .002}
    supplied = case.get("settings", {})
    if set(supplied) - set(cfg):
        raise ValueError("Unknown solver setting")
    cfg.update(supplied)
    if not all(np.isfinite(v) and v > 0 for v in cfg.values()) or cfg["gain"] > 1:
        raise ValueError("Settings must be finite and positive; gain must be <= 1")
    before, obs = measure(case, case["views"])
    obj, pts, _, span = mesh_data(case)
    delta = deform(pts, obs, span, cfg)
    out.mkdir(parents=True, exist_ok=True)
    def save(filename):
        bpy.ops.wm.save_as_mainfile(filepath=str(out/filename), copy=True)
    save("initial.blend")
    local = obj.matrix_world.inverted()
    for v, p in zip(obj.data.vertices, pts+delta):
        v.co = local @ Vector(p)
    obj.data.update()
    bpy.context.view_layer.update()
    save("candidate.blend")
    after, _ = measure(case, case["views"])
    write(out/"fit-results.json", {"initial": before, "candidate": after, "max_step_world": np.linalg.norm(delta, axis=1).max()})
    write(out/"fit-case.json", case)
    write(out/"freeze.json", {"files": {k: digest(out/k) for k in ("initial.blend", "candidate.blend", "fit-case.json")},
          "solver_sha256": digest(Path(__file__)), "fit_cameras": [v["camera"] for v in case["views"].values()]})
    print("Frozen candidate:", out/"candidate.blend")


def evaluate(out, holdout):
    lock = read(out/"freeze.json")
    for name, expected in lock["files"].items():
        if digest(out/name) != expected:
            raise ValueError(f"Frozen file changed: {name}")
    if digest(Path(__file__)) != lock["solver_sha256"]:
        raise ValueError("Solver changed since freeze")
    case = read(out/"fit-case.json")
    test = read(holdout)
    measurements = []
    for filename in ("initial.blend", "candidate.blend"):
        bpy.ops.wm.open_mainfile(filepath=str(out/filename), load_ui=False, use_scripts=False)
        objs = bpy.context.scene.objects
        trained = [camera_signature(objs[k]) for k in lock["fit_cameras"]]
        for v in test["views"].values():
            if any(np.allclose(camera_signature(objs[v["camera"]]), m, rtol=1e-5, atol=1e-4) for m in trained):
                raise ValueError("Holdout camera duplicates a fit projection")
        metrics, _ = measure(case, test["views"])
        measurements.append(metrics)
    threshold = case["holdout_max_regression_px"]
    if not np.isfinite(threshold) or threshold < 0:
        raise ValueError("Invalid holdout threshold")
    paired, rejected, lost = {}, [], []
    a, b = measurements
    for view in a:
        for kind in a[view]:
            for key, old in a[view][kind].items():
                new = b[view][kind][key]
                name = f"{view}/{kind}/{key}"
                if old.get("visible", True) and not new.get("visible", True):
                    lost.append(name)
                if old.get("visible", True) and new.get("visible", True):
                    change = new["error_px"] - old["error_px"]
                    paired[name] = change
                    if change > threshold:
                        rejected.append(name)
    verdict = "rejected" if rejected else ("inconclusive" if not paired or lost else "passed")
    write(out/"holdout-results.json", {"initial": a, "candidate": b, "changes_px": paired, "lost_visibility": lost,
          "rejected": rejected, "verdict": verdict, "holdout_sha256": digest(holdout)})
    print("Holdout:", verdict, "| paired:", len(paired), "| regressions:", rejected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="phase", required=True)
    f = sub.add_parser("fit")
    f.add_argument("case", type=Path)
    f.add_argument("run", type=Path)
    e = sub.add_parser("evaluate")
    e.add_argument("run", type=Path)
    e.add_argument("holdout", type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    if args.phase == "fit":
        fit(args.case, args.run.resolve())
    else:
        evaluate(args.run.resolve(), args.holdout)
