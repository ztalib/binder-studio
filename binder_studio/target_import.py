"""Import one public protein target with explicit author mapping and a diagnostic pilot."""

import hashlib
import io
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .evidence import digest, read_pdb


def fetch_structure(accession):
    accession = accession.strip().upper()
    if not re.fullmatch(r"[0-9][A-Z0-9]{3}", accession):
        raise ValueError("Enter a four-character PDB ID, for example 1ABC.")
    url = f"https://files.rcsb.org/download/{accession}.pdb"
    try:
        try:
            response = urlopen(
                Request(url, headers={"User-Agent": "BinderStudio/0.1"}), timeout=30
            )
        except HTTPError as exc:
            if exc.code != 404:
                raise
            url = f"https://files.rcsb.org/download/{accession}.cif"
            response = urlopen(
                Request(url, headers={"User-Agent": "BinderStudio/0.1"}), timeout=30
            )
        with response:
            data = response.read(8_000_001)
    except Exception as exc:
        raise ValueError(
            "Could not download the PDB structure. Check the ID and connection, then retry."
        ) from exc
    if len(data) > 8_000_000:
        raise ValueError(
            "Structure exceeds the 8 MB import limit; prepare a smaller case."
        )
    return accession, data.decode("utf-8")


def surface_evidence(source, chain):
    """Calculate solvent exposure; compact sequential IDs retain an explicit source map."""
    from Bio.Data.PDBData import residue_sasa_scales
    from Bio.PDB import PDBParser, ShrakeRupley

    from .providers import target_sequence

    cif_missing = []
    if source.lstrip().startswith("data_"):
        import gemmi

        block = gemmi.cif.read_string(source).sole_block()
        structure = gemmi.make_structure_from_block(block)
        for row in block.find(
            "_pdbx_unobs_or_zero_occ_residues.",
            ["auth_asym_id", "auth_comp_id", "auth_seq_id", "PDB_ins_code"],
        ):
            cif_missing.append(
                dict(
                    chain=str(row[0]),
                    name=str(row[1]),
                    residue=str(row[2])
                    + (str(row[3]) if row[3] not in (".", "?") else ""),
                )
            )
        names = [c.name for c in structure[0]]
        if any(len(c) != 1 for c in names):
            raise ValueError(
                "This structure has multi-character chains; prepare an explicitly mapped case."
            )
        source = structure.make_pdb_string()
    _, residues, _, missing, heterogens = read_pdb(source)
    missing = cif_missing or missing
    protein = {c for c, _ in residues}
    chain_choices = ", ".join(
        f"{c} ({sum(1 for role, _ in residues if role == c)} resolved residues)"
        for c in sorted(protein)
    )
    if not chain:
        if len(protein) != 1:
            raise ValueError(
                "Choose a target chain. Available chains: " + chain_choices
            )
        chain = next(iter(protein))
    if chain not in protein:
        raise ValueError("Chain not found. Available chains: " + chain_choices)
    ids = [r for c, r in residues if c == chain]
    if not 20 <= len(ids) <= 1000:
        raise ValueError("Choose a protein chain with 20–1000 resolved residues.")
    mapping = {r: str(i + 1) for i, r in enumerate(ids)}
    lines = []
    for line in source.splitlines():
        if line.startswith("ENDMDL"):
            break
        if (
            line.startswith("ATOM  ")
            and line[21] == chain
            and line[16] in (" ", "A")
            and float(line[54:60]) > 0
        ):
            author = str(int(line[22:26])) + line[26].strip()
            if author in mapping:
                lines.append(
                    line[:16]
                    + " "
                    + line[17:22]
                    + f"{int(mapping[author]):4d} "
                    + line[27:]
                )
    target = "\n".join(lines + ["TER", "END", ""])
    sequence = target_sequence(target)
    if len(sequence) != len(ids) or set(sequence) - set("ACDEFGHIKLMNPQRSTVWY"):
        raise ValueError(
            "Every target residue must have a C-alpha and a standard amino acid; prepare a custom case for modified residues."
        )
    structure = PDBParser(QUIET=True).get_structure("target", io.StringIO(target))
    ShrakeRupley(n_points=100).compute(structure, level="R")
    maxima = residue_sasa_scales["Wilke"]
    rows = []
    for residue in structure[0][chain]:
        number = str(residue.id[1])
        relative = float(residue.sasa) / maxima.get(residue.resname, 250)
        rows.append(
            dict(
                chain=chain,
                residue=number,
                author_residue=ids[int(number) - 1],
                name=residue.resname,
                rsasa=round(relative, 3),
                xyz=[round(float(x), 2) for x in residue["CA"].coord],
            )
        )
    patch = [r for r in rows if r["rsasa"] > 0.25]
    if not patch:
        raise ValueError("No exposed target residues found.")
    # Short deposited polymer partners can ground a substrate-site hypothesis.
    # They are structural observations, never measured positive-control binders.
    from .evidence import evaluate

    partner_contacts = []
    pdb_hash = hashlib.sha256(source.encode()).hexdigest()
    exposed = {r["residue"] for r in patch}
    for partner in sorted(protein - {chain}):
        partner_ids = [r for c, r in residues if c == partner]
        if len(partner_ids) > 100:
            continue
        observation = evaluate(
            dict(
                title="Deposited partner contacts",
                operation="interface_contacts",
                source="https://www.rcsb.org",
                asset=pdb_hash,
                target_chain=chain,
                reference_chain=partner,
                cutoff_angstrom=5.0,
            ),
            {pdb_hash: source},
        )
        site = [
            mapping[r["residue"]]
            for r in observation["patch"]
            if mapping[r["residue"]] in exposed
        ]
        if site:
            partner_contacts.append(
                dict(
                    partner_chain=partner,
                    partner_residues=len(partner_ids),
                    exposed_target_prepared_ids=site,
                    interpretation="Deposited short-polymer contact neighborhood; identity and relevance require review. Not a measured binding control.",
                )
            )
    return target, dict(
        target_chain=chain,
        patch=patch,
        residue_map=rows,
        missing_author_residues=[r for r in missing if r["chain"] == chain],
        omitted_heterogens=heterogens,
        sequence=sequence,
        deposited_partner_contacts=partner_contacts,
        resolved=len(ids),
        summary=f"Chain {chain}: {len(ids)} resolved residues; {len(patch)} exposed residues available for a proposed site. No binding site or selectivity is established.",
        method="Target-chain-only Shrake–Rupley SASA, 100 sphere points, 1.4 Å probe; relative SASA uses Wilke maxima, >0.25. Waters/ligands/other chains omitted. Prepared IDs are consecutive; author IDs and missing residues are retained in residue_map. Exposure in an isolated chain is not evidence of conformational selectivity.",
    )


def import_target(store, key, version, accession, chain=""):
    """Persist source bytes, mapping and evidence atomically; no AI or GPU calls."""
    import json
    import sqlite3
    from contextlib import closing

    from .campaign import Conflict

    state = store.get(key)
    if state["case"].get("metadata", {}).get("workflow") != "new_target":
        raise ValueError("Create a new target campaign to import a structure.")
    if state.get("evidence") or state.get("preparations"):
        raise ValueError(
            "Target already imported. Start a new campaign to preserve its evidence."
        )
    accession, raw = fetch_structure(accession)
    target, result = surface_evidence(raw, chain.strip())
    raw_hash = hashlib.sha256(raw.encode()).hexdigest()
    target_hash = hashlib.sha256(target.encode()).hexdigest()
    source = f"https://www.rcsb.org/structure/{accession}"
    result.update(
        operation="target_surface",
        title=f"{accession} target structure and exposed residues",
        source=source,
        kind="Calculated geometry, not binding evidence",
        source_sha256=raw_hash,
        target_sha256=target_hash,
    )
    definition = dict(
        title=result["title"],
        operation="target_surface",
        source=source,
        asset=target_hash,
        source_asset=raw_hash,
        target_chain=result["target_chain"],
    )
    from .evidence import EVALUATOR_VERSION

    result["fingerprint"] = digest(
        {"definition": definition, "evaluator": EVALUATOR_VERSION}
    )
    with closing(sqlite3.connect(store.path, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        current = json.loads(
            db.execute("SELECT state FROM campaigns WHERE id=?", (key,)).fetchone()[0]
        )
        if current["version"] != version or current.get("evidence"):
            raise Conflict("Campaign changed during import. Refresh before retrying.")
        case = current["case"]
        metadata = case["metadata"]
        metadata.update(
            title=f"{accession} · target preparation",
            description="New target: diagnostic design pilot",
            roles=[
                dict(
                    role="Target",
                    name=accession,
                    chain=result["target_chain"],
                    detail=result["summary"],
                )
            ],
            controls=[],
            context="No measured binder control has been supplied. Functional inhibition, selectivity and novelty remain untested.",
            outstanding=[
                "Review the proposed binding site before spending on designs."
            ],
            sources=[dict(label="Deposited structure", url=source)],
            target_accession=accession,
        )
        case["assets"] = [
            dict(
                path=accession
                + (".cif" if raw.lstrip().startswith("data_") else ".pdb"),
                sha256=raw_hash,
                source=source,
            ),
            dict(path="prepared-target.pdb", sha256=target_hash, source=source),
        ]
        case["evidence"] = {"target-surface": definition}
        case["rounds"] = [
            dict(
                label="Import target structure",
                reason="Inspect coordinates and surface exposure.",
                records=["target-surface"],
            )
        ]
        case["design_defaults"] = dict(
            chain=result["target_chain"],
            first_residue=1,
            last_residue=result["resolved"],
            hotspots=[],
            backbones=1,
            sequences_per_backbone=2,
            binder_min_length=60,
            binder_max_length=90,
            seed=17,
            max_cost_usd=0,
        )
        current.update(
            case_fingerprint=digest(case),
            evidence={"target-surface": result},
            seen=["target-surface"],
            completed=[
                dict(
                    label="Import target structure",
                    records=["target-surface"],
                    new=1,
                    reused=0,
                    parent_round=None,
                    evidence_fingerprints={"target-surface": result["fingerprint"]},
                )
            ],
            status="stopped",
            reason="Target imported. Ask the adviser to propose a diagnostic first round.",
        )
        store._event(
            current,
            "Imported public coordinates and calculated surface exposure; zero model submissions.",
        )
        for h, content in ((raw_hash, raw), (target_hash, target)):
            db.execute("INSERT OR IGNORE INTO assets VALUES (?,?)", (h, content))
        db.execute(
            "UPDATE campaigns SET state=? WHERE id=?", (json.dumps(current), key)
        )
    return store.get(key)


def diagnostic_protocol(store, key, settings):
    """Explicit prospective measurements, no unearned selection or functional claim."""
    from .case_spec import validate
    from .preparation import prepare_target
    from .providers import target_sequence

    state = store.get(key)
    evidence = state.get("evidence", {}).get("target-surface")
    if not evidence or not settings.get("hotspots"):
        return None
    definition = state["case"]["evidence"]["target-surface"]
    target, _ = prepare_target(store._asset(definition["asset"]), settings, evidence)
    _, residues, _, _, _ = read_pdb(target)
    chain = settings["chain"]
    binder = "A" if chain != "A" else "B"
    options = dict(recycling_steps=3, sampling_steps=50, step_scale=1.638)
    return validate(
        dict(
            version="new-target-diagnostic-v1",
            target_sha256=hashlib.sha256(target.encode()).hexdigest(),
            sources=[evidence["source"]],
            components=[
                dict(
                    id="target",
                    chain=chain,
                    sequence=target_sequence(target),
                    source_residues=[r for c, r in residues if c == chain],
                )
            ],
            binder_chain=binder,
            fold=dict(
                model="boltz-2.1", samples=3, chain_id=binder, model_options=options
            ),
            complex=dict(
                model="boltz-2.1",
                samples=3,
                model_options=options,
                target_msa="empty",
                binder_msa="empty",
            ),
            site=dict(
                role="diagnostic",
                policy_id="new-target-site-observation-v1",
                contact_angstrom=5.0,
                minimum_hotspot_hits=None,
                backbone_rmsd_max=None,
                iptm_min=None,
                aggregation="all_samples",
            ),
            occlusion=dict(
                role="not_applicable",
                reason="Not evaluated in this initial diagnostic pilot; functional blocking remains an untested campaign requirement.",
            ),
            panel=dict(
                role="not_applicable",
                reason="Not evaluated in this initial diagnostic pilot; no conformational selectivity or breadth claim is supported.",
            ),
            selection=dict(
                authority="diagnostic_only",
                receipt="New-target diagnostic pilot shown in the exact run approval.",
                limit=2,
                rank_order=["id_asc"],
            ),
        )
    )
