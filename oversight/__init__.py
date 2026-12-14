"""Oversight: read-only checks of data, devices and destinations, and reports.

The oversight subsystem of the design note "System architecture: subsystems
and responsibilities" (Claude Doc, 2026-12-11). It observes every other
subsystem and reports; it changes no data, configs or devices, and runs no
processing. It reads facts (``facts``) and the stores, and uses the shared
transport clients to reach loggers and remotes
(tests/test_subsystem_boundaries.py).

- ``freshness``: is each dataset's newest record where it should be, on the
  logger, locally and remotely
- ``connectivity`` (with ``connections``): can each site's devices be reached
- ``logger_monitor_by_file`` (and ``logger_monitor``, the API fallback):
  logger status
- ``nc_monitor``, ``data_monitor``: the processed output's age and quality
- ``state_task_orchestrator``: runs the checks across sites and compiles the
  status GeoJSON (``network_state.json``)
- ``legacy_network_status``: the legacy status map for Grafana
- reports: ``network_health_matrix``, ``logger_status_report``,
  ``network_gaps_report`` (with ``network_state_common``),
  ``check_fast_data_timestamps``
"""
