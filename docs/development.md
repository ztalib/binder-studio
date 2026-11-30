# Development and release acceptance

The repository uses a flat Python package layout. Install it into an isolated environment before testing; also build a wheel and test outside the checkout to catch missing resources.

```sh
python -m pip install -e '.[demo,dev,control]'
python -m playwright install chromium
python -m ipykernel install --prefix .venv --name binder-studio --display-name 'Binder Studio'
python -m unittest discover -s tests -v
python -m build
```

The full dev suite must not skip scientific checks. A base-only installation may skip optional scientific tests, but is not sufficient release evidence. Provider tests use labelled fixtures and must not spend money.

Browser/notebook checks: `python tests/check_interfaces.py`, `python tests/check_workflow.py`, `python tests/check_scientific_interfaces.py`, and `python tests/check_release_demo.py`. Existing checks default to Chrome; set `STUDIO_CHROMIUM` to the executable installed by Playwright when needed. Set `STUDIO_TEST_KERNEL=binder-studio` to execute notebooks with the registered environment. No private saved workspace is required by release-demo checks.

## Coding-turn receipt

Before editing, record one outcome and acceptance check:

```sh
python -m binder_studio.review begin 'Concrete change' 'Observable acceptance'
# Make and commit a focused change.
python -m binder_studio.review check TURN_ID
```

Receipts are local workspace state. They do not belong in public user documentation. The checker stops at the first failure and preserves earlier attempts.

## Release acceptance

1. Clone the exact candidate commit into a new folder outside the development checkout.
2. Follow the README literally in a new venv; no copied `.studio`, hidden configuration or editable dependencies from another repo.
3. With keys absent, import the bundled demo, execute its notebook, then open the UI on the same workspace. Assert six rounds and one final computational shortlist; compare all stage records and inspect actual structures.
4. Install the wheel into another environment, switch working directory, repeat import and launch; also open the app without examples.
5. Confirm archive integrity, path safety, blocked demo writes and zero provider calls. Scan tracked files and the proposed initial public history for secrets/private references.
6. After explicit approval of a concrete allowance, configure keys locally and run one small live campaign. Demonstrate notebook→UI and UI→notebook continuity without duplicate submission. AF3 remains separate.
7. A human follows the GitHub README from a fresh clone. Every undocumented workaround is a documentation defect.

Public release is gated on those results and human acceptance. Local engineering checks are not human acceptance or scientific binder validation.
