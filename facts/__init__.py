"""Network facts: what exists, where it lives and how it is configured.

The facts subsystem of the design note "System architecture: subsystems and
responsibilities" (Claude Doc, 2026-12-11). Every other subsystem reads
facts through this package, and it imports nothing from them
(tests/test_subsystem_boundaries.py).

The facts files stay where their editors keep them: the per-site L1, L2 and
L3 configs in the separate ``site_configs`` repo, and the rest in this
repo's ``configs/``. This package is the code that reads them:

- ``sites``: which sites exist and their metadata (the read path for both)
- ``inventory``: the datasets each site has (``configs/data_inventory.yml``)
- ``devices``: modems and loggers (``configs/network_devices.yml``)
- ``paths``: where each stream lives (``configs/paths.yml``)
- ``credentials``: logins and keys (the secrets file outside every repo)
- ``config_loader``: loads a ``configs/`` file by name
- ``site_aliases``: the temporary WombatStateForest directory alias
- ``db_cache``: the local caches of TERN's database facts (site metadata,
  instrument vocabulary) and their refresh, the only code that queries the
  databases (through ``site_metadata_repository`` and
  ``rdf_label_resolver``)
- ``instrument_registry``: instrument lookups over the cached vocabulary
- ``instrument_validation_cache``: which L1 configs have passed instrument
  validation
"""
