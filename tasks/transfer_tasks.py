"""Transfer tasks: the schedulable names of logistics' data transfers.

The bodies live in ``logistics.transfers``; this module registers them under
their own names (the names tasks.csv, cron and the logs key on). Only
``push_status_geojson`` is defined here, because it needs oversight's output
path and logistics may not import oversight.
"""

from logistics import transfers
from logistics.transfers import (
    pull_profile_raw,
    pull_rtmc_images,
    pull_slow_flux,
    push_aux_fast_flux,
    push_cosmoz,
    push_L1_nc,
    push_legacy_status_geojson,
    push_main_fast_flux,
    push_profile_processed,
    push_profile_raw,
    push_rtmc_images,
    push_rtmc_toa5,
    push_site_details_json,
    push_slow_flux,
    push_tls_raw,
)
from tasks.registry import register

for _task in (
    pull_profile_raw,
    pull_slow_flux,
    pull_rtmc_images,
    push_aux_fast_flux,
    push_main_fast_flux,
    push_profile_processed,
    push_profile_raw,
    push_slow_flux,
    push_tls_raw,
    push_cosmoz,
    push_site_details_json,
    push_rtmc_toa5,
    push_L1_nc,
    push_legacy_status_geojson,
    push_rtmc_images,
):
    register(_task)


@register
def push_status_geojson() -> None:
    """Push the current-format network status geojson to the remote store."""
    from oversight.state_task_orchestrator import GEOJSON_PATH

    transfers.push_file(GEOJSON_PATH, "network", "status", set_modtime=False)
