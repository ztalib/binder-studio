# Troubleshooting

| Symptom | Check |
|---|---|
| Missing ProteinMPNN or PyTorch | Run `./run.sh setup` in this checkout, then **Recheck installation**. The standard install needs no `PROTEINMPNN_ROOT` |
| Missing `gemmi`, NumPy or notebook module | Activate the intended venv and install `.[demo]`; tests require `.[dev]` |
| Wrong notebook environment | Select Binder Studio kernel; print `sys.executable` and compare with the UI's Python |
| Empty campaign list | Check the workspace path; notebook and server may be reading different folders |
| Demo import refuses existing folder | Use a new empty directory; the importer deliberately never overwrites |
| Saved demo refuses a control/action | Expected: start a separate live workspace for new work |
| API keys work in UI but not notebook | UI-entered values are process-local; use shared `.env`/exports and restart the kernel |
| Environment changes not picked up | Existing process environment wins; restart after editing `.env` |
| Missing model profile | Use the default workspace config or supply a valid `STUDIO_AGENT_CONFIG` |
| Invalid provider credentials/entitlement | Check the provider account directly; do not repeatedly submit scientific work to test a key |
| Unknown provider outcome | Preserve the saved request identity/reservation and reconcile before replacement |
| No proposal can run | Inspect missing evidence, current proposal identity, cap, request allowance and deadline |
| Can't bind localhost | The host/security environment may disallow local listeners; test on an ordinary local terminal |
| 3-D viewer errors | Install the scientific extra, confirm artifact hashes, inspect whether all samples completed |

Logs and state live in the selected workspace. Before sharing diagnostics, remove keys, account/resource identifiers, temporary download URLs and personal paths. Never upload the entire local workspace as a generic bug report.
