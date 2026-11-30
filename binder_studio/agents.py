"""Source-grounded discovery, recorded discussion and explicitly accepted actions."""

import copy
import fcntl
import json
import math
import os
from pathlib import Path
import time
from uuid import uuid4

from .evidence import digest
from .review import save
from .environment import default_profile, require_writable, is_demo

PROMPT_PATH = Path(__file__).with_name("agent_prompt.md")
SCHEMA = dict(
    type="object",
    additionalProperties=False,
    properties={
        "summary": {"type": "string"},
        "rationale": {"type": "string"},
        "action": {
            "type": "string",
            "enum": ["prepare_design", "run_design", "discuss", "finish", "manual_af3"],
        },
        "evidence_ids": {"type": "array", "items": {"type": "string"}},
        "hotspots": {"type": "array", "items": {"type": "string"}},
        **{
            k: {"type": "integer"}
            for k in [
                "seed",
                "backbones",
                "sequences",
                "binder_min_length",
                "binder_max_length",
            ]
        },
    },
)
SCHEMA["required"] = list(SCHEMA["properties"])


def model_payload(body):
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()


def call_model(body, timeout):
    import requests

    response = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={
            "Authorization": "Bearer " + os.environ["OPENAI_API_KEY"],
            "Content-Type": "application/json",
        },
        data=model_payload(body),
        timeout=timeout,
    )
    if response.status_code != 200:
        raise ValueError(
            f"Agent provider returned HTTP {response.status_code}; reservation retained. No automatic retry."
        )
    return response.json()


class Agents:
    def __init__(self, workspace, store, live, profile=None):
        self.root = Path(workspace) / "agents"
        self.root.mkdir(exist_ok=True)
        self.store, self.live = store, live
        self.profile = Path(profile or default_profile(workspace))

    def config(self):
        if not self.profile.is_file():
            raise ValueError(
                "Configure a model profile in Settings before calling an agent."
            )
        p = json.loads(self.profile.read_text())
        if (
            p["provider"] != "openai"
            or not isinstance(p["model"], str)
            or not p["model"].strip()
        ):
            raise ValueError("Configure an OpenAI model.")
        numeric = [
            "input_usd_per_million",
            "output_usd_per_million",
            "reservation_usd",
            "max_agent_cost_usd",
            "max_total_cost_usd",
        ]
        if any(
            type(p[k]) not in (int, float) or not math.isfinite(p[k]) or p[k] <= 0
            for k in numeric
        ):
            raise ValueError(
                "Model prices and allowances must be positive finite numbers."
            )
        if not (
            1 <= p["max_calls"] <= 20
            and 60 <= p["seconds"] <= 3600
            and 1 <= p["additional_compute_requests"] <= 6
            and 1 <= p["max_output_tokens"] <= 4000
            and 1000 <= p["max_context_bytes"] <= 64000
        ):
            raise ValueError("Agent profile exceeds supported limits.")
        bound = (
            p["max_context_bytes"] * p["input_usd_per_million"]
            + p["max_output_tokens"] * p["output_usd_per_million"]
        ) / 1e6
        if (
            p["reservation_usd"] < bound
            or p["max_agent_cost_usd"] > p["max_total_cost_usd"]
        ):
            raise ValueError(
                "Per-call reservation must cover the worst-case token charge."
            )
        return p

    def folding_protocol(self):
        from .folding import validate_protocol

        path = self.profile.with_name("folding.json")
        return (
            validate_protocol(json.loads(path.read_text())) if path.is_file() else None
        )

    def scientific_inputs(self, key, settings, spec):
        """Validate the exact proposed construct and saved reference assets without submitting."""
        from .case_spec import verify_target, readiness
        from .preparation import prepare_target

        campaign = self.store.get(key)
        interface = next(
            r
            for r in campaign["evidence"].values()
            if r["operation"] in ("interface_contacts", "target_surface")
        )
        definition = next(
            r
            for r in campaign["case"]["evidence"].values()
            if r["operation"] in ("interface_contacts", "target_surface")
        )
        target, _ = prepare_target(
            self.store._asset(definition["asset"]), settings, interface
        )
        spec = verify_target(spec, target)
        assets = {
            r["asset"]: self.store._asset(r["asset"])
            for r in spec["occlusion"].get("references", [])
        }
        missing = [
            b
            for b in readiness(spec, assets)["blockers"]
            if not b.startswith("Selection policy")
        ]
        if missing:
            raise ValueError(" ".join(missing))
        return assets

    def science_protocol(self, key, settings):
        """Match an explicitly configured case instrument; never default another target's biology."""
        from .case_spec import validate

        from .target_import import diagnostic_protocol

        diagnostic = (
            diagnostic_protocol(self.store, key, settings) if settings else None
        )
        if diagnostic:
            return diagnostic
        registry = self.profile.with_name("science-cases.json")
        if not registry.is_file() or not settings:
            return None
        for filename in json.loads(registry.read_text()):
            path = registry.parent / filename
            if not path.is_file():
                continue  # The application remains usable with examples removed.
            spec = validate(json.loads(path.read_text()))
            try:
                self.scientific_inputs(key, settings, spec)
            except (ValueError, StopIteration, KeyError):
                continue
            return spec
        return None

    def total_allowance(self, key):
        from .af3_records import records

        rows = records(self.root.parent, key)
        state = self.get(key)
        p = state.get("profile", self.config())
        return (
            max(
                [p["max_total_cost_usd"], state.get("campaign_total_cap_usd", 0)]
                + [r["total_cap_usd"] for r in rows]
            ),
            sum(r["reserved_usd"] for r in rows),
        )

    def path(self, key):
        self.store.get(key)  # Validate campaign identity before using it in a path.
        return self.root / (key + ".json")

    def get(self, key):
        path = self.path(key)
        return (
            json.loads(path.read_text())
            if path.exists()
            else {"campaign_id": key, "messages": []}
        )

    def review_limits(self, key):
        """Explain the existing guardrails without renewing or releasing anything."""
        state = self.get(key)
        try:
            configured = self.config()
        except ValueError as exc:
            return dict(
                available=False, message=str(exc), reasons=[str(exc)], can_enable=False
            )
        frozen = state.get("profile", configured)
        cost = 2 * configured["reservation_usd"]
        runs = self.live.list(key)
        science = runs[0]["reserved_usd"] if runs else 0
        total_cap, af3 = self.total_allowance(key)
        used = state.get("reserved_usd", 0)
        remaining = max(0, total_cap - science - af3 - used)
        calls = state.get("model_requests", 0)
        reasons = []
        if is_demo(self.root.parent):
            reasons.append(
                "Saved MBP demo is read-only; use a separate live workspace."
            )
        if remaining + 1e-9 < cost:
            reasons.append(
                f"Only ${remaining:.2f} is unreserved within the ${total_cap:.2f} cap; a proposal and audit need ${cost:.2f} available."
            )
        if time.time() >= state.get("deadline", float("inf")):
            reasons.append("The permission window has expired.")
        if calls + 2 > frozen["max_calls"]:
            reasons.append(
                f"The AI call allowance is used ({calls} of {frozen['max_calls']})."
            )
        if used + cost > frozen["max_agent_cost_usd"] + 1e-9:
            reasons.append("The AI review budget is fully reserved.")
        if not os.environ.get("OPENAI_API_KEY"):
            reasons.append("Configure the AI connection in Settings.")
        return dict(
            available=not reasons,
            message=reasons[0] if reasons else "AI review available.",
            reasons=reasons,
            per_review_usd=cost,
            total_cap_usd=total_cap,
            scientific_reserved_usd=science,
            af3_reserved_usd=af3,
            agent_reserved_usd=used,
            unreserved_usd=remaining,
            calls_used=calls,
            calls_limit=frozen["max_calls"],
            deadline=state.get("deadline"),
            can_enable=not is_demo(self.root.parent)
            and remaining + 1e-9 >= cost
            and not any(r["status"] in ("running", "blocked") for r in runs),
        )

    def view(self, key):
        state = self.get(key)
        decision = self.active_proposal(state)
        state["recommended_decision_id"] = (
            decision["id"] if decision and decision.get("mode") == "decision" else None
        )
        state["decision_current"] = bool(
            decision and self.proposal_is_current(key, decision)
        )
        state["decision_options"] = {}
        for action in ("run_design", "manual_af3", "prepare_wetlab"):
            entry = self.active_proposal(state, action)
            if entry and entry.get("mode") == "decision":
                state["decision_options"][action] = dict(
                    id=entry["id"], current=self.proposal_is_current(key, entry)
                )
        from .analysis import context_record, latest
        from .decisions import availability

        state["analysis"] = context_record(latest(self, key))
        state["action_availability"] = availability(self, key)
        state["review_limits"] = self.review_limits(key)
        from .review_data import round_summary, candidate_inspections, stage_report

        runs = self.live.list(key)
        state["rounds"] = round_summary(runs)
        state["candidate_inspections"] = candidate_inspections(self.live, runs)
        state["folding_protocol"] = self.folding_protocol()
        state["stage_reports"] = {
            row["key"]: stage_report(
                next(r for r in runs if r["id"] == row["run_id"]),
                int(row["key"].split(":")[-1]),
            )
            for row in state["rounds"]
        }
        proposal = self.active_proposal(state, "run_design")
        state["science_protocol"] = self.science_protocol(
            key, proposal.get("settings") if proposal else None
        )
        return state

    def context(self, key):
        campaign = self.store.get(key)
        runs = self.live.list(key)
        context = dict(
            objective=campaign["case"]["objective"],
            case=campaign["case"].get("metadata", {}),
            evidence=campaign.get("evidence", {}),
            design_defaults=campaign["case"].get("design_defaults"),
            metric_definitions={
                "dockq": "Geometric pose recovery against a known native complex; available only where measurements.dockq exists. Missing means unmeasured.",
                "binder_backbone_rmsd_angstrom": "Binder shape alignment alone. Low does not establish correct target docking.",
                "target_aligned_pose_rmsd_angstrom": "Binder displacement after aligning target; distinct from binder shape RMSD.",
                "iptm": "Provider model confidence, not a measured interaction, affinity or stability. Cause of confidence/geometry disagreement is unresolved.",
                "hotspot_hits": "Observed contacts to the declared target patch in this computed prediction.",
            },
            evidence_rules="Current runs supersede historical case descriptions. No new assay was performed. Do not infer unavailable metrics or causal explanations.",
            preparations=campaign.get("preparations", [])[-1:],
            runs=[],
            current_phase="Scientific design and review of saved runs; propose a bounded step toward the declared design criteria."
            if runs
            else "Review source evidence before design.",
        )
        settings = next(
            (r["settings"] for r in runs if r.get("kind") != "reference_control"),
            context["design_defaults"],
        )
        prospective = self.science_protocol(key, settings)
        if prospective:
            context["next_round_policy"] = {
                "fingerprint": digest(prospective),
                **{
                    k: prospective[k]
                    for k in ("version", "fold_screen", "site", "selection")
                    if k in prospective
                },
                "scope": "Prospective only; saved rounds keep their original decisions. Exploratory rules are not calibrated binding discrimination.",
            }
        context["case"].pop("outstanding", None)
        for r in runs[:6]:
            context["runs"].append(
                {
                    k: r.get(k)
                    for k in [
                        "id",
                        "parent_run_id",
                        "kind",
                        "status",
                        "reason",
                        "settings",
                        "policy",
                        "protocol",
                        "candidates",
                        "median_dockq",
                        "verdict",
                        "remote_requests",
                        "reserved_usd",
                        "science_spec",
                    ]
                }
            )
        for run in context["runs"]:
            run["candidates"] = [
                {
                    k: v
                    for k, v in c.items()
                    if k
                    not in (
                        "sequence",
                        "prediction_id",
                        "binding_metrics",
                        "unassessed",
                    )
                }
                for c in run.get("candidates", [])
            ]
            from .folding import summary

            for candidate in run["candidates"]:
                candidate["folding"] = summary(candidate.get("folding"))
        from .review_data import scientific_projection

        context["runs"] = scientific_projection(context["runs"])
        # Atom coordinates are inspectable in the UI; pass measurements and fingerprints to the agent.
        for e in context["evidence"].values():
            for k in [
                "atoms",
                "coordinates",
                "trace",
                "contacts",
                "chains",
                "residue_map",
            ]:
                e.pop(k, None)
        from .analysis import af3_evidence, context_record, latest

        context["af3"] = af3_evidence(self, key)
        context["analysis"] = scientific_projection(context_record(latest(self, key)))
        return context

    def fingerprint(self, key):
        return digest(self.context(key))

    @staticmethod
    def active_proposal(state, action=None):
        # An unsuccessful API/budget attempt is not a new scientific decision.
        decisions = [
            m for m in reversed(state["messages"]) if m.get("mode") == "decision"
        ]
        for message in decisions:
            result = message.get("answer", {}).get("action")
            if result == "blocked" and message["status"] == "blocked":
                if action is None or message.get("preferred", "auto") in (
                    "auto",
                    action,
                ):
                    return None
            if message["status"] == "completed" and (
                action is None or result == action
            ):
                return message
        if decisions:
            return None
        return next(
            (
                m
                for m in reversed(state["messages"])
                if m["status"] == "completed"
                and m.get("answer", {}).get("action")
                not in ("discuss", "blocked", "analyze")
                and (
                    action is None
                    or (
                        "run_design"
                        if m["answer"]["action"] == "prepare_design"
                        else m["answer"]["action"]
                    )
                    == action
                )
            ),
            None,
        )

    def proposal_is_current(self, key, entry):
        # Saving a preparation changes no scientific evidence. Legacy receipts
        # contain the exact context needed to check this without rewriting history.
        current = self.context(key)
        current.pop("preparations", None)
        if "scientific_basis" in entry:
            return entry["scientific_basis"] == digest(current)
        if "request" not in entry:
            return False
        previous = json.loads(entry["request"]["messages"][1]["content"])["context"]
        previous.pop("preparations", None)
        return digest(previous) == digest(current)

    def revise(self, key, entry_id, changes):
        """Save an explicitly labelled researcher revision; no model/provider call."""
        require_writable(self.root.parent)
        path = self.path(key)
        with open(path.with_suffix(".lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self.get(key)
            old = self.active_proposal(state, "run_design")
            if not old or old["id"] != entry_id or not old.get("settings"):
                raise ValueError("Edit the current design proposal.")
            if not self.proposal_is_current(key, old):
                raise ValueError(
                    "Scientific evidence changed. Review it before editing this proposal."
                )
            allowed = {
                "hotspots",
                "seed",
                "backbones",
                "sequences",
                "binder_min_length",
                "binder_max_length",
            }
            if not isinstance(changes, dict) or set(changes) not in (
                allowed,
                allowed | {"sampling_temperature"},
            ):
                raise ValueError("Supply the displayed design parameters.")
            answer = dict(old["answer"], **changes)
            answer.update(
                action="run_design"
                if old.get("mode") == "decision"
                else "prepare_design",
                summary="Researcher-edited plan for the next design round.",
                rationale="Parameters edited explicitly by the researcher; this revision has not received a new agent review.",
            )
            settings = self.settings(key, answer)
            context = self.context(key)
            context.pop("preparations", None)
            state["messages"].append(
                dict(
                    id=uuid4().hex,
                    mode=old.get("mode", "adviser"),
                    source="Researcher edit",
                    user="Edit proposed plan",
                    time=time.time(),
                    status="completed",
                    answer=answer,
                    settings=settings,
                    scientific_basis=digest(context),
                    basis=self.fingerprint(key),
                    revises=entry_id,
                )
            )
            save(path, state)
            return state

    def ask(self, key, mode, message, request_id, *, fresh=False):
        require_writable(self.root.parent)
        if (
            mode not in ("discovery", "adviser")
            or not isinstance(message, str)
            or not 1 <= len(message.strip()) <= 4000
        ):
            raise ValueError(
                "Choose discovery or adviser and a message of 1–4000 characters."
            )
        if (
            not isinstance(request_id, str)
            or len(request_id) != 32
            or any(c not in "0123456789abcdef" for c in request_id)
        ):
            raise ValueError("Supply a unique 32-character request ID.")
        path = self.path(key)
        with open(path.with_suffix(".lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = self.get(key)
            existing = next(
                (m for m in state["messages"] if m["id"] == request_id), None
            )
            if existing:
                if existing["user"] != message or existing["mode"] != mode:
                    raise ValueError("Request ID already used for another message.")
                return state
            if not os.environ.get("OPENAI_API_KEY"):
                raise ValueError(
                    "Set OPENAI_API_KEY in Settings or the server environment."
                )
            profile = self.config()
            if "profile" not in state:
                runs = self.live.list(key)
                latest = runs[0] if runs else {}
                state.update(
                    profile=profile,
                    deadline=time.time() + profile["seconds"],
                    started_at=time.time(),
                    reserved_usd=0.0,
                    compute_start_requests=latest.get("remote_requests", 0),
                    compute_request_limit=latest.get("remote_requests", 0)
                    + profile["additional_compute_requests"],
                )
            p = state["profile"]
            if (
                time.time() >= state["deadline"]
                or state.get("model_requests", len(state["messages"])) + 2
                > p["max_calls"]
                or state["reserved_usd"] + 2 * profile["reservation_usd"]
                > p["max_agent_cost_usd"] + 1e-9
            ):
                raise ValueError(
                    "Original agent-session time, call or cost allowance exhausted. Saved discussion remains readable."
                )
            runs = self.live.list(key)
            if (
                runs
                and runs[0]["reserved_usd"] + p["max_agent_cost_usd"]
                > p["max_total_cost_usd"]
            ):
                raise ValueError(
                    "Agent allowance would exceed cumulative campaign cost."
                )
            total_cap, external = self.total_allowance(key)
            science_cost = runs[0]["reserved_usd"] if runs else 0
            if (
                science_cost
                + state["reserved_usd"]
                + 2 * profile["reservation_usd"]
                + external
                > total_cap + 1e-9
            ):
                raise ValueError(
                    "Cumulative campaign allowance includes the AF3 reservation; no model request submitted."
                )
            context = self.context(key)
            history = [
                {
                    "user": m["user"],
                    "prior_proposal": {
                        "action": m.get("answer", {}).get("action"),
                        "settings": m.get("settings"),
                        "accepted": m.get("accepted", False),
                    },
                }
                for m in state["messages"][-8:]
            ]
            if fresh:
                history = []
            body = dict(
                model=profile["model"],
                store=False,
                max_completion_tokens=profile["max_output_tokens"],
                messages=[
                    dict(role="system", content=PROMPT_PATH.read_text()),
                    dict(
                        role="user",
                        content=json.dumps(
                            dict(
                                mode=mode,
                                message=message,
                                context=context,
                                discussion=history,
                            ),
                            separators=(",", ":"),
                        ),
                    ),
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": dict(
                        name="binder_advice", strict=True, schema=SCHEMA
                    ),
                },
            )
            if profile.get("reasoning_effort"):
                body["reasoning_effort"] = profile["reasoning_effort"]
            if len(json.dumps(body).encode()) > profile["max_context_bytes"]:
                raise ValueError(
                    "Context exceeds the bounded model input. Start with a smaller case or shorter question; nothing was submitted."
                )
            entry = dict(
                id=request_id,
                mode=mode,
                fresh=fresh,
                user=message,
                time=time.time(),
                status="reserved",
                basis=digest(context),
                request=body,
                model_profile=profile,
            )
            state["model_requests"] = (
                state.get("model_requests", len(state["messages"])) + 1
            )
            entry["reservation_usd"] = 2 * profile["reservation_usd"]
            state["messages"].append(entry)
            state["reserved_usd"] = round(
                state["reserved_usd"] + 2 * profile["reservation_usd"], 6
            )
            save(
                path, state
            )  # Unknown outcomes remain reserved and are never silently resubmitted.
            try:
                raw = call_model(body, min(60, max(1, state["deadline"] - time.time())))
                entry["draft_receipt"] = raw
                if raw["choices"][0]["finish_reason"] != "stop":
                    raise ValueError(
                        "Draft was incomplete; no recommendation can execute."
                    )
                review = copy.deepcopy(body)
                review["messages"][0]["content"] += (
                    "\nYou are now the independent evidence/action audit pass. Correct the draft against the supplied measurements. Check each numerical claim, pass/fail statement, missing metric, construct statement and assay inference. The action MUST agree with the rationale. Choose manual_af3 only when a named candidate and a concrete justified AF3 question are identified; otherwise choose discuss or finish for mapping/software investigation. Do not invent successful candidates. Acknowledge uncertainty. Return a corrected answer in the same schema, not a discussion of the draft."
                )
                review["messages"].extend(
                    [
                        dict(
                            role="assistant",
                            content=raw["choices"][0]["message"].get("content") or "",
                        ),
                        dict(
                            role="user",
                            content="Audit the draft independently against the current evidence. Resolve contradictions and return the corrected response.",
                        ),
                    ]
                )
                if len(json.dumps(review).encode()) > profile["max_context_bytes"]:
                    raise ValueError(
                        "Audit context exceeds the configured bound. No executable recommendation saved."
                    )
                if time.time() >= state["deadline"]:
                    raise ValueError(
                        "Session deadline reached before the evidence audit."
                    )
                entry["review_request"] = review
                state["model_requests"] += 1
                save(path, state)
                raw = call_model(
                    review, min(60, max(1, state["deadline"] - time.time()))
                )
                entry["receipt"] = raw
                entry["evidence_review"] = "completed"
                choice = raw["choices"][0]
                if choice["finish_reason"] != "stop":
                    raise ValueError(
                        "Model response was incomplete; no executable recommendation saved."
                    )
                answer = json.loads(choice["message"]["content"])
                if (
                    set(answer) != set(SCHEMA["required"])
                    or answer["action"] not in SCHEMA["properties"]["action"]["enum"]
                ):
                    raise ValueError(
                        "Model response has an unsupported action or shape."
                    )
                if not isinstance(answer["summary"], str) or not isinstance(
                    answer["rationale"], str
                ):
                    raise ValueError("Model returned invalid prose.")
                ids = (
                    set(context["evidence"])
                    | {r["id"] for r in context["runs"]}
                    | {
                        c["id"]
                        for r in context["runs"]
                        for c in (r.get("candidates") or [])
                    }
                )
                if not answer["evidence_ids"] or not set(answer["evidence_ids"]) <= ids:
                    raise ValueError("Advice must cite supplied evidence IDs.")
                entry.update(answer=answer, status="completed")
                if answer["action"] in ("prepare_design", "run_design"):
                    entry["settings"] = self.settings(key, answer)
                entry["usage"] = raw.get("usage", {})
            except Exception as exc:
                entry.update(
                    status="blocked",
                    error=str(exc)[:400]
                    if isinstance(exc, (ValueError, KeyError))
                    else "Provider request failed or its outcome is unknown. Reservation retained; no automatic retry.",
                )
            save(path, state)
            return state

    def settings(self, key, answer):
        campaign = self.store.get(key)
        settings = copy.deepcopy(campaign["case"].get("design_defaults"))
        if not settings:
            raise ValueError("Selected case has no reviewed construct defaults.")
        for name in [
            "seed",
            "backbones",
            "sequences",
            "binder_min_length",
            "binder_max_length",
        ]:
            if type(answer[name]) is not int:
                raise ValueError("Agent design parameters must be integers.")
        if not 1 <= answer["backbones"] <= 2 or not 1 <= answer["sequences"] <= 2:
            raise ValueError("Agent batch must fit the small pilot bounds.")
        settings.update(
            hotspots=answer["hotspots"],
            seed=answer["seed"],
            backbones=answer["backbones"],
            sequences_per_backbone=answer["sequences"],
            binder_min_length=answer["binder_min_length"],
            binder_max_length=answer["binder_max_length"],
        )
        if "sampling_temperature" in answer:
            settings["sampling_temperature"] = answer["sampling_temperature"]
        # Same validation and target preparation as the manual notebook; no state mutation.
        from .preparation import prepare_target

        interface = next(
            e
            for e in campaign["evidence"].values()
            if e["operation"] in ("interface_contacts", "target_surface")
        )
        definition = next(
            e
            for e in campaign["case"]["evidence"].values()
            if e["operation"] in ("interface_contacts", "target_surface")
        )
        prepare_target(self.store._asset(definition["asset"]), settings, interface)
        return settings

    def renew(self, key, *, seconds, additional_calls, max_agent_cost_usd):
        """Explicit operator renewal carries forward all prior usage and records old bounds."""
        require_writable(self.root.parent)
        if (
            type(seconds) is not int
            or not 60 <= seconds <= 3600
            or type(additional_calls) is not int
            or not 1 <= additional_calls <= 20
        ):
            raise ValueError("Choose 1–20 additional calls and 1–60 minutes.")
        if type(max_agent_cost_usd) not in (int, float) or not math.isfinite(
            max_agent_cost_usd
        ):
            raise ValueError("Choose a finite cumulative agent allowance.")
        path = self.path(key)
        with (
            open(path.with_suffix(".lock"), "a") as lock,
            open(self.live.root / "allowance.lock", "a") as allowance,
        ):
            fcntl.flock(lock, fcntl.LOCK_EX)
            fcntl.flock(allowance, fcntl.LOCK_EX)
            state = self.get(key)
            if "profile" not in state:
                raise ValueError(
                    "Start the configured first review window before renewing it."
                )
            runs = self.live.list(key)
            if any(r["status"] in ("running", "blocked") for r in runs):
                raise ValueError(
                    "Finish or resolve scientific work before reallocating its allowance."
                )
            scientific = runs[0]["reserved_usd"] if runs else 0
            total_cap, external = self.total_allowance(key)
            if scientific + max_agent_cost_usd + external > total_cap + 1e-9:
                raise ValueError(
                    "The AI allowance plus AF3 reservations exceeds the cumulative campaign cap."
                )
            if (
                not state["reserved_usd"]
                <= max_agent_cost_usd
                <= state["profile"]["max_total_cost_usd"] - scientific
            ):
                raise ValueError(
                    "The cumulative agent allowance must cover prior reservations and fit the original total cap."
                )
            state.setdefault("allowance_history", []).append(
                dict(
                    time=time.time(),
                    profile=copy.deepcopy(state["profile"]),
                    deadline=state["deadline"],
                    reason="Operator explicitly authorized a new review window; usage preserved.",
                )
            )
            state["prior_elapsed_seconds"] = state.get(
                "prior_elapsed_seconds", 0
            ) + max(0, time.time() - state["started_at"])
            state["started_at"] = time.time()
            state["deadline"] = state["started_at"] + seconds
            state["profile"]["max_calls"] = (
                state.get("model_requests", len(state["messages"])) + additional_calls
            )
            state["profile"]["max_agent_cost_usd"] = max_agent_cost_usd
            save(path, state)
            return state

    def update_budget(self, key, *, request_id, expected_cap_usd, total_cap_usd):
        """Change only the cumulative ceiling; preserve every permission and receipt."""
        require_writable(self.root.parent)
        if (
            not isinstance(request_id, str)
            or len(request_id) != 32
            or any(c not in "0123456789abcdef" for c in request_id)
        ):
            raise ValueError("Supply a unique budget change ID.")
        if any(
            type(v) not in (int, float) or not math.isfinite(v) or not 0 < v <= 100
            for v in (expected_cap_usd, total_cap_usd)
        ):
            raise ValueError("Choose a finite campaign limit between $0.01 and $100.")
        approval = dict(expected_cap_usd=expected_cap_usd, total_cap_usd=total_cap_usd)
        path = self.path(key)
        with (
            open(path.with_suffix(".lock"), "a") as lock,
            open(self.live.root / "allowance.lock", "a") as allowance,
        ):
            fcntl.flock(lock, fcntl.LOCK_EX)
            fcntl.flock(allowance, fcntl.LOCK_EX)
            state = self.get(key)
            old = next(
                (r for r in state.get("cap_history", []) if r["id"] == request_id), None
            )
            if old:
                if old["approval"] != approval:
                    raise ValueError(
                        "Budget change ID already used with different amounts."
                    )
                return state
            cap, _ = self.total_allowance(key)
            if abs(cap - expected_cap_usd) > 1e-9:
                raise ValueError("Campaign limit changed; reopen Edit budget.")
            if total_cap_usd < cap:
                raise ValueError(
                    "Keep or increase the existing limit; previous approvals remain counted."
                )
            from .af3_records import records

            if (
                any(r["status"] in ("running", "blocked") for r in self.live.list(key))
                or any(r["active"] for r in records(self.root.parent, key))
                or any(
                    m.get("status") in ("reserved", "analyzing")
                    for m in state["messages"]
                )
            ):
                raise ValueError(
                    "Finish or resolve active work before changing the campaign limit."
                )
            state.setdefault("cap_history", []).append(
                dict(id=request_id, approval=approval, time=time.time())
            )
            state["campaign_total_cap_usd"] = total_cap_usd
            save(path, state)
            return state

    def authorize_review(
        self,
        key,
        *,
        request_id,
        expected_cap_usd,
        total_cap_usd,
        review_reservation_usd,
    ):
        """Operator approval for one bounded review; never starts provider work."""
        require_writable(self.root.parent)
        if (
            not isinstance(request_id, str)
            or len(request_id) != 32
            or any(c not in "0123456789abcdef" for c in request_id)
        ):
            raise ValueError("Supply a unique budget approval ID.")
        values = (expected_cap_usd, total_cap_usd, review_reservation_usd)
        if any(
            type(v) not in (int, float) or not math.isfinite(v) or v <= 0
            for v in values
        ):
            raise ValueError("Budget amounts must be positive finite numbers.")
        if total_cap_usd > 100:
            raise ValueError("This local pilot supports a campaign cap up to $100.")
        approval = dict(
            expected_cap_usd=expected_cap_usd,
            total_cap_usd=total_cap_usd,
            review_reservation_usd=review_reservation_usd,
        )
        path = self.path(key)
        with (
            open(path.with_suffix(".lock"), "a") as lock,
            open(self.live.root / "allowance.lock", "a") as allowance,
        ):
            fcntl.flock(lock, fcntl.LOCK_EX)
            fcntl.flock(allowance, fcntl.LOCK_EX)
            state = self.get(key)
            old = next(
                (x for x in state.get("budget_history", []) if x["id"] == request_id),
                None,
            )
            if old:
                if old["approval"] != approval:
                    raise ValueError(
                        "Budget approval ID already used with different amounts."
                    )
                return state
            cap, af3_cost = self.total_allowance(key)
            if abs(cap - expected_cap_usd) > 1e-9:
                raise ValueError(
                    "Campaign cap changed; review the updated amount first."
                )
            if total_cap_usd < cap:
                raise ValueError("Keep or increase the existing campaign cap.")
            profile = self.config()
            if abs(review_reservation_usd - 4 * profile["reservation_usd"]) > 1e-9:
                raise ValueError("Review pricing changed; reopen the budget preview.")
            from .af3_records import records

            runs = self.live.list(key)
            if any(r["status"] in ("running", "blocked") for r in runs) or any(
                r["active"] for r in records(self.root.parent, key)
            ):
                raise ValueError(
                    "Finish or resolve active scientific work before changing its allowance."
                )
            science = runs[0]["reserved_usd"] if runs else 0
            used = state.get("reserved_usd", 0)
            if (
                science + af3_cost + used + review_reservation_usd
                > total_cap_usd + 1e-9
            ):
                raise ValueError(
                    "The proposed cap cannot cover existing reservations and this review."
                )
            now = time.time()
            prior = dict(
                profile=copy.deepcopy(state.get("profile")),
                deadline=state.get("deadline"),
            )
            if "profile" not in state:
                count = runs[0]["remote_requests"] if runs else 0
                state.update(
                    profile=profile,
                    reserved_usd=0.0,
                    model_requests=0,
                    compute_start_requests=count,
                    compute_request_limit=count,
                )
            state.setdefault("budget_history", []).append(
                dict(
                    id=request_id,
                    time=now,
                    approval=approval,
                    prior=prior,
                    source="Operator approval",
                    additional_ai_calls=4,
                    seconds=300,
                    scientific_requests_added=0,
                    af3_reserved_usd=af3_cost,
                )
            )
            state["campaign_total_cap_usd"] = total_cap_usd
            state["profile"]["max_total_cost_usd"] = total_cap_usd
            state["profile"]["max_agent_cost_usd"] = used + review_reservation_usd
            state["profile"]["max_calls"] = state.get("model_requests", 0) + 4
            state["prior_elapsed_seconds"] = state.get(
                "prior_elapsed_seconds", 0
            ) + max(0, now - state.get("started_at", now))
            state["started_at"], state["deadline"] = now, now + 300
            save(path, state)
            return state

    def authorize_run(
        self,
        key,
        entry_id,
        *,
        seconds,
        expected_cap_usd,
        fold_protocol=None,
        science_spec=None,
    ):
        """Approve exactly this panel and one bounded review; never submit work here."""
        require_writable(self.root.parent)
        from .folding import validate_protocol

        fold_protocol = validate_protocol(fold_protocol)
        if science_spec is not None:
            from .case_spec import validate, fanout

            science_spec = validate(science_spec)
            if fold_protocol and fold_protocol != science_spec["fold"]:
                raise ValueError("Folding protocol differs from the scientific case.")
            fold_protocol = science_spec["fold"]
        if type(seconds) is not int or not 120 <= seconds <= 3600:
            raise ValueError("Choose a run window between 2 and 60 minutes.")
        path = self.path(key)
        with (
            open(path.with_suffix(".lock"), "a") as lock,
            open(self.live.root / "allowance.lock", "a") as allowance,
        ):
            fcntl.flock(lock, fcntl.LOCK_EX)
            fcntl.flock(allowance, fcntl.LOCK_EX)
            state = self.get(key)
            entry = next((m for m in state["messages"] if m["id"] == entry_id), None)
            if (
                not entry
                or entry != self.active_proposal(state, "run_design")
                or entry["status"] != "completed"
                or not self.proposal_is_current(key, entry)
            ):
                raise ValueError("Review a current design panel first.")
            previous = entry.get("run_authorization")
            if previous:
                # Retrying this approval cannot extend time, money or requests.
                if (
                    previous["seconds"] != seconds
                    or previous["total_cap_usd"] != expected_cap_usd
                    or previous.get("fold_protocol") != fold_protocol
                    or previous.get("science_spec") != science_spec
                ):
                    raise ValueError(
                        "This panel already has a different run allowance."
                    )
                return state
            runs = self.live.list(key)
            from .af3_records import records

            if (
                entry.get("run_id")
                or any(r["status"] in ("running", "blocked") for r in runs)
                or any(r["active"] for r in records(self.root.parent, key))
            ):
                raise ValueError("Finish or resolve the current run first.")
            if any(
                m.get("status") in ("reserved", "analyzing") for m in state["messages"]
            ):
                raise ValueError("Finish the active AI review first.")
            total, external = self.total_allowance(key)
            if expected_cap_usd != total:
                raise ValueError(
                    "The campaign cap changed. Review the allowance again."
                )
            science = runs[0]["reserved_usd"] if runs else 0
            requests = runs[0]["remote_requests"] if runs else 0
            profile = state["profile"]
            calls = state.get("model_requests", 0)
            review_allowance = max(
                profile["max_agent_cost_usd"],
                state["reserved_usd"] + 4 * self.config()["reservation_usd"],
            )
            if science + external + review_allowance >= total:
                raise ValueError(
                    "No design allowance remains after reserving the results review. Update the campaign budget first."
                )
            needed = entry["settings"]["backbones"] * (
                1
                + entry["settings"]["sequences_per_backbone"]
                * (2 if fold_protocol else 1)
            )
            if science_spec:
                self.scientific_inputs(key, entry["settings"], science_spec)
                needed = fanout(
                    science_spec,
                    entry["settings"]["backbones"],
                    entry["settings"]["sequences_per_backbone"],
                )["provider_submissions"]
            from .readiness import require_ready

            require_ready()
            now = time.time()
            state.setdefault("allowance_history", []).append(
                dict(
                    time=now,
                    profile=copy.deepcopy(profile),
                    deadline=state["deadline"],
                    reason="Operator approved this design panel and one results review.",
                    entry_id=entry_id,
                    compute_request_limit=state["compute_request_limit"],
                )
            )
            state["prior_elapsed_seconds"] = state.get(
                "prior_elapsed_seconds", 0
            ) + max(0, min(now, state["deadline"]) - state["started_at"])
            state["started_at"] = now
            state["deadline"] = now + seconds + 300
            state["compute_request_limit"] = requests + needed
            profile["max_calls"] = max(profile["max_calls"], calls + 4)
            profile["max_agent_cost_usd"] = review_allowance
            entry["run_authorization"] = dict(
                time=now,
                seconds=seconds,
                deadline=now + seconds,
                total_cap_usd=total,
                new_scientific_requests=needed,
                fold_protocol=fold_protocol,
                science_spec=science_spec,
                review_calls=4,
                review_reservation_usd=4 * self.config()["reservation_usd"],
                additional_science_available_usd=total
                - external
                - review_allowance
                - science,
                scientific_cost_cap_usd=total - external - review_allowance,
            )
            save(path, state)
            return state

    def accept(self, key, entry_id, *, execute=False, save_only=False):
        require_writable(self.root.parent)
        path = self.path(key)
        with (
            open(path.with_suffix(".lock"), "a") as lock,
            open(self.live.root / "allowance.lock", "a") as allowance,
        ):
            fcntl.flock(lock, fcntl.LOCK_EX)
            fcntl.flock(allowance, fcntl.LOCK_EX)
            state = self.get(key)
            entry = next((m for m in state["messages"] if m["id"] == entry_id), None)
            if entry is None:
                raise ValueError("Unknown agent recommendation.")
            # Recovery after creating a child but before marking the proposal accepted.
            child = next(
                (
                    r
                    for r in self.live.list(key)
                    if r.get("agent_proposal_id") == entry_id
                ),
                None,
            )
            if child:
                entry.update(accepted=True, run_id=child["id"])
                save(path, state)
                return state
            if entry.get("accepted") and not execute:
                return state
            expected_action = (
                "run_design"
                if entry.get("answer", {}).get("action") == "prepare_design"
                else entry.get("answer", {}).get("action")
            )
            if (
                entry != self.active_proposal(state, expected_action)
                or entry["status"] != "completed"
            ):
                raise ValueError("Review the latest completed recommendation.")
            if not self.proposal_is_current(key, entry):
                raise ValueError(
                    "Scientific evidence changed. Ask the adviser to review the latest results first."
                )
            action = entry["answer"]["action"]
            if execute and action not in ("prepare_design", "run_design"):
                raise ValueError("Only a design proposal can start a round.")
            if execute:
                action = "run_design"
            elif save_only and action == "run_design":
                action = "prepare_design"
            if action == "finish":
                runs = self.live.list(key)
                if runs and runs[0]["status"] == "awaiting_review":
                    r = self.live.recommend(
                        runs[0]["id"],
                        rationale=entry["answer"]["rationale"],
                        action="finish",
                        source="Configured adviser",
                    )
                    self.live.accept(r["id"], r["recommendations"][-1]["id"])
                entry["accepted"] = True
                save(path, state)
                return state
            if action not in ("prepare_design", "run_design"):
                raise ValueError(
                    "This is a discussion or manual decision, not a compute action."
                )
            p = state["profile"]
            execution_deadline = entry.get("run_authorization", {}).get(
                "deadline", state["deadline"]
            )
            if action == "run_design" and time.time() >= execution_deadline:
                raise ValueError("Original agent-session deadline expired.")
            campaign = self.store.get(key)
            if action == "run_design":
                runs = self.live.list(key)
                parent = runs[0] if runs else None
                if any(r["status"] in ("running", "blocked") for r in runs):
                    raise ValueError(
                        "Finish or resolve the current scientific run before a new plan."
                    )
                needed = entry["settings"]["backbones"] * (
                    1
                    + entry["settings"]["sequences_per_backbone"]
                    * (
                        2
                        if entry.get("run_authorization", {}).get("fold_protocol")
                        else 1
                    )
                )
                science_spec = entry.get("run_authorization", {}).get("science_spec")
                reference_assets = {}
                if science_spec:
                    from .case_spec import fanout

                    reference_assets = self.scientific_inputs(
                        key, entry["settings"], science_spec
                    )
                    needed = fanout(
                        science_spec,
                        entry["settings"]["backbones"],
                        entry["settings"]["sequences_per_backbone"],
                    )["provider_submissions"]
                prior = parent["remote_requests"] if parent else 0
                if prior + needed > state["compute_request_limit"]:
                    raise ValueError(
                        "Cumulative request allowance cannot fit this recommendation."
                    )
                remaining = int(execution_deadline - time.time())
                if remaining < 60:
                    raise ValueError(
                        "Insufficient time remains for a new scientific round."
                    )
                from . import providers

                providers.mpnn_location()
                if not all(
                    os.environ.get(n) for n in ("NVIDIA_API_KEY", "BOLTZ_API_KEY")
                ):
                    raise ValueError(
                        "Configure the scientific providers before execution."
                    )
                campaign = self.store.prepare(
                    key, campaign["version"], entry["settings"]
                )
                plan = next(
                    q
                    for q in campaign["preparations"]
                    if q["settings"] == entry["settings"]
                )
                # A failed submission setup may be retried without invalidating our own preparation.
                entry["basis"] = self.fingerprint(key)
                save(path, state)
                total_cap, external = self.total_allowance(key)
                compute_cap = (
                    min(p["max_total_cost_usd"], total_cap - external)
                    - p["max_agent_cost_usd"]
                )
                compute_cap = min(
                    compute_cap,
                    entry.get("run_authorization", {}).get(
                        "scientific_cost_cap_usd", compute_cap
                    ),
                )
                child = self.live.create(
                    self.store,
                    key,
                    plan["id"],
                    max_cost_usd=compute_cap,
                    backbones=entry["settings"]["backbones"],
                    sequences=entry["settings"]["sequences_per_backbone"],
                    max_rounds=1,
                    max_seconds=remaining,
                    fold_protocol=entry.get("run_authorization", {}).get(
                        "fold_protocol"
                    ),
                    science_spec=science_spec,
                    reference_assets=reference_assets,
                    continuation=dict(
                        parent=parent,
                        proposal_id=entry_id,
                        request_limit=state["compute_request_limit"],
                        deadline=execution_deadline,
                    ),
                )
                if entry.get("mode") == "decision":
                    child["auto_review_request_id"] = uuid4().hex
                    self.live.write(child)
                entry["run_id"] = child["id"]
                if parent and parent["status"] == "awaiting_review":
                    parent.update(
                        status="completed",
                        reason="Continued in accepted agent child " + child["id"],
                    )
                    self.live.write(parent, parent["reason"])
            else:
                campaign = self.store.prepare(
                    key, campaign["version"], entry["settings"]
                )
                plan = next(
                    q
                    for q in campaign["preparations"]
                    if q["settings"] == entry["settings"]
                )
            entry.update(accepted=True, preparation_id=plan["id"])
            save(path, state)
            return state
