# Configuration

No keys are required for the saved demo. For live work, enter keys in **More → Settings**, or, if you do not already have `.env`, copy `.env.example` to `.env` and fill it in locally. Start both interfaces from the checkout root. Never paste keys into notebook cells, commit them or include them in screenshots.

| Variable | Meaning |
|---|---|
| `OPENAI_API_KEY` | New adviser requests |
| `NVIDIA_API_KEY` | Hosted RFdiffusion generation |
| `BOLTZ_API_KEY` | Hosted folding and complex predictions |
| `STUDIO_WORKSPACE` | Campaign directory, default `.studio`; example file uses `.studio-live` |
| `STUDIO_AGENT_CONFIG` | Optional explicit model-profile JSON path |
| `STUDIO_DEMO_WORKSPACE` | Alternate location used by the saved-demo notebook |
| `PROTEINMPNN_ROOT` | Optional custom installation override; leave unset after standard `./run.sh setup` |
| `STUDIO_TIMEZONE` | IANA timezone for new campaign labels, default UTC |

The UI loads `.env` from its working directory. The supplied notebooks also check the checkout root when launched from `notebooks/`. Exported environment values take precedence over `.env`; restart a server/kernel after changing keys. Values are literal: shell commands and `${...}` expansion are not evaluated. Quote values containing spaces.

Keys entered through the UI Settings form update that server process only; they do not update `.env` or a separate notebook kernel. Use `.env` or the same shell exports for both interfaces when sharing credentials.

## Workspace and model profile

The workspace contains the campaign database, run artifacts, agent records and local configuration. The UI's explicit `--workspace` wins over `STUDIO_WORKSPACE`. The notebook must point to the same directory; use an absolute path when launching from different directories.

Default model settings are copied once into `<workspace>/config/`. They remain user-editable; the application never writes into installed package resources. `agent.json` declares model name, input/output prices, context/output limits, per-call reservation, maximum calls, time window and campaign cap. `folding.json` declares the prediction protocol. `science-cases.json` points to available case instruments.

The shipped OpenAI profile is a recorded starting configuration, not a guarantee of current provider pricing. Verify access and token prices for your chosen model before enabling live calls. Provider availability, entitlements and prices can change independently of this package.

## Budgets and execution

A case's proposed budget is not approval. Review the exact panel and worst-case allowance before accepting. Reservations persist across failed calls, unknown outcomes, restarts and follow-ups. They are conservative accounting, not reconciled invoices. Raising a cap requires an explicit action; it must not erase prior spending.

**Edit budget**, beside the campaign limit in Target, Design plan and the launch preview, changes only the cumulative ceiling. It can keep or increase the limit; prior approvals and reservations remain counted. It neither grants execution nor renews AI review permission. Changes are blocked while scientific work or an AI review is active.

Use **Renew AI review permission** in Settings when the AI call allowance or permission window is exhausted. A missing AI key instead needs **Open connections**; a shortage under the campaign ceiling needs **Edit budget**. **Before you run** checks tools and configured keys before execution approval; run `./run.sh setup` and **Recheck installation** for missing local dependencies.

A saved demo workspace has `DEMO.json`. Both engine and HTTP mutations refuse execution there, and background workers remain idle. Create a separate live workspace to run a new campaign.
