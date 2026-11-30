# Optional AlphaFold 3

AF3 is not required for the demo or the standard MBP loop. Current code provides a separate runner for request validation, deployment, prediction, saved-response scoring, lifecycle guard and shutdown. The updated UI loop's complete AF3 selection-to-review qualification remains incomplete.

Install `.[cloud,control,report]` in the environment used for these tools. You need your own Google project, application credentials, model entitlement, regional accelerator quota and an explicitly reviewed deployment plan. None are bundled. The generic CLI is:

```sh
python -m binder_studio.af3 --help
python scripts/check_af3_readiness.py --project YOUR_PROJECT --output .studio-live/af3-inventory.json
```

The inventory is read-only. Inspect `af3.py` plan validation and the public MBP `af3-test.json` before preparing a plan; do not copy a deployment identifier from another account. Start/guard/score/status/stop commands act on the reviewed plan folder. Starting a runner can allocate paid cloud resources and requires separate approval.

A local timer and an API request timeout do not guarantee a hard cloud billing cutoff. Undeployment is asynchronous. Confirm terminal operations and independent resource absence after shutdown. Treat lost responses as unknown outcomes until reconciled.

One earlier MBP/off7 smoke prediction failed reference-pose recovery despite returning output. The public `af3-control-result.json` retains that scientific limitation; it is not a qualification certificate. The saved six-round demo contains Boltz structures and does not include an AF3 deployment workspace.
