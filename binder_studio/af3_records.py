"""Read saved AF3 lifecycle receipts without contacting a cloud service."""

from pathlib import Path
import time

from .af3 import read


def records(workspace, campaign_id):
    rows = []
    for path in sorted((Path(workspace) / "af3").glob("*/plan.json")):
        plan = read(path)
        if plan["campaign_id"] != campaign_id:
            continue
        folder = path.parent
        saved = lambda name: read(folder / name) if (folder / name).exists() else None
        launch, guard, closed = [
            saved(name) for name in ("launch.json", "guard.json", "closed.json")
        ]
        error, result = saved("execution-error.json"), saved("result.json")
        if result:
            # Full confidence matrices remain in the downloadable artifact.
            summary = result.get("reported_confidence", {}).get("summary", {})
            result["reported_confidence"] = {
                k: v for k, v in summary.items() if k != "chain_ids"
            }
        status = "Prepared; not launched"
        if launch:
            status = "Deploying AF3"
        if (folder / "predict-request.json").exists():
            status = "Prediction submitted"
        if (folder / "stop-requested.json").exists():
            status = "Verifying shutdown"
        if closed:
            status = "Shutdown verified · " + (
                ("reference pose recovered" if result["criterion"]["passed"] else "reference pose not recovered")
                if result
                else "execution failed"
                if error
                else "result awaiting assessment"
            )
        auth = read(folder / "authorization.json")
        rows.append(
            dict(
                id=plan["session_id"],
                status=status,
                active=bool(launch and not closed),
                shutdown_at=launch["shutdown_at"] if launch else None,
                started_at=launch["started_at"] if launch else None,
                guard_age_seconds=round(time.time() - guard["time"])
                if guard and not closed
                else None,
                reserved_usd=launch["reserved_usd"] if launch else 0,
                prior_reserved_usd=auth["prior_reserved_usd"],
                total_cap_usd=auth["campaign_total_cap_usd"],
                closed=closed,
                error=error,
                result=result,
                comparison_available=(folder / "protein-comparison.png").is_file(),
                interpretation=plan["interpretation"],
            )
        )
    return rows


def artifact(workspace, identifier, name):
    if name not in {"request.json", "result.json", "predicted.cif", "closed.json", "protein-comparison.png", "protein-comparison.pdf"}:
        raise ValueError("Unknown AF3 artifact.")
    for path in (Path(workspace) / "af3").glob("*/plan.json"):
        if read(path)["session_id"] == identifier:
            target = path.parent / name
            if target.is_file():
                return target
    raise ValueError("AF3 artifact is not available.")
