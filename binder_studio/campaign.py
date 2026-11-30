"""One local checkpoint at a time, shared by every interface."""

import os
from datetime import datetime
from zoneinfo import ZoneInfo

import hashlib
import json
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from .evidence import EVALUATOR_VERSION, advice, digest, evaluate, validate_evidence
from .preparation import prepare_target
from .environment import require_writable


class Conflict(ValueError):
    """The screen changed since the user reviewed it."""


def validate(case, limits):
    def exact(obj, keys):
        return isinstance(obj, dict) and set(obj) == set(keys)

    def label(value):
        return isinstance(value, str) and 0 < len(value.strip()) <= 500

    if (
        not isinstance(case, dict)
        or not {"objective", "rounds"} <= set(case)
        or set(case)
        - {"objective", "rounds", "metadata", "assets", "evidence", "design_defaults"}
        or not isinstance(case["objective"], str)
        or not 1 <= len(case["objective"].strip()) <= 8000
    ):
        raise ValueError("Describe your objective in 1–8000 characters.")
    minimum = 0 if case.get("metadata", {}).get("workflow") == "new_target" else 1
    if (
        not isinstance(case["rounds"], list)
        or not minimum <= len(case["rounds"]) <= 100
    ):
        raise ValueError("Supply between 1 and 100 rounds.")
    for plan in case["rounds"]:
        if not exact(plan, ("label", "reason", "records")) or not all(
            label(plan[k]) for k in ("label", "reason")
        ):
            raise ValueError("Each round needs a label, reason and records.")
        records = plan["records"]
        if (
            not isinstance(records, list)
            or not 1 <= len(records) <= 100
            or not all(label(r) for r in records)
        ):
            raise ValueError("Supply between 1 and 100 named local records per round.")
        if len(set(records)) != len(records):
            raise ValueError("Record IDs within a round must be unique.")
    if not exact(limits, ("rounds", "requests", "seconds")):
        raise ValueError("Set the round, local evidence read and elapsed time limits.")
    for key, ceiling in (("rounds", 100), ("requests", 10000), ("seconds", 86400)):
        if type(limits[key]) is not int or not 1 <= limits[key] <= ceiling:
            raise ValueError(f"{key} must be a whole number between 1 and {ceiling}.")


class Campaigns:
    def __init__(self, path, clock=time.time):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS campaigns (id TEXT PRIMARY KEY, state TEXT NOT NULL)"
            )

            db.execute(
                "CREATE TABLE IF NOT EXISTS assets (sha256 TEXT PRIMARY KEY, content TEXT NOT NULL)"
            )

        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS campaign_labels (id TEXT PRIMARY KEY, number INTEGER UNIQUE NOT NULL, name TEXT NOT NULL, created_date TEXT NOT NULL, timezone TEXT NOT NULL)"
            )
            for key, raw in db.execute(
                "SELECT id, state FROM campaigns ORDER BY json_extract(state, '$.events[0].time'), rowid"
            ).fetchall():
                if not db.execute(
                    "SELECT 1 FROM campaign_labels WHERE id=?", (key,)
                ).fetchone():
                    self._new_label(db, json.loads(raw))

    def _new_label(self, db, state, name=None, timezone=None):
        timezone = timezone or os.environ.get("STUDIO_TIMEZONE", "UTC")
        zone = ZoneInfo(timezone)
        name = (
            name
            or state["case"].get("metadata", {}).get("title")
            or state["case"]["objective"][:80]
        )
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
            raise ValueError("Use a campaign name of 1–100 characters.")
        number = db.execute(
            "SELECT COALESCE(MAX(number), 0) + 1 FROM campaign_labels"
        ).fetchone()[0]
        date = (
            datetime.fromtimestamp(state["events"][0]["time"], zone).date().isoformat()
        )
        db.execute(
            "INSERT INTO campaign_labels VALUES (?,?,?,?,?)",
            (state["id"], number, name.strip(), date, timezone),
        )

    def _display(self, state):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT number,name,created_date,timezone FROM campaign_labels WHERE id=?",
                (state["id"],),
            ).fetchone()
        if row:
            state["display"] = dict(
                zip(("number", "name", "created_date", "timezone"), row)
            )
            state["display"]["label"] = f"{row[0]:03d} · {row[1]} · {row[2]}"
        return state

    def rename(self, key, version, name):
        require_writable(self.path.parent)
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
            raise ValueError("Use a campaign name of 1–100 characters.")
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT state FROM campaigns WHERE id=?", (key,)
            ).fetchone()
            if not row:
                raise ValueError("Unknown campaign.")
            state = json.loads(row[0])
            if state["version"] != version:
                raise Conflict("Campaign changed. Review it before renaming.")
            db.execute(
                "UPDATE campaign_labels SET name=? WHERE id=?", (name.strip(), key)
            )
            self._event(
                state,
                "Campaign renamed to "
                + name.strip()
                + ". Scientific inputs unchanged.",
            )
            db.execute(
                "UPDATE campaigns SET state=? WHERE id=?", (json.dumps(state), key)
            )
        return self.get(key)

    @contextmanager
    def _edit(self, key):
        require_writable(self.path.parent)
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT state FROM campaigns WHERE id=?", (key,)
            ).fetchone()
            if row is None:
                raise ValueError("Unknown campaign.")
            state = json.loads(row[0])
            yield state
            db.execute(
                "UPDATE campaigns SET state=? WHERE id=?", (json.dumps(state), key)
            )

    def _event(self, state, message):
        state["version"] += 1
        state["events"].append({"time": self.clock(), "message": message})

    def create(self, case, limits, assets=None, *, name=None, timezone=None):
        require_writable(self.path.parent)
        validate(case, limits)
        if name is not None and (
            not isinstance(name, str) or not 1 <= len(name.strip()) <= 100
        ):
            raise ValueError("Use a campaign name of 1–100 characters.")
        ZoneInfo(timezone or os.environ.get("STUDIO_TIMEZONE", "UTC"))
        assets = assets or {}
        validate_evidence(case, assets)
        state = dict(
            id=uuid4().hex,
            case=case,
            case_fingerprint=digest(case),
            evaluator_version=EVALUATOR_VERSION,
            evidence={},
            advice=None,
            limits=limits,
            version=0,
            status="review",
            mode="one",
            stage="reserve",
            deadline=None,
            requests=0,
            seen=[],
            completed=[],
            events=[],
            reason="Review the first proposed round.",
        )
        self._event(state, "Saved the case and limits. Awaiting a run decision.")
        with closing(sqlite3.connect(self.path)) as db, db:
            for key, content in assets.items():
                db.execute("INSERT OR IGNORE INTO assets VALUES (?,?)", (key, content))
            db.execute(
                "INSERT INTO campaigns VALUES (?,?)", (state["id"], json.dumps(state))
            )
            self._new_label(db, state, name, timezone)
        return self._display(state)

    def get(self, key):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT state FROM campaigns WHERE id=?", (key,)
            ).fetchone()
        if row is None:
            raise ValueError("Unknown campaign.")
        return self._display(json.loads(row[0]))

    def ids(self, running=False):
        query = "SELECT id FROM campaigns"
        if running:
            query += " WHERE json_extract(state, '$.status') = 'running'"
        with closing(sqlite3.connect(self.path)) as db:
            return [row[0] for row in db.execute(query + " ORDER BY rowid DESC")]

    def _stop(self, state, reason):
        state.update(status="stopped", reason=reason)
        self._event(state, reason)

    def command(self, key, version, action):
        with self._edit(key) as state:
            if state["version"] != version:
                raise Conflict("Progress changed. Review the latest checkpoint.")
            status = state["status"]
            if status == "stopped":
                raise ValueError("This campaign is closed.")
            if action == "finish":
                self._stop(state, "Finished by operator.")
            elif action == "pause" and status == "running":
                state.update(
                    status="review",
                    reason="Paused by operator. The next step is saved.",
                )
                self._event(state, state["reason"])
            elif action in ("one", "bounded") and status == "review":
                if not state["case"]["rounds"]:
                    raise ValueError("Import your target structure in Discover first.")
                if state["deadline"] is None:
                    state["deadline"] = self.clock() + state["limits"]["seconds"]
                if self.clock() >= state["deadline"]:
                    self._stop(state, "Elapsed time limit reached.")
                else:
                    state.update(
                        status="running",
                        mode=action,
                        reason="Executing the accepted local evidence steps.",
                    )
                    self._event(
                        state,
                        "Authorized one round."
                        if action == "one"
                        else "Authorized rounds within the frozen limits.",
                    )
            else:
                raise ValueError("That action is unavailable at this checkpoint.")
        return self._display(state)

    def _asset(self, fingerprint):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT content FROM assets WHERE sha256=?", (fingerprint,)
            ).fetchone()
        if row is None or hashlib.sha256(row[0].encode()).hexdigest() != fingerprint:
            raise ValueError("Saved source asset is missing or changed.")
        return row[0]

    def prepare(self, key, version, settings):
        with self._edit(key) as state:
            if state["version"] != version:
                raise Conflict("Progress changed. Review the latest campaign.")
            if state["status"] == "running":
                raise ValueError(
                    "Wait for the evidence round before preparing design inputs."
                )
            interface = next(
                (
                    r
                    for r in state.get("evidence", {}).values()
                    if r["operation"] in ("interface_contacts", "target_surface")
                ),
                None,
            )
            if interface is None:
                raise ValueError("Evaluate the reference contact patch first.")
            definition = next(
                d
                for d in state["case"]["evidence"].values()
                if d["operation"] in ("interface_contacts", "target_surface")
            )
            source = self._asset(definition["asset"])
            _, plan = prepare_target(source, settings, interface)
            plan["source_asset"] = definition["asset"]
            plans = state.setdefault("preparations", [])
            if not any(p["id"] == plan["id"] for p in plans):
                plans.append(plan)
                self._event(
                    state,
                    "Saved a target-only design draft. Live execution prerequisites remain visible.",
                )
        return self._display(state)

    def target_input(self, key, preparation_id):
        state = self.get(key)
        plan = next(
            (p for p in state.get("preparations", []) if p["id"] == preparation_id),
            None,
        )
        if plan is None:
            raise ValueError("Unknown design preparation.")
        interface = next(
            r
            for r in state["evidence"].values()
            if r["fingerprint"] == plan["interface_fingerprint"]
        )
        source = self._asset(plan["source_asset"])
        pdb, regenerated = prepare_target(source, plan["settings"], interface)
        if regenerated["target_sha256"] != plan["target_sha256"]:
            raise ValueError(
                "Target preparation changed. Inspect the saved method before exporting."
            )
        return pdb

    def pause_on_error(self, key, message):
        with self._edit(key) as state:
            if state["status"] == "running":
                state.update(status="review", reason=message)
                self._event(state, message)

    def step(self, key, *, expected_round=None):
        """Commit one local step. A restart resumes at the next committed step."""
        with self._edit(key) as state:
            if state["status"] != "running":
                return self._display(state)
            if self.clock() >= state["deadline"]:
                self._stop(state, "Elapsed time limit reached.")
                return self._display(state)
            if (
                state["case"].get("evidence")
                and state.get("evaluator_version") != EVALUATOR_VERSION
            ):
                raise ValueError(
                    "The evaluator changed. Create a new campaign to preserve the earlier method."
                )
            index = len(state["completed"])
            if expected_round is not None and index != expected_round:
                return self._display(state)
            plan = state["case"]["rounds"][index]
            fresh = [r for r in plan["records"] if r not in state["seen"]]
            if state["stage"] == "reserve":
                if not fresh:
                    self._stop(state, "No new evidence in the proposed round.")
                elif state["requests"] + len(fresh) > state["limits"]["requests"]:
                    self._stop(state, "Local evidence read limit would be exceeded.")
                else:
                    state["requests"] += len(fresh)
                    state["stage"] = "collect"
                    self._event(
                        state,
                        f"Round {index + 1}: reserved {len(fresh)} new local evidence reads.",
                    )
            else:
                with closing(sqlite3.connect(self.path)) as db:
                    assets = {}
                    for asset in state["case"].get("assets", []):
                        row = db.execute(
                            "SELECT content FROM assets WHERE sha256=?",
                            (asset["sha256"],),
                        ).fetchone()
                        if row is None:
                            raise ValueError("Saved evidence asset is missing.")
                        assets[asset["sha256"]] = row[0]
                    validate_evidence(state["case"], assets)
                evidence = state.setdefault("evidence", {})
                for record in fresh:
                    definition = state["case"].get("evidence", {}).get(record)
                    if definition:
                        evidence[record] = evaluate(definition, assets)
                # A late computation retains its reservation and stops before recording completion.
                if self.clock() >= state["deadline"]:
                    self._stop(state, "Elapsed time limit reached.")
                    return self._display(state)
                state["seen"].extend(fresh)
                reused = len(plan["records"]) - len(fresh)
                state["completed"].append(
                    dict(
                        label=plan["label"],
                        records=plan["records"],
                        new=len(fresh),
                        reused=reused,
                        parent_round=index or None,
                        evidence_fingerprints={
                            r: evidence[r]["fingerprint"]
                            for r in plan["records"]
                            if r in evidence
                        },
                    )
                )
                state["advice"] = advice(state)
                state["stage"] = "reserve"
                self._event(
                    state,
                    f"Round {index + 1}: saved {len(fresh)} new records and reused {reused}.",
                )
                if index + 1 >= state["limits"]["rounds"]:
                    self._stop(state, "Round limit reached.")
                elif index + 1 == len(state["case"]["rounds"]):
                    self._stop(state, "All proposed rounds completed.")
                elif state["mode"] == "one":
                    state.update(
                        status="review", reason="Review the proposed follow-up."
                    )
                    self._event(state, state["reason"])
        return self._display(state)
