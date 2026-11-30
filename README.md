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
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[demo]'
```

If you already cloned the repository, start with the environment commands inside that checkout. The `demo` dependency extra installs the structure viewers and notebook dependencies. Installing it does not import a campaign.

## Open a new workspace

```sh
python -m binder_studio.web --workspace .studio-live --port 8766
```

Open **http://127.0.0.1:8766**. On first use, Studio creates an empty workspace at `.studio-live`. Choose **New campaign** to start your own experiment. Opening the empty workspace requires no API keys. Before asking the adviser or running predictions, follow [configuration](docs/configuration.md) and [the live walkthrough](docs/running-campaigns.md) for credentials, provider dependencies and budget approval.

The same workspace is accessible from `notebooks/manual.ipynb` after setup. Both interfaces use the same campaigns and results.

### Reopen your workspace

Stop the server with **Control+C**. To reopen it later, run these commands from the checkout root:

```sh
source .venv/bin/activate
python -m binder_studio.web --workspace .studio-live --port 8766
```

The workspace path determines what you open. Reusing `.studio-live` resumes its saved campaigns. For another empty workspace, choose an unused path, for example `--workspace .studio-project-2`.

## Explore the saved MBP demo

The demo is an optional, read-only workspace with saved results. Exploring it requires no API keys or paid compute. Stop any UI server already using port 8766 before switching workspaces.

### First-time demo import — run once

From the checkout root, with the environment active:

```sh
python -m binder_studio.demo --workspace .studio-demo && python -m binder_studio.web --workspace .studio-demo --port 8766
```

The server starts only after a successful import. The destination must be new or empty. If you see **“Choose a new empty workspace”**, that directory already contains files. For a previously imported demo, use the reopening command below. For another clean import, choose an unused path and use that same path for both commands.

### Reopen an imported demo

```sh
source .venv/bin/activate
python -m binder_studio.web --workspace .studio-demo --port 8766
```

Open **http://127.0.0.1:8766**. Confirm the read-only demo banner, choose the saved MBP campaign, then **Review**. Inspect round 6, candidate 2, and **View protein**. Earlier rounds and controls remain available.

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

Create a **separate live workspace**, install the provider dependencies and configure your own credentials. Start with a small, explicitly budgeted MBP round. Follow [the live walkthrough](docs/running-campaigns.md) in either the UI or `notebooks/manual.ipynb`; both call the same engine. The notebook can advance an approved round without a browser server.

API keys: OpenAI for new adviser calls, NVIDIA for RFdiffusion generation, Boltz for folding/complex predictions. ProteinMPNN runs locally and requires PyTorch plus separately downloaded code and weights. AF3 has a separate optional setup and is not needed for the MBP demo.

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
