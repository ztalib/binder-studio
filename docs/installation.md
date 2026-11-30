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

For live predictions, use the complete setup command from the checkout root:

```sh
./run.sh setup
```

This creates `.venv` when absent, installs the live scientific packages and PyTorch, and downloads ProteinMPNN code and one weight file from a pinned upstream revision. Their license and fingerprints accompany the installation. A standard installation needs no `PROTEINMPNN_ROOT`; set that variable only when deliberately using another installation. The current runner uses the same Python interpreter for local ProteinMPNN. The installer chooses the package registry's default PyTorch build; custom accelerator builds remain an advanced installation choice.

After setup, choose **Recheck installation** in the app. Keys are checked for local presence, without paid requests; provider access is verified only when an explicitly approved call is made. Run `./run.sh new` to start. Setup never starts a campaign or grants permission to spend.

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
