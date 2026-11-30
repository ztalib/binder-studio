# Configuration

No keys are required for the saved demo. For live work, copy `.env.example` to `.env`, enter your own keys locally, and start both interfaces from the checkout root. Never paste keys into notebook cells, commit them or include them in screenshots.

| Variable | Meaning |
|---|---|
| `OPENAI_API_KEY` | New adviser requests |
| `NVIDIA_API_KEY` | Hosted RFdiffusion generation |
| `BOLTZ_API_KEY` | Hosted folding and complex predictions |
| `STUDIO_WORKSPACE` | Campaign directory, default `.studio`; example file uses `.studio-live` |
| `STUDIO_AGENT_CONFIG` | Optional explicit model-profile JSON path |
| `STUDIO_DEMO_WORKSPACE` | Alternate location used by the saved-demo notebook |
| `PROTEINMPNN_ROOT` | Override the local ProteinMPNN installation location |
| `STUDIO_TIMEZONE` | IANA timezone for new campaign labels, default UTC |

The UI loads `.env` from its working directory. The supplied notebooks also check the checkout root when launched from `notebooks/`. Exported environment values take precedence over `.env`; restart a server/kernel after changing keys. Values are literal: shell commands and `${...}` expansion are not evaluated. Quote values containing spaces.

Keys entered through the UI Settings form update that server process only; they do not update `.env` or a separate notebook kernel. Use `.env` or the same shell exports for both interfaces when sharing credentials.

## Workspace and model profile

The workspace contains the campaign database, run artifacts, agent records and local configuration. The UI's explicit `--workspace` wins over `STUDIO_WORKSPACE`. The notebook must point to the same directory; use an absolute path when launching from different directories.

Default model settings are copied once into `<workspace>/config/`. They remain user-editable; the application never writes into installed package resources. `agent.json` declares model name, input/output prices, context/output limits, per-call reservation, maximum calls, time window and campaign cap. `folding.json` declares the prediction protocol. `science-cases.json` points to available case instruments.

The shipped OpenAI profile is a recorded starting configuration, not a guarantee of current provider pricing. Verify access and token prices for your chosen model before enabling live calls. Provider availability, entitlements and prices can change independently of this package.

## Budgets and execution

A case's proposed budget is not approval. Review the exact panel and worst-case allowance before accepting. Reservations persist across failed calls, unknown outcomes, restarts and follow-ups. They are conservative accounting, not reconciled invoices. Raising a cap requires an explicit action; it must not erase prior spending.

A saved demo workspace has `DEMO.json`. Both engine and HTTP mutations refuse execution there, and background workers remain idle. Create a separate live workspace to run a new campaign.
