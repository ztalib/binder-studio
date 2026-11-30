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

## Get provider keys for live work

The saved demo needs no keys. For live generation and predictions, create your own provider accounts:

| Provider | Where to get access | Studio setting |
|---|---|---|
| NVIDIA RFdiffusion | Sign in or register on the [RFdiffusion model page](https://build.nvidia.com/ipd/rfdiffusion), then choose **Get API Key**. | `NVIDIA_API_KEY` |
| Boltz hosted predictions | Start with the [Boltz API quickstart and console signup](https://api.boltz.bio/docs/api/), then follow the [API-key authentication guide](https://api.boltz.bio/docs/api/guides/authentication/). | `BOLTZ_API_KEY` |

Enter each key in **More → Settings**, or set the matching variable in your local `.env` for both the UI and notebook. Studio uses the hosted Boltz API; installing a local Boltz model does not configure this connection. New adviser calls also need the `OPENAI_API_KEY` listed above.

Check provider access, available credits, billing and rate limits before running. Studio's campaign budget does not purchase provider credits or change provider account limits.

## Optional Google Cloud / AlphaFold 3

Google Cloud and AF3 are not required for the saved demo or the standard MBP loop. AF3 is separately enabled; its complete selection-to-review workflow in the updated UI loop is not yet qualified.

This integration needs your own Google Cloud project with billing, appropriate permissions, [Application Default Credentials](https://cloud.google.com/docs/authentication/provide-credentials-adc), model access and regional accelerator quota. It does not use a single `AF3_API_KEY`, and no cloud credentials, model access or deployment resources are bundled with Studio.

Follow the [optional AF3 setup and readiness guide](af3.md) before preparing a deployment. It covers the read-only readiness check, separately approved deployment plan and shutdown checks. Cloud deployment can incur charges independently of prediction requests; Studio's internal budget is not a hard cloud billing cutoff.

## Workspace and model profile

The workspace contains the campaign database, run artifacts, agent records and local configuration. The UI's explicit `--workspace` wins over `STUDIO_WORKSPACE`. The notebook must point to the same directory; use an absolute path when launching from different directories.

Default model settings are copied once into `<workspace>/config/`. They remain user-editable; the application never writes into installed package resources. `agent.json` declares model name, input/output prices, context/output limits, per-call reservation, maximum calls, time window and campaign cap. `folding.json` declares the prediction protocol. `science-cases.json` points to available case instruments.

The shipped OpenAI profile is a recorded starting configuration, not a guarantee of current provider pricing. Verify access and token prices for your chosen model before enabling live calls. Provider availability, entitlements and prices can change independently of this package.

## Budgets and execution

A case's proposed budget is not approval. Review the exact panel and worst-case allowance before accepting. Reservations persist across failed calls, unknown outcomes, restarts and follow-ups. They are conservative accounting, not reconciled invoices. Raising a cap requires an explicit action; it must not erase prior spending.

**Edit budget**, beside the campaign limit in Target, Design plan and the launch preview, changes only the cumulative ceiling. It can keep or increase the limit; prior approvals and reservations remain counted. It neither grants execution nor renews AI review permission. Changes are blocked while scientific work or an AI review is active.

Use **Renew AI review permission** in Settings when the AI call allowance or permission window is exhausted. A missing AI key instead needs **Open connections**; a shortage under the campaign ceiling needs **Edit budget**. **Before you run** checks tools and configured keys before execution approval; run `./run.sh setup` and **Recheck installation** for missing local dependencies.

A saved demo workspace has `DEMO.json`. Both engine and HTTP mutations refuse execution there, and background workers remain idle. Create a separate live workspace to run a new campaign.
