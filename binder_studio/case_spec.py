"""Small immutable scientific-case contract, separate from execution permissions.

This describes one accepted assessment instrument. It never supplies biology or
scientific authority by default. Older campaigns without it remain readable.
"""

import copy
import math

from .evidence import digest
from .folding import validate_protocol as fold_protocol
from .complexes import validate_protocol as complex_protocol
from .occlusion import validate_recipe


def sequences(value, label):
    if (not isinstance(value, dict) or not value or any(
        not isinstance(c, str) or not c.isalnum() or not isinstance(s, str) or not s
        or set(s) - set("ACDEFGHIKLMNPQRSTVWY") for c, s in value.items())):
        raise ValueError(label + " requires explicit protein chain sequences.")
    return value


def validate(spec):
    required = {"version", "target_sha256", "sources", "components", "binder_chain", "fold", "complex", "site", "occlusion", "panel", "selection"}
    if not isinstance(spec, dict) or not required <= set(spec) or set(spec) - required - {"fold_screen"} or not isinstance(spec["version"], str) or not spec["version"]:
        raise ValueError("Supply the complete versioned scientific case.")
    fingerprint = spec["target_sha256"]
    if not isinstance(fingerprint, str) or len(fingerprint) != 64 or set(fingerprint) - set("0123456789abcdef"):
        raise ValueError("Declare the exact prepared target fingerprint.")
    if not isinstance(spec["sources"], list) or not spec["sources"] or any(not isinstance(s, str) or not s.strip() for s in spec["sources"]):
        raise ValueError("Keep the case input sources explicit.")
    components = spec["components"]
    if not isinstance(components, list) or not components:
        raise ValueError("Declare named target components.")
    ids, chains = set(), set()
    for c in components:
        if (not isinstance(c, dict) or set(c) != {"id", "chain", "sequence", "source_residues"}
                or not isinstance(c["id"], str) or not c["id"] or c["id"] in ids or c["chain"] in chains):
            raise ValueError("Target component identities and chains must be unique.")
        sequences({c["chain"]: c["sequence"]}, "Target")
        residues = c["source_residues"]
        if (not isinstance(residues, list) or len(residues) != len(c["sequence"])
                or len(set(residues)) != len(residues) or any(not isinstance(r, str) or not r for r in residues)):
            raise ValueError("Every target residue needs an exact unique source ID.")
        ids.add(c["id"]); chains.add(c["chain"])
    binder = spec["binder_chain"]
    if not isinstance(binder, str) or not binder.isalnum() or binder in chains:
        raise ValueError("Declare a distinct binder component.")
    if fold_protocol(spec["fold"]) is None:
        raise ValueError("A complete scientific case declares independent folding.")
    complex_protocol(spec["complex"])
    if "fold_screen" in spec:
        screen = spec["fold_screen"]
        if (not isinstance(screen, dict) or set(screen) != {"role", "policy_id", "rmsd_max_angstrom"}
                or screen["role"] not in ("rank", "gate")
                or not isinstance(screen["policy_id"], str) or not screen["policy_id"].strip()):
            raise ValueError("Declare the case folding screen role and policy identity.")
        value = screen["rmsd_max_angstrom"]
        if screen["role"] == "rank" and value is not None:
            raise ValueError("A ranking-only folding stage cannot hide a cutoff.")
        if screen["role"] == "gate" and (type(value) not in (int, float) or not math.isfinite(value) or value <= 0):
            raise ValueError("A folding gate needs an explicit positive RMSD cutoff.")
    site = spec["site"]
    if not isinstance(site, dict) or set(site) != {"role", "policy_id", "contact_angstrom", "minimum_hotspot_hits", "backbone_rmsd_max", "iptm_min", "aggregation"}:
        raise ValueError("Declare the site criterion and its scientific role.")
    if site["role"] not in ("diagnostic", "gate") or not site["policy_id"] or site["aggregation"] != "all_samples":
        raise ValueError("Site policy requires an explicit role, ID and all-sample aggregation.")
    for key in ("contact_angstrom", "backbone_rmsd_max", "iptm_min"):
        if site[key] is None and (key != "contact_angstrom" or site["role"] == "diagnostic"):
            continue
        if type(site[key]) not in (int, float) or not math.isfinite(site[key]) or site[key] < 0:
            raise ValueError("Invalid site criterion.")
    if (site["iptm_min"] is not None and not 0 <= site["iptm_min"] <= 1
            or site["contact_angstrom"] is not None and site["contact_angstrom"] <= 0
            or site["minimum_hotspot_hits"] is not None
            and (type(site["minimum_hotspot_hits"]) is not int or site["minimum_hotspot_hits"] < 1)):
        raise ValueError("Invalid site contact/confidence criterion.")
    if site["role"] == "gate" and all(site[k] is None for k in ("minimum_hotspot_hits", "backbone_rmsd_max", "iptm_min")):
        raise ValueError("A site gate must declare at least one active criterion.")
    for stage in ("occlusion", "panel"):
        item = spec[stage]
        if not isinstance(item, dict) or not item.get("reason"):
            raise ValueError("Explain applicability for " + stage)
        if item.get("role") == "not_applicable":
            if set(item) != {"role", "reason"}:
                raise ValueError("Inapplicable stages cannot hide active operations.")
            continue
        expected = {"role", "reason", "recipe", "references"} if stage == "occlusion" else {"role", "reason", "intended", "off_targets", "targets", "protocol", "model_version"}
        if set(item) != expected or item["role"] != ("gate" if stage == "occlusion" else "rank"):
            raise ValueError("Declare the complete " + stage + " operation.")
        if stage == "occlusion":
            recipe = validate_recipe(item["recipe"])
            if set(recipe["fit_chains"].values()) - chains or recipe["binder_chains"] != [binder]:
                raise ValueError("Occlusion roles do not map to this case's predicted components.")
            refs = item["references"]
            if not isinstance(refs, list) or len({r["id"] for r in refs}) != len(refs):
                raise ValueError("Receptor references must have unique identities.")
            for ref in refs:
                if set(ref) != {"id", "asset", "sequences", "source"} or not ref["source"] or not ref["id"]:
                    raise ValueError("Every receptor reference needs source and asset identity.")
                if not isinstance(ref["asset"], str) or len(ref["asset"]) != 64:
                    raise ValueError("Reference asset must be a SHA-256 fingerprint.")
                sequences(ref["sequences"], "Reference")
                needed = set(recipe["fit_chains"]) | set(recipe["anchor_chains"]) | set(recipe["receptor_chains"])
                if needed - set(ref["sequences"]):
                    raise ValueError("Missing reference role sequences.")
        else:
            if item["protocol"] != "protein-library-screen-no-template-v1":
                raise ValueError("Unsupported target-panel protocol.")
            if not isinstance(item["model_version"], str) or not item["model_version"].startswith("pipeline:"):
                raise ValueError("Freeze the expected screening pipeline/version before submitting.")
            intended, off = item["intended"], item["off_targets"]
            if not intended or not off or len(set(intended + off)) != len(intended + off):
                raise ValueError("Panel ranking needs distinct intended and off-target members.")
            targets = item["targets"]
            if len({t["id"] for t in targets}) != len(targets) or set(intended + off) != {t["id"] for t in targets}:
                raise ValueError("Panel membership must equal the declared target assemblies.")
            for target in targets:
                if set(target) != {"id", "sequences", "region_chains", "source"} or not target["source"]:
                    raise ValueError("A panel target needs components, scored region and source.")
                sequences(target["sequences"], "Panel target")
                if binder in target["sequences"] or not target["region_chains"] or not set(target["region_chains"]) <= set(target["sequences"]):
                    raise ValueError("Scored region/binder roles conflict.")
    selection = spec["selection"]
    if (not isinstance(selection, dict) or set(selection) != {"authority", "receipt", "limit", "rank_order"}
            or selection["authority"] not in (None, "historical_replay", "diagnostic_only", "exploratory_selection", "qualified_selection")
            or type(selection["limit"]) is not int or not 1 <= selection["limit"] <= 100):
        raise ValueError("Declare selection scope, count and policy receipt.")
    if selection["authority"] is not None and (not isinstance(selection["receipt"], str) or not selection["receipt"].strip()):
        raise ValueError("Scientific authority needs an explicit decision/control receipt.")
    if spec.get("fold_screen", {}).get("role") == "gate" and selection["authority"] not in ("exploratory_selection", "qualified_selection"):
        raise ValueError("A new folding cutoff needs a prospective selection decision receipt.")
    order = selection["rank_order"]
    permitted = ["selectivity_desc", "breadth_asc", "fold_rmsd_asc", "id_asc"]
    if not isinstance(order, list) or not order or len(set(order)) != len(order) or any(k not in permitted for k in order) or order[-1] != "id_asc":
        raise ValueError("Declare a deterministic ranking order.")
    if spec["panel"]["role"] == "not_applicable" and any(k in order for k in ("selectivity_desc", "breadth_asc")):
        raise ValueError("An absent panel cannot confer selectivity or breadth rank.")
    if selection["authority"] == "historical_replay" and order != ["selectivity_desc", "breadth_asc", "id_asc"]:
        raise ValueError("Historical ranks cannot acquire a retrospective folding tie-breaker.")
    return copy.deepcopy(spec)


def snapshot(spec):
    frozen = validate(spec)
    return dict(spec=frozen, fingerprint=digest(frozen))


def verify_target(spec, coordinates):
    """A changed construct/mapping is a new case instrument, never a silent reuse."""
    import hashlib
    import gemmi
    from .complexes import component_sequences

    spec = validate(spec)
    if hashlib.sha256(coordinates.encode()).hexdigest() != spec["target_sha256"]:
        raise ValueError("Prepared target fingerprint differs from the scientific case.")
    if component_sequences(coordinates) != {c["chain"]: c["sequence"] for c in spec["components"]}:
        raise ValueError("Prepared target components differ from the scientific case.")
    model = gemmi.read_structure_string(coordinates)[0]
    for component in spec["components"]:
        if [str(r.seqid) for r in model[component["chain"]]] != component["source_residues"]:
            raise ValueError("Prepared source-residue mapping differs from the scientific case.")
    return spec


def readiness(spec, assets):
    """Report missing inputs/authority separately from case syntax; never invent a reference."""
    spec = validate(spec)
    blockers = []
    if spec["occlusion"]["role"] == "gate":
        if not spec["occlusion"]["references"]:
            blockers.append("Required receptor references are missing.")
        for ref in spec["occlusion"]["references"]:
            import hashlib
            text = assets.get(ref["asset"])
            if not isinstance(text, str) or hashlib.sha256(text.encode()).hexdigest() != ref["asset"]:
                blockers.append("Missing or changed reference asset: " + ref["id"])
    if spec["selection"]["authority"] is None:
        blockers.append("Selection policy requires an explicit scientific decision.")
    return dict(decision="hold" if blockers else "ready", blockers=blockers)


def fanout(spec, backbones, sequences_per_backbone):
    """Worst case before scientific rejection; no optimistic cache or downstream pass assumption."""
    spec = validate(spec)
    if type(backbones) is not int or type(sequences_per_backbone) is not int or min(backbones, sequences_per_backbone) < 1:
        raise ValueError("Declare positive backbone and sequence counts.")
    count = backbones * sequences_per_backbone
    panel = len(spec["panel"].get("targets", []))
    return dict(backbones=backbones, candidates=count, fold_jobs=count, complex_jobs=count,
                target_panel_jobs=count * panel, provider_submissions=backbones + count * (2 + panel),
                fold_samples=count * spec["fold"]["samples"], complex_samples=count * spec["complex"]["samples"],
                panel_comparisons=count * panel,
                occlusion_comparisons=count * spec["complex"]["samples"] * len(spec["occlusion"].get("references", [])),
                af3_jobs=0, af3="Optional; separately reviewed and authorized.")
