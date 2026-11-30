# Installation

Use macOS or Linux with Git and Python 3.11 or 3.12. Python 3.13/3.14 and Windows are outside the current support target. The pinned scientific packages are deliberately shared across demo and test environments.

From the clone's root:

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[demo]'
```

`demo` installs scientific structure readers and Jupyter. The basic package can open the application and inspect local reference records without those extras, but the 3-D prediction viewer and full demo notebook require `demo`.

After installation, [open a new workspace](../README.md#open-a-new-workspace) or [import the saved demo once](../README.md#explore-the-saved-mbp-demo). Reopening either workspace only requires the web launch command.

For live predictions, also install:

```sh
python -m pip install -e '.[demo,live,science,control]'
python -m pip install torch
python scripts/setup_mpnn.py
```

ProteinMPNN code and one weight file download from a pinned upstream revision. Their license and fingerprints accompany the installation. Set `PROTEINMPNN_ROOT` for an existing explicit installation. PyTorch is installed separately because its platform/accelerator build depends on your machine. The current runner uses the same Python interpreter for local ProteinMPNN.

For development:

```sh
python -m pip install -e '.[demo,dev,control]'
python -m playwright install chromium
python -m ipykernel install --prefix .venv --name binder-studio --display-name 'Binder Studio'
```

Always start the UI and Jupyter from the same activated environment. After installation, the wheel includes defaults, cases, notebook files and the MBP demo; imports do not depend on your shell being inside the checkout. Source checkout is the recommended first-use path because the notebooks and setup scripts are easy to find.

Build a distributable with `python -m build`. For a wheel-only install, locate bundled examples/notebooks with:

```sh
python -c 'from binder_studio.environment import resources; print(resources())'
```

The package never includes local `.studio*` workspaces, credentials or the development virtual environment.
