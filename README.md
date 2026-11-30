# Binder Studio

An experimental workbench for **iterative protein-binder design**. Use a browser or Python notebook to prepare experiments, inspect predicted structures, understand candidate decisions and review the next proposed round.

**Start with the real MBP/off7 demonstration.** Six recorded design rounds, known-binder controls, saved predictions and an AI-proposed follow-up. No API keys or paid compute required to explore it.

![The agent and scientific execution loop](docs/assets/agent-loop.svg)

The adviser proposes and audits a plan. The campaign engine validates approval, reserves the budget, runs the scientific tools and records evidence. A new recommendation does not automatically authorize another experiment. [How the loop works](docs/architecture.md).

## Try the saved MBP demo

macOS or Linux, **Python 3.11 or 3.12** and Git. Start from the root of your fresh clone. Windows is not currently supported (`fcntl` is used for process locks).

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[demo]'
python -m binder_studio.demo --workspace .studio-demo
python -m binder_studio.web --workspace .studio-demo --port 8766
```

Open **http://127.0.0.1:8766**. Choose the saved MBP campaign, then **Review**. Inspect round 6, candidate 2, and **View protein**. Earlier rounds and controls remain available. The banner identifies this workspace as read-only; pending historical proposals cannot execute.

The last round has four candidates, one computational shortlist and three site-placement rejections. The shortlisted candidate reaches one of seven selected target residues across samples, versus six for the matched off7 control. **This is a minimum computational screen, not measured binding.** [Demo guide and expected results](docs/mbp-demo.md).

Stop the server with Ctrl+C. Reopening the workspace reuses the same saved evidence. To re-import, choose a new empty directory; existing campaigns are never overwritten.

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
