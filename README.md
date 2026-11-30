# Binder Studio

An experimental workbench for **iterative protein-binder design**. Use a browser or Python notebook to prepare experiments, inspect predicted structures, understand candidate decisions and review the next proposed round.

**Start with a new workspace for your own experiments**, or explore the included MBP/off7 demonstration with six recorded design rounds, controls and saved predictions.

![The agent and scientific execution loop](docs/assets/agent-loop.svg)

The adviser proposes and audits a plan. The campaign engine validates approval, reserves the budget, runs the scientific tools and records evidence. A new recommendation does not automatically authorize another experiment. [How the loop works](docs/architecture.md).

## Install

Use macOS or Linux, **Python 3.11 or 3.12**, and Git. Windows is not currently supported (`fcntl` is used for process locks). Clone the repository into a new folder and run the following from its root:

```sh
git clone https://github.com/ztalib/binder-studio.git
cd binder-studio
./run.sh setup
```

`setup` creates this checkout's Python environment and installs the live tools, including PyTorch and the pinned ProteinMPNN code and weights. Run it once per checkout; it can also repair a partial installation. It does not start the app or submit a provider job. Provider keys are configured separately in Settings.

For a smaller saved-demo-only installation, see [installation options](docs/installation.md). Existing checkouts can run `git pull --ff-only` followed by `./run.sh setup` when dependencies change.

## Open a new workspace

```sh
./run.sh new
```

Open **http://127.0.0.1:8766**. On first use, Studio creates an empty workspace at `.studio-live`. Choose **New campaign**, keep **My own target**, and describe what the binder should bind, do and avoid. Choose **Save and choose target**, then in **Target** confirm the suggested PDB ID and protein chain and select **Import target structure**. Studio supports PDB and mmCIF downloads, preserves the original residue mapping and calculates exposed residues. No JSON or reference binder is needed. Opening the empty workspace requires no API keys. Before asking the adviser or running predictions, follow [configuration](docs/configuration.md) and [the live walkthrough](docs/running-campaigns.md) for credentials, provider dependencies and budget approval.

The same workspace is accessible from `notebooks/manual.ipynb` after setup. Set `STUDIO_WORKSPACE=.studio-live` in `.env` or your shell so the notebook opens the same campaigns and results.

### Reopen your workspace

Stop the server with **Control+C**, or from another terminal in the checkout:

```sh
./run.sh stop
```

This finds the server PID on port 8766 and stops it, retaining saved campaigns and results. For a custom port, use `./run.sh stop --port 8778`. It refuses to stop an unrelated program. On Linux, install `lsof` if it is missing. Stopping the server does not cancel work already submitted to a provider; use **Stop further submissions** in the app first when a batch is active.

To update and reopen your workspace:

```sh
git pull --ff-only
./run.sh setup
./run.sh new
```

`git pull --ff-only` updates without creating a merge commit; it stops if local and remote history have diverged. `./run.sh new` creates `.studio-live` on first use and reopens it on subsequent visits. For another empty workspace, use `./run.sh new --workspace .studio-project-2` with an unused path. Both modes accept `--port 8767` to use another port. The script uses the checkout’s `.venv` when available. Refresh the browser after switching workspaces.

## Explore the saved MBP demo

The demo is an optional, read-only workspace with saved results. Exploring it requires no API keys or paid compute. Stop any UI server already using port 8766 before switching workspaces.

### Open the demo

From the checkout root:

```sh
./run.sh demo
```

The launcher imports the demo on first use and reopens it on subsequent visits. Existing unrelated folders are rejected. To import another copy, use `./run.sh demo --workspace .studio-demo-2` with an unused path.

### Reopen an imported demo

```sh
./run.sh demo
```

Open **http://127.0.0.1:8766**. Confirm the read-only demo banner, choose the saved MBP campaign, then **Results**. Inspect round 6, candidate 2, and **View protein**. Earlier rounds and controls remain available.

The last round has four candidates, one computational shortlist and three site-placement rejections. The shortlisted candidate reaches one of seven selected target residues across samples, versus six for the matched off7 control. **This is a minimum computational screen, not measured binding.** [Demo guide and expected results](docs/mbp-demo.md).

## Open the same demo in a notebook

In a second terminal at the checkout root:

```sh
source .venv/bin/activate
python -m ipykernel install --prefix .venv --name binder-studio --display-name 'Binder Studio'
python -m jupyterlab notebooks/mbp_demo.ipynb
```

Select the **Binder Studio** kernel and **Run All**. This reads `.studio-demo`; the UI server need not be running. If you imported elsewhere, set `STUDIO_DEMO_WORKSPACE` to that directory's absolute path before starting Jupyter. No execution flag or API key is needed.

## Run a new experiment

Follow **Campaign brief → Target → Design plan → Run → Results**. Navigation and page titles match. Each step explains its next action; the detailed scientific pipeline expands in Run. **Before you run** shows missing local tools and configured keys. Use **Recheck installation** after setup. Missing prerequisites prevent run approval, while the brief and plan remain saved.

Choose **Edit budget** next to the campaign limit in Target, Design plan or the launch preview. This changes only the cumulative ceiling, without renewing AI permission or starting work. Settings also exposes the budget and a separate **Renew AI review permission** action. Existing approvals and reservations are retained; budget edits can keep or increase the current ceiling.

For your own target, import the structure in **Target**, then choose **Prepare design plan**. The adviser proposes and audits an initial design panel. Inspect its target, mapped hotspot residues, batch size and limitations in **Design plan** before selecting **Review and start** and then **Approve and start round**. The first custom-target pilot is **diagnostic only**: it measures folding and site placement, and cannot establish functional blocking, conformational selectivity, novelty or measured binding. Specialized comparison panels still require a prepared case.

Create a **separate live workspace**, install the provider dependencies and configure your own credentials. Start with one backbone and two sequences in an explicitly budgeted diagnostic round. Follow [the live walkthrough](docs/running-campaigns.md) in either the UI or `notebooks/manual.ipynb`; both call the same engine. The notebook can advance an approved round without a browser server.

API keys: OpenAI for new adviser calls, NVIDIA for RFdiffusion generation, Boltz for folding/complex predictions. ProteinMPNN runs locally; `./run.sh setup` installs PyTorch and downloads its pinned code and weights. AF3 has a separate optional setup and is not needed for the MBP demo.

## Current scope

| Capability | State |
|---|---|
| Real saved MBP campaign, all six design rounds | Included; offline and read-only |
| Local reference inspection and controls | Included |
| RFdiffusion → ProteinMPNN → independent folding → complex prediction → case-defined assessment | Implemented; live execution needs credentials and approval |
| AI discussion, proposed experiment and proposal audit | Implemented; uses configured OpenAI model and limits |
| Occlusion and target-panel assessment operations | Available when explicitly defined by a prepared case; not evaluated in this MBP demo |
| Sourced breadth/selectivity panel discovery | Incomplete |
| Optional AF3 | Separate lifecycle runner; updated-loop end-to-end qualification remains incomplete |
| Measured binding or wet-lab validation of new designs | Not established |

This is an experimental alpha. A passing software test does not validate a new binder. [Interpreting results](docs/interpreting-results.md).

## Documentation

- [Installation and environment](docs/installation.md)
- [Keys, models, workspace and budget configuration](docs/configuration.md)
- [MBP demo and expected results](docs/mbp-demo.md)
- [Run, review, stop and resume a campaign](docs/running-campaigns.md)
- [Define another case](docs/creating-cases.md)
- [Architecture and agent loop](docs/architecture.md)
- [Optional AF3](docs/af3.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Development and release acceptance](docs/development.md)
- [Sources and third-party attribution](NOTICE)

The Python package is `binder_studio/`; the repository is `binder-studio`. No private research checkout is required. Project source is available under the [MIT License](LICENSE). Third-party licenses and service terms are described in [NOTICE](NOTICE).
