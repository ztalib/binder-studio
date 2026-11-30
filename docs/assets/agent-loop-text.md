# Binder Studio diagram text

Edit the wording below, keeping the section headings. In each box section, the first line is the box title; subsequent lines are body text. Line breaks are the current image line breaks. Send back edited sections or describe a layout change; longer text may need a layout adjustment.

Regenerate the SVG with `python scripts/draw_architecture.py` from the repository root. Refresh the PNG with `magick -background none docs/assets/agent-loop.svg docs/assets/agent-loop.png`.

## eyebrow

BINDER STUDIO / HOW THE LOOP WORKS

## title

From a proposed experiment to an inspectable decision

## subtitle

One campaign engine. Two interfaces. Every round retains its inputs, evidence and limits.

## researcher

Researcher · UI or notebook
Set target, controls and limits
Inspect evidence; approve one plan
Continue, revise or stop

## adviser

AI adviser · propose, audit, review
Reads supplied sources and saved scientific evidence
Proposes exact settings and a testable next experiment
A separate audit checks the proposal before it becomes actionable

## ask

ask

## plan

plan

## engine

Campaign engine · execution authority
Validate the approved plan · reserve budget · freeze case settings
Submit bounded jobs · retain request identity · recover interrupted work
Both interfaces use these same operations and saved records

## approval

explicit approval

## rfdiffusion

NVIDIA · RFdiffusion
Generate binder backbones
Condition on target/hotspots

## proteinmpnn

Local · ProteinMPNN
Design amino-acid sequences
Keep backbone provenance

## boltz

Boltz
Predict binder folding
Predict target–binder complexes

## execution

approved scientific execution

## af3

Optional · AlphaFold 3
Separate enablement
Prediction and lifecycle checks

## assessment

Assess candidates against the frozen case
Folding and site-placement checks; explicit pass / reject / hold
Occlusion and target panels only when the case supplies them
Retain raw measurements, controls and missing evidence

## evidence

Saved evidence · one shared workspace
Structures · sequences · all samples · stage decisions
Settings · source hashes · reservations · request receipts
UI and notebook inspect the same campaign

## review

Review → propose the next experiment
Results return to the adviser and researcher; a recommendation does not
authorize another round. New execution needs explicit approval.

## footer

MBP demo: actual saved results, read-only, no API keys. AF3 is optional; panel discovery remains incomplete.
