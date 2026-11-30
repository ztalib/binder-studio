"""Render saved, target-aligned protein traces as a PNG/PDF and provenance JSON."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from binder_studio.live import LiveRuns
from binder_studio.structures import candidate_view


def main():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument(
        "--selection",
        type=Path,
        required=True,
        help="JSON list of run_id, candidate_id, label",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    selection = json.loads(args.selection.read_text())
    if not 1 <= len(selection) <= 6:
        raise ValueError("Select one to six saved predictions.")
    runs = LiveRuns(args.workspace)
    views = [candidate_view(runs, r["run_id"], r["candidate_id"]) for r in selection]
    columns = min(2, len(views))
    rows = (len(views) + columns - 1) // columns
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
    fig = plt.figure(figsize=(7 * columns, 5.5 * rows), facecolor="#faf9f3")
    colors = {"target": "#147769", "binder": "#b65d1f", "comparison": "#989d98"}
    for index, (view, item) in enumerate(zip(views, selection)):
        ax = fig.add_subplot(
            rows, columns, index + 1, projection="3d", facecolor="#faf9f3"
        )
        points = np.array([r["xyz"] for t in view["traces"] for r in t["residues"]])
        center = (points.max(0) + points.min(0)) / 2
        radius = max(np.ptp(points, axis=0)) / 2 + 4
        for trace in view["traces"]:
            xyz = np.array([r["xyz"] for r in trace["residues"]])
            role = trace["role"]
            # Break unresolved gaps, matching the browser's C-alpha trace convention.
            split = np.where(np.linalg.norm(np.diff(xyz, axis=0), axis=1) > 4.5)[0] + 1
            for segment in np.split(xyz, split):
                ax.plot(
                    *segment.T,
                    color=colors[role],
                    lw=1.1 if role == "target" else 1.8,
                    alpha=0.65 if role in ("target", "comparison") else 1,
                    ls="--" if role == "comparison" else "-",
                )
            hs = np.array([r["xyz"] for r in trace["residues"] if r["hotspot"]])
            if len(hs):
                ax.scatter(*hs.T, c="#a52071", s=28, depthshade=False)
        ax.set(
            xlim=(center[0] - radius, center[0] + radius),
            ylim=(center[1] - radius, center[1] + radius),
            zlim=(center[2] - radius, center[2] + radius),
        )
        ax.set_box_aspect((1, 1, 1))
        ax.view_init(elev=15, azim=-55)
        ax.set_axis_off()
        m = view["measurements"]
        q = m.get("dockq", m.get("reference_pose_similarity_dockq"))
        extra = (
            f"WT-pose similarity {q:.3f}"
            if "reference_pose_similarity_dockq" in m
            else f"DockQ {q:.3f}"
            if q is not None
            else f"Hotspot contacts {len(m.get('hotspot_hits', []))} · pose displacement {m['target_aligned_pose_rmsd_angstrom']:.1f} Å"
        )
        ax.set_title(
            item["label"]
            + "\nipTM "
            + f"{view['confidence']['iptm']:.3f}"
            + " · "
            + extra,
            pad=0,
            color="#24392e",
        )
    fig.suptitle(
        "Saved predictions: correct-looking poses do not establish binding",
        fontsize=17,
        color="#24392e",
        y=0.98,
    )
    fig.text(
        0.5,
        0.025,
        "Green: target  •  Orange: predicted binder  •  Grey dashed: deposited / designed binder  •  Magenta: requested hotspots\nC-alpha traces from actual saved coordinates; each prediction aligned on its target. Panels are individually fitted, not a common distance scale.",
        ha="center",
        color="#344b40",
        fontsize=10,
    )
    fig.subplots_adjust(top=0.9, bottom=0.09, hspace=0.12, wspace=0.02)
    args.output.mkdir(parents=True, exist_ok=True)
    fig.savefig(
        args.output / "protein-comparison.png", dpi=160, facecolor=fig.get_facecolor()
    )
    fig.savefig(args.output / "protein-comparison.pdf", facecolor=fig.get_facecolor())
    (args.output / "protein-comparison.json").write_text(
        json.dumps({"selection": selection, "views": views}, indent=2)
    )
    print(str(args.output / "protein-comparison.png"))


if __name__ == "__main__":
    main()
