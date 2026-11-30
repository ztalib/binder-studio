"""Region–binder PAE, preserving the notebook's mean of both directions."""


def structure_tokens(coordinates, sequences):
    """Validate exact sequences and expose file-order residue identities.

    This order is not assumed to be the PAE order. The caller must supply the
    provider's declared token order and this function verifies it separately.
    """
    import gemmi

    structure = gemmi.read_structure_string(coordinates)
    if len(structure) != 1:
        raise ValueError("Expected one protein coordinate model.")
    found, tokens = {}, []
    for chain in structure[0]:
        if chain.name in found:
            raise ValueError("Duplicate chain identity.")
        found[chain.name] = "".join(gemmi.find_tabulated_residue(r.name).one_letter_code.upper() for r in chain)
        tokens += [(chain.name, str(r.seqid)) for r in chain]
    if found != sequences or len(set(tokens)) != len(tokens):
        raise ValueError("Scored structure differs from the requested sequences/residues.")
    return tokens


def region_binder_pae(coordinates, pae, *, sequences, token_order, region, binder_chains):
    """Require the actual token map, not alphabetic chain ordering or positional guesses."""
    import numpy as np

    tokens = [tuple(t) for t in token_order]
    geometry_tokens = structure_tokens(coordinates, sequences)
    if len(tokens) != len(geometry_tokens) or set(tokens) != set(geometry_tokens):
        raise ValueError("PAE token identities differ from the coordinate residues.")
    region = [tuple(t) for t in region]
    if (not region or len(set(region)) != len(region) or not set(region) <= set(tokens)
            or not binder_chains or len(set(binder_chains)) != len(binder_chains)
            or not set(binder_chains) <= set(sequences) or any(c in binder_chains for c, _ in region)):
        raise ValueError("Declare distinct, complete scored-region and binder residues.")
    matrix = np.asarray(pae)
    if matrix.shape != (len(tokens), len(tokens)) or not np.issubdtype(matrix.dtype, np.number):
        raise ValueError("PAE dimensions/type differ from the declared residue tokens.")
    positions = {t: i for i, t in enumerate(tokens)}
    selected = [positions[t] for t in region]
    binder = [i for i, (chain, _) in enumerate(tokens) if chain in binder_chains]
    blocks = [matrix[np.ix_(selected, binder)], matrix[np.ix_(binder, selected)]]
    if not all(b.size and np.isfinite(b).all() and (b >= 0).all() for b in blocks):
        raise ValueError("Missing or invalid region–binder PAE.")
    directions = [float(b.mean(dtype=np.float64)) for b in blocks]
    return dict(algorithm="mean-bidirectional-region-pae-v1", value=sum(directions) / 2,
                units="angstrom", region_to_binder=directions[0], binder_to_region=directions[1],
                region_residues=len(selected), binder_residues=len(binder), region=region,
                token_order=tokens, reason="Relative-placement confidence; not measured binding strength.")
