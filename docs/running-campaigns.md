# Run a new campaign

Complete [installation](installation.md) and [configuration](configuration.md) first. Saved demo workspaces are read-only. New executions use their own workspace and budget.

```sh
source .venv/bin/activate
cp .env.example .env
# Edit .env locally with your credentials. Do not paste them into this document.
python -m pip install -e '.[demo,live,science,control]'
python -m pip install torch
python scripts/setup_mpnn.py
python -m binder_studio.workspace --workspace .studio-live --case mbp --name 'My MBP pilot'
python -m binder_studio.web --workspace .studio-live --port 8766
```

The initialization command imports public local reference evidence only: zero model calls and zero predictions. If you prefer, create a campaign from New campaign in the UI and import its reference steps there. Do not repeatedly initialize unless you want separate campaigns.

For a new protein target, use **New campaign → My own target** instead of the MBP initialization command above. Save your objective, then import the primary PDB ID and chain in Discover. Do not run the MBP initializer for another target.

## UI path

1. **Discover:** inspect source structures and controls. Analyze target makes a bounded adviser request using supplied sources; it does not search the web.
2. **Plan:** inspect the exact target construct, hotspots, binder length, seed, backbone count, sequences and applicable scientific stages. Start small (one backbone and two sequences for the first connectivity test). Save plan only does not execute it.
3. **Start this round:** inspect its exact request/allowance preview. Explicitly approve one bounded round and its results review under the displayed campaign cap. The engine may reject a panel that exceeds its remaining request/time/cost limits.
4. **Run:** watch generation, sequence design, independent folding, complex prediction and case-defined assessment. Rejections and missing samples remain visible.
5. **Review:** compare raw evidence, controls and the proposed next experiment. Accepting a new round needs a separate approval. Discussion does not replace a validated plan.

## Notebook path

Open `notebooks/manual.ipynb` with the Binder Studio kernel. It uses `STUDIO_WORKSPACE` from `.env`; confirm the printed campaign ID. Choose it explicitly if several campaigns exist. Every execution flag starts `False`.

Analyze/recommend is a paid model operation. Select and save the exact returned proposal ID. To execute, supply `PROPOSAL_ID`, the current `EXPECTED_CAMPAIGN_CAP_USD` and run duration, then enable `EXECUTE_PLAN` for that reviewed panel. The engine performs the same authorization as the UI.

After approval, enable the notebook-only observer to advance that run without a UI server. It is bounded to ten minutes of observation; provider requests remain constrained by the approved run deadline. If observation ends while work is running, inspect its saved state and continue observation without creating a new run. Do not blindly rerun the recommendation/approval cells.

Launch the UI afterward against exactly the same directory. The run ID, candidate identities, stage decisions and artifact hashes should match. Either interface can inspect the work; start with one active executor while learning the workflow.

## Stop and recovery

Stop further submissions prevents new work at the next checkpoint; it does not guarantee cancellation of a request already accepted by a provider. Restarting the UI reopens persisted state. Unknown outcomes retain their request identity and reservation; reconcile them using the saved recovery controls, rather than submitting a replacement blindly.

The initial case imports local reference steps independently of design rounds. Their counts are not interchangeable. AF3 is not part of automatic execution; see [AF3](af3.md).
