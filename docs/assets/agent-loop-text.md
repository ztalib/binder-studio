# Binder Studio diagram text

Each section contains a title followed by the lines or labeled fields shown in its box. Edit wording here and regenerate with `python scripts/draw_architecture.py`. Longer text is wrapped automatically. Render the PNG with `magick -background none docs/assets/agent-loop.svg docs/assets/agent-loop.png`.

## heading
How Binder Studio works
Define an experiment, design candidates, evaluate predictions, and choose the next step.

## ui
Browser UI
Set up experiments, inspect structures, review and approve plans.

## notebook
Python notebook
Configure experiments, execute approved steps, and inspect the same results.

## shared
Two interfaces. One engine. The same campaigns and saved evidence.

## define
1. Define the experiment
Input: Target, binding site, reference evidence and constraints.
User: Select the case, goals, controls and limits.
Studio: Load the case and check required inputs.
Output: A configured case ready for planning.

## plan
2. Propose and audit a plan
Input: Case, user instructions and previous results.
Studio: Propose specific settings and a rationale; separately audit the proposal.
Output: An experiment plan and audit findings.
User: Revise, approve or stop.

## launch
3. Launch the approved experiment
Input: Approved plan and execution limits.
Studio: Validate the plan, reserve the allowance, save settings and coordinate tools.
Output: A tracked experiment with progress and saved results.
User: Monitor progress or request a stop. Approved tool steps proceed automatically.

## rfdiffusion
4. Generate backbones
RFdiffusion via NVIDIA
Input: Target structure, hotspots and design settings.
Studio: Generate candidate binder backbones.
Output: Proposed 3-D binder structures.
User: Inspect if needed; successful outputs advance.

## proteinmpnn
5. Design sequences
ProteinMPNN
Input: Binder backbones and sequence settings.
Studio: Propose amino-acid sequences for each backbone.
Output: Sequences linked to their designed structures.
User: Inspect if needed; successful outputs advance.

## boltz
6. Predict structures
Boltz
Input: Candidate sequences and target protein.
Studio: Predict binder folds and target–binder complexes.
Output: Structures, confidence and interface geometry.
User: Inspect if needed; evidence advances to assessment.

## assess
7. Assess candidates
Input: Predictions, controls and predefined criteria.
Studio: Apply checks, record pass/reject/hold decisions and flag missing evidence.
Output: Candidate decisions with supporting measurements.
User: Inspect which candidates passed or failed, and why.

## review
8. Review and recommend
Input: Current results, earlier rounds and experiment goals.
Studio: Compare evidence and uncertainties; recommend a next step with rationale.
Output: A proposed action and expected learning.
User: Revise, approve or stop.

## branch-label
Choose the next step after review and approval

## iterate
A. Another design round
Input: What worked, failed or remains uncertain.
Studio: Propose changes to hotspots, backbones, sequences, temperature or other settings.
Output: A new plan with limits and expected learning.
User: Approve or revise. A new target starts a new case.
Flow: Return to planning.

## af3
B. AlphaFold 3 check
Input: Selected candidates and a question to investigate.
Studio: Prepare an AF3 panel; run through the separately configured, approved AF3 workflow.
Output: Additional structural evidence for review.
User: Assess whether to iterate or move toward testing.
Flow: Return to results review.

## wetlab
C. Propose a wet-lab set
Input: Qualified candidates, case criteria and testing capacity.
Studio: Propose unique candidates balancing predicted performance, diversity and learning.
Output: Sequences, ranking rationale and questions to test.
User: Finalize candidates and controls for experimental testing.
Flow: Experimental results can inform a future round.
