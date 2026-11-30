# Define another case

For a first single-protein diagnostic pilot, use **New campaign → My own target**. Write the full objective (up to 8,000 characters), choose **Save and choose target**, and import a public PDB ID in **Target**. Choose a protein chain if the structure has several. Prepared residue IDs are consecutive; the original author IDs and missing residues are saved and displayed. The adviser selects from calculated exposed residues; these are proposals, not proven binding sites. No measured-control or selectivity claims are created automatically.

A notebook can use `binder_studio.workspace.create_target_campaign(workspace, objective, name="My experiment", accession="1ABC", chain="A")` with its actual public accession and target chain. This uses the same importer as the browser.

Use the full case contract below for controls, multicomponent targets or specialized assessment.

Use `examples/mbp/` as a concrete schema example, not as universal biological defaults. The engine should work with every example removed.

A case directory contains:

- `case.json`: objective, local reference rounds, source assets, chain roles, measured control context and proposed design defaults.
- Referenced structures: hash-checked inputs whose chain/residue mapping must be explicit.
- `science.json`: target components, binder chain, prediction protocol, applicable site/occlusion/panel checks and prospective selection authority.
- Optional reference/matched-control/variant/AF3 protocol JSON files: explicit constructs, seeds, measurements and interpretation.

Case settings define the biology. Shared code must not hardcode MBP-specific thresholds or target residue numbers. Preserve source numbering and map components explicitly. Register a new scientific instrument in the workspace's `config/science-cases.json` with a path to its `science.json`.

Use `python -m binder_studio.workspace --workspace .studio-custom --case /absolute/path/to/case.json` for local reference import. Use `--cases /absolute/path/to/cases` on the UI to discover sibling case folders.

Validate with `binder_studio.case_spec.validate` and a bounded fixture before any paid submission. Freeze controls and grading before an experiment; future policy revisions must not rewrite historical results. Missing required samples hold a decision; not-applicable stages are explicit.

The current UI preparation flow is primarily exercised on the single-target MBP case. Multicomponent assessment/runner support exists, but a new multicomponent UI campaign requires its own acceptance checks. Sourced panel discovery is not yet supplied as a complete workflow.
