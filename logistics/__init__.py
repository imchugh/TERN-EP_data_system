"""Logistics: moving data into, out of and between the stores.

The logistics subsystem of the design note "System architecture: subsystems
and responsibilities" (Claude Doc, 2026-12-11): data IO, keyed on datasets.
It reads facts and writes to the stores; it never interprets data
scientifically and never imports fluxcore's processing
(tests/test_subsystem_boundaries.py).

- ``transfers``: rclone pulls and pushes between local and remote stores;
  which copy is the original comes from the data inventory
- ``tob_file_processor``: unpacks daily 10 Hz TOB3 files into 30-minute TOA5
  files and archives the originals (with ``tob_codec`` and ``read_cs_files``,
  the Campbell Scientific binary readers)

Later here: logger API backfill into patch files, SFTP receipt, device
management (clocks, programs, OS updates, card files) and retention.
"""
