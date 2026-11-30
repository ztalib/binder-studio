# Run a new campaign

Complete [installation](installation.md) and [configuration](configuration.md) first. Saved demo workspaces are read-only. New executions use their own workspace and budget.

```sh
./run.sh setup
./run.sh new
```

Open http://127.0.0.1:8766. The launcher creates `.studio-live` on first use and reopens it afterward. Configure provider keys through **More → Settings**, or use the local `.env` file described in [configuration](configuration.md). Setup and startup make no paid model calls.

## UI path

1. **Campaign brief:** choose **New campaign**, keep **My own target (start here)** under **Starting point**, enter a name and objective, then **Save and choose target**. The synthetic walkthrough is an engineering fixture, not a campaign choice. To explore recorded results, use the separate [saved MBP demo](mbp-demo.md).
2. **Target:** confirm the suggested primary PDB ID and protein chain, then **Import target structure**. Inspect the downloaded coordinates under **Inspect sources**. Choose **Prepare design plan** for a bounded adviser request using supplied sources; it does not search the web or start binder generation. A missing AI key links to **Open connections**.
3. **Design plan:** inspect the target construct, mapped hotspots, binder length, seed, backbone count, sequences and applicable scientific stages. Start small (one backbone and two sequences for a first diagnostic round). **Save only** does not execute it. Check **Before you run** and resolve missing tools or keys. Select **Review and start**, inspect the request/allowance preview, then **Approve and start round** to authorize one bounded round and its results review. The engine may reject a panel that exceeds remaining limits.
4. **Run:** follow the expanded scientific stages: generation, sequence design, independent folding, complex prediction and case-defined assessment. Rejections and missing samples remain visible.
5. **Results:** compare raw evidence, controls and the proposed next experiment. Accepting another round needs a separate approval. Discussion does not replace the saved plan.

Use **Edit budget** next to the campaign limit in Target, Design plan or the launch preview. This keeps or increases the cumulative ceiling without renewing AI permission or starting a run. **Renew AI review permission** is a separate action in Settings. Returning from Settings or the budget editor preserves your campaign and plan.

For a prepared reference case, choose **MBP · reference and controls** under Starting point and use **Load case evidence** in Target. This imports local reference evidence, not new predictions. The equivalent optional command-line initializer is `python -m binder_studio.workspace --workspace .studio-live --case mbp --name 'My MBP pilot'`, run from the activated environment. Do not use the MBP initializer for another target or repeatedly initialize unless you want separate campaigns.

## Notebook path

Open `notebooks/manual.ipynb` with the Binder Studio kernel. Set `STUDIO_WORKSPACE=.studio-live` in `.env` (or export it) to match `./run.sh new`; without a setting, the notebook defaults to `.studio`. Confirm the printed workspace and campaign ID. Choose it explicitly if several campaigns exist. Every execution flag starts `False`.

Analyze/recommend is a paid model operation. Select and save the exact returned proposal ID. To execute, supply `PROPOSAL_ID`, the current `EXPECTED_CAMPAIGN_CAP_USD` and run duration, then enable `EXECUTE_PLAN` for that reviewed panel. The engine performs the same authorization as the UI.

After approval, enable the notebook-only observer to advance that run without a UI server. It is bounded to ten minutes of observation; provider requests remain constrained by the approved run deadline. If observation ends while work is running, inspect its saved state and continue observation without creating a new run. Do not blindly rerun the recommendation/approval cells.

Launch the UI afterward against exactly the same directory. The run ID, candidate identities, stage decisions and artifact hashes should match. Either interface can inspect the work; start with one active executor while learning the workflow.

## Stop and recovery

Stop further submissions prevents new work at the next checkpoint; it does not guarantee cancellation of a request already accepted by a provider. Restarting the UI reopens persisted state. Unknown outcomes retain their request identity and reservation; reconcile them using the saved recovery controls, rather than submitting a replacement blindly.

To stop the local server, use `./run.sh stop` (or `./run.sh stop --port 8778` for a custom port). This retains saved work but does not cancel provider jobs. For updates, stop the server, run `git pull --ff-only`, `./run.sh setup`, then `./run.sh new`, and refresh the browser.

The initial case imports local reference steps independently of design rounds. Their counts are not interchangeable. AF3 is not part of automatic execution; see [AF3](af3.md).
