"""Expose the initial fit measurements to an agent and consume its JSON decision."""
import argparse
import sys
import tempfile
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mesh_fit as engine


def load_case(path):
    case = engine.read(path)
    profile = case.pop("binding_profile", None)
    if profile is not None:
        case["bindings"] = {**engine.read(path.parent / profile)["bindings"], **case.get("bindings", {})}
    return case


def inspect_case(case):
    metrics, _ = engine.measure(case, case["views"])
    mesh, _, _, span = engine.mesh_data(case)
    views = {}
    for name, items in metrics.items():
        cam = bpy.context.scene.objects[case["views"][name]["camera"]]
        jac, _ = engine.projection(bpy.context.scene, cam)
        views[name] = {
            "camera": cam.name,
            "bbox_diagonal_in_horizontal_pixel_units": float(np.linalg.norm(jac[0]) * span),
            "landmarks": items["landmarks"],
            "contours": {key: {k: v for k, v in arc.items() if k.endswith("_px")}
                         for key, arc in items["contours"].items()},
        }
    return {"mesh": mesh.name, "vertex_count": len(mesh.data.vertices), "fit_views": views,
            "holdout_max_regression_px": case["holdout_max_regression_px"]}


def apply_decision(case, path, out):
    plan = engine.read(path)
    required = {"observations", "decision", "unknowns", "settings"}
    if set(plan) != required:
        raise ValueError(f"Decision fields must be {sorted(required)}")
    for k in ("observations", "decision", "unknowns"):
        if not isinstance(plan[k], str) or not plan[k].strip():
            raise ValueError(f"Missing decision text: {k}")
    if not isinstance(plan["settings"], dict) or not plan["settings"]:
        raise ValueError("Supply at least one explicit solver setting")
    case["settings"] = {**case.get("settings", {}), **plan["settings"]}
    # This object becomes part of the hashed fit-case, alongside actual targets and settings.
    case["guidance"] = {"decision_file_sha256": engine.digest(path), **plan}
    with tempfile.TemporaryDirectory() as temp:
        effective = Path(temp) / "case.json"
        engine.write(effective, case)
        engine.fit(effective, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    inspect = modes.add_parser("inspect")
    inspect.add_argument("case", type=Path)
    inspect.add_argument("brief", type=Path)
    apply = modes.add_parser("apply")
    apply.add_argument("case", type=Path)
    apply.add_argument("decision", type=Path)
    apply.add_argument("run", type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    case = load_case(args.case)
    if args.action == "inspect":
        if args.brief.exists():
            raise FileExistsError(args.brief)
        engine.write(args.brief, inspect_case(case))
    else:
        apply_decision(case, args.decision, args.run.resolve())
