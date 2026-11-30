# The MBP / off7 saved demonstration

MBP (maltose-binding protein) is the target. The known off7 binder and deposited 1SVX complex provide a reference interface. Published SPR observations supply experimental control context. New designs in this bundle are computational predictions.

Import once into a new or empty directory:

```sh
python -m binder_studio.demo --workspace .studio-demo && python -m binder_studio.web --workspace .studio-demo --port 8766
```

For subsequent visits, activate your environment and launch the existing workspace directly:

```sh
python -m binder_studio.web --workspace .studio-demo --port 8766
```

“Choose a new empty workspace” means the import destination already contains files. Reopen an existing imported demo with the command above, or choose an unused path for a fresh import. Stop any server already using port 8766 with Control+C before switching workspaces.

You can also execute `notebooks/mbp_demo.ipynb` against the imported workspace. The bundle is hash-checked before import and existing workspaces are never overwritten.

## What to inspect

1. Read the target and off7 control in Discover.
2. Open Review and compare six design rounds. Settings and grades stay attached to their original rounds.
3. In the last round inspect all four candidates and the selected candidate's three folding/complex samples.
4. Compare placement with the matched off7 control; rotate coordinates with View protein.
5. Read the saved proposed next experiment. It remains unexecuted and cannot launch from this workspace.

| Last-round candidate | Worst independent fold RMSD | Hotspot contacts across complex samples | Original decision |
|---|---:|---|---|
| backbone-1-candidate-1 | 1.324 Å | 0 / 0 / 0 | Reject: site |
| backbone-1-candidate-2 | 0.655 Å | 1 / 1 / 1 | Computational shortlist |
| backbone-2-candidate-1 | 1.031 Å | 3 / 0 / 1 | Reject: inconsistent site |
| backbone-2-candidate-2 | 0.846 Å | 0 / 0 / 0 | Reject: site |

The matched off7 control contacts six of the same seven target residues in each sample. The new candidate contacts one. No measured binding, occlusion, breadth or selectivity result is implied by that shortlist.

The bundle contains eight saved run records: six design rounds across five run records, plus three control records. It retains original coordinate bytes, scientific settings, stage measurements, decisions and historical reservation amounts. The manifest identifies every exported artifact by SHA-256. Provider transport identifiers, raw prompt exchanges, transient URLs and private operational context are omitted. AF3 deployment records are not included; the optional AF3 runner remains separate.

The application may show historical expired permission windows or a pending proposal. Those are preserved history, not a prompt to renew the demo. The read-only banner and engine guard take precedence. No import, notebook execution or UI view is supposed to call a provider.

Sources: [1SVX structure](https://www.rcsb.org/structure/1SVX), [published off7 control observations](https://pmc.ncbi.nlm.nih.gov/articles/PMC3274810/). [Case inputs](../examples/mbp/case.json), [manifest](../examples/mbp/demo/manifest.json).
