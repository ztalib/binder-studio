# Installation

Use macOS or Linux with Git and Python 3.11 or 3.12. Python 3.13/3.14 and Windows are outside the current support target. The pinned scientific packages are deliberately shared across demo and test environments.

## Standard live installation

From the clone's root:

```sh
./run.sh setup
./run.sh new
```

`setup` creates `.venv` when absent, installs the scientific packages, Jupyter and PyTorch, and downloads ProteinMPNN code and one weight file from a pinned upstream revision. Their license and fingerprints accompany the installation. Run it once per checkout or again to repair missing dependencies. A standard installation needs no `PROTEINMPNN_ROOT`; set that variable only when deliberately using another installation. The runner uses the same Python interpreter for local ProteinMPNN. The installer chooses the package registry's default PyTorch build; custom accelerator builds remain an advanced installation choice.

Setup does not start the app, a campaign or a provider job. `new` opens an empty workspace on first use and reopens saved campaigns afterward. Configure keys in **More → Settings**. **Before you run** lists missing local tools and keys; after repair, select **Recheck installation**. Key presence does not verify provider access or balances. Missing prerequisites prevent execution approval while preserving the saved plan.

The launcher selects this checkout's `.venv` automatically; shell activation is not needed for `./run.sh`. Stop it with `./run.sh stop`. See the [README update sequence](../README.md#reopen-your-workspace) for pulling changes and reopening saved work.

## Smaller saved-demo-only installation

If you only want to inspect saved predictions without installing the live sequence designer:

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[demo]'
./run.sh demo
```

`demo` installs scientific structure readers and Jupyter. The basic package can open the application and inspect local reference records without those extras, but the 3-D prediction viewer and full demo notebook require `demo`. Missing live tools or keys do not prevent read-only demo inspection. To run your own campaign later, use `./run.sh setup` and `./run.sh new`.

## Development and packaging

For development:

```sh
python -m pip install -e '.[demo,dev,control]'
python -m playwright install chromium
python -m ipykernel install --prefix .venv --name binder-studio --display-name 'Binder Studio'
```

Use the same Python environment for the UI and Jupyter: `./run.sh` selects `.venv`, while direct Python/Jupyter commands need `source .venv/bin/activate`. After installation, the wheel includes defaults, cases, notebook files and the MBP demo; imports do not depend on your shell being inside the checkout. Source checkout is the recommended first-use path because the notebooks and setup scripts are easy to find.

Build a distributable with `python -m build`. For a wheel-only install, locate bundled examples/notebooks with:

```sh
python -c 'from binder_studio.environment import resources; print(resources())'
```

The package never includes local `.studio*` workspaces, credentials or the development virtual environment.
