"""Plot an already-scored AF3 session against its frozen reference; no cloud calls."""

import argparse
import hashlib
import json
from pathlib import Path


def main():
    import gemmi
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--title", required=True)
    args = parser.parse_args()
    folder = args.folder
    result = json.loads((folder / "result.json").read_text())
    native = gemmi.read_structure(str(folder / "reference.pdb"))[0]
    predicted = gemmi.read_structure(str(folder / "predicted.cif"))[0]
    ca = lambda c: [r.find_atom("CA", "*").pos for r in c]
    fit = gemmi.superpose_positions(ca(native["B"]), ca(predicted["B"]))
    predicted.transform_pos_and_adp(fit.transform)
    xyz = lambda c: np.array([[p.x, p.y, p.z] for p in ca(c)])
    traces = {
        "reference_target": xyz(native["B"]),
        "reference_binder": xyz(native["A"]),
        "predicted_target": xyz(predicted["B"]),
        "predicted_binder": xyz(predicted["A"]),
    }
    all_points = np.concatenate(list(traces.values()))
    center = (all_points.max(0) + all_points.min(0)) / 2
    radius = np.ptp(all_points, axis=0).max() / 2 + 4
    fig = plt.figure(figsize=(13, 6), facecolor="#faf9f3")
    for index, (label, target, binder) in enumerate([
        ("Deposited reference", "reference_target", "reference_binder"),
        ("Actual AF3 prediction", "predicted_target", "predicted_binder"),
    ]):
        ax = fig.add_subplot(1, 2, index + 1, projection="3d", facecolor="#faf9f3")
        for name, color, style in [(target, "#147769", "-"), (binder, "#b65d1f", "-")]:
            points = traces[name]
            gaps = np.where(np.linalg.norm(np.diff(points, axis=0), axis=1) > 4.5)[0] + 1
            for part in np.split(points, gaps):
                ax.plot(*part.T, color=color, lw=1.4, ls=style)
        if index:
            ax.plot(*traces["reference_binder"].T, color="#989d98", lw=1.3, ls="--")
        ax.set(xlim=(center[0]-radius, center[0]+radius),
               ylim=(center[1]-radius, center[1]+radius),
               zlim=(center[2]-radius, center[2]+radius))
        ax.set_box_aspect((1, 1, 1))
        ax.view_init(elev=20, azim=-55)
        ax.set_axis_off()
        ax.set_title(label, color="#24392e")
    m = result["measurements"]
    confidence = result["reported_confidence"]["summary"]
    fig.suptitle(args.title, fontsize=18, color="#24392e")
    fig.text(.5, .085, f"DockQ {m['dockq']:.3f} · ipTM {confidence['iptm']:.2f} · binder pose displacement {m['target_aligned_pose_rmsd_angstrom']:.1f} Å", ha="center", fontsize=13)
    fig.text(.5, .03, "Green: target · orange: binder · grey dashed: reference binder position\nSame scale and target alignment. C-alpha traces from saved coordinates; this is not a binding assay.", ha="center", fontsize=10)
    fig.subplots_adjust(top=.86, bottom=.16, wspace=.02)
    for extension in ("png", "pdf"):
        fig.savefig(folder / ("protein-comparison." + extension), dpi=160, facecolor=fig.get_facecolor())
    record = dict(title=args.title, target_alignment_rmsd_angstrom=fit.rmsd,
                  coordinate_sha256={name: hashlib.sha256((folder/name).read_bytes()).hexdigest() for name in ("reference.pdb", "predicted.cif")},
                  traces={k: v.tolist() for k, v in traces.items()}, measurements=m)
    (folder / "protein-comparison.json").write_text(json.dumps(record, indent=2) + "\n")
    print(folder / "protein-comparison.png")


if __name__ == "__main__":
    main()
