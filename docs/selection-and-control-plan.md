# MBP prospective selection and controls

This document explains the case supplied with the public demo. The engine does not prescribe these thresholds for other targets.

## Researcher clarification and next execution — November 29

The last recorded MBP round uses `mbp-exploratory-selection-v2`. Every independent-fold sample must have backbone RMSD at most 2 Å. Every complex sample must preserve the binder shape within 2 Å and contact at least one selected target residue within 5 Å. No ipTM cutoff is used in this prospective policy. Eligible candidates rank by fold RMSD then identifier, with the recorded diversity/limit rules.

Earlier rounds retain their original rules and grades. The final round yields one minimum computational shortlist; the matched off7 control reaches six of seven selected target residues while the candidate reaches one. Neither this shortlist nor the software's successful execution establishes new measured binding.

Known-pair controls test whether the predictor recovers a deposited pose. Mutant diagnostic predictions test an aspect of predictor behavior, not measured affinity. New cases must declare their own controls, policy rationale, applicable stages and scientific authority before execution.
