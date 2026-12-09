# D11 Research

- **Category mapping**: Follow TACO's upstream `map_17.csv` groupings; retain Broken glass as its own target instead of folding it into `Other`, producing 18 output classes. Source: [TACO map_17.csv](https://github.com/pedropro/TACO/blob/master/detector/taco_config/map_17.csv).
- **Deduplication**: Union image records sharing SHA-256 or exact 64-bit 8x8 dHash before any split; choose canonical paths deterministically and merge class labels.
- **Stratification**: Deterministic iterative multilabel allocation with exact largest-remainder image capacities; report rare classes that cannot occur in every split.
- **Dependencies**: Pillow/NumPy already exist in the system Python 3.10 install. The D: venv excludes system site packages; test invocation can expose these existing packages through `PYTHONPATH`, without installing or copying packages.
- **Missing files**: Record missing annotation paths and exclude them; malformed annotations, unmapped categories, and root escapes are fatal input errors.
