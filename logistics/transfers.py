"""Data transfers between the local stores and the remote ones (rclone).

Each function moves one stream of ``configs/paths.yml`` between its local and
remote locations. Which copy of a dataset is the original is a fact in the
data inventory (``canonical``): a pull overwrites the local copy, so it is
refused unless the remote copy is the original, and a push overwrites the
remote copy, so it is refused when the remote copy is the original. The
guards matter because a ``--site`` given by hand bypasses ``tasks.csv``.

The task registry (``tasks/transfer_tasks.py``) schedules these; they hold
no scheduling of their own.
"""

from pathlib import Path

from facts import paths, sites
from facts.inventory import load_inventory
from infrastructure import rclone_transfer

# CSIRO's own site-naming convention for the CosmOz incoming/ directory: not
# the same as paths.yml's remote_aliases (see the note there).
COSMOZ_ALIASES = {"AliceSpringsMulga": "AliceMulga", "GreatWesternWoodlands": "GWW"}


def _remote_is_original(site: str, dataset: str) -> bool:
    """Whether the inventory has the site's remote copy of a dataset as original."""
    entry = load_inventory().datasets(site).get(dataset)
    return entry is not None and entry.canonical == "remote"


def _require_remote_original(site: str, dataset: str, task: str) -> None:
    """Refuse a pull for a dataset whose original copy is local."""
    if not _remote_is_original(site, dataset):
        raise ValueError(
            f"'{site}' {dataset} is not collected remotely (inventory canonical "
            f"is not 'remote'): {task} would overwrite local data with a "
            "foreign copy."
        )


def _require_local_original(site: str, dataset: str, task: str) -> None:
    """Refuse a push for a dataset whose original copy is remote."""
    if _remote_is_original(site, dataset):
        raise ValueError(
            f"'{site}' {dataset} is collected remotely (inventory canonical is "
            f"'remote'): {task} would overwrite the original remote copy with "
            "a downstream copy."
        )


def pull(resource: str, stream: str, site: str | None = None, **kwargs) -> None:
    """Copy a paths.yml stream from its remote to its local location."""
    rclone_transfer.transfer(
        src=paths.get_remote_stream_path(resource, stream, site=site),
        dst=paths.get_local_stream_path(resource, stream, site=site),
        **kwargs,
    )


def push(resource: str, stream: str, site: str | None = None, **kwargs) -> None:
    """Copy a paths.yml stream from its local to its remote location."""
    rclone_transfer.transfer(
        src=paths.get_local_stream_path(resource, stream, site=site),
        dst=paths.get_remote_stream_path(resource, stream, site=site),
        **kwargs,
    )


def push_file(src: Path, resource: str, stream: str, **kwargs) -> None:
    """Copy one local file into a paths.yml stream's remote location."""
    rclone_transfer.transfer(
        src=src, dst=paths.get_remote_stream_path(resource, stream), **kwargs
    )


# Pull, site-scoped


def pull_profile_raw(site: str) -> None:
    """Pull raw profile data from the remote store for a remote-collected site."""
    _require_remote_original(site, "profile", "pull_profile_raw")
    pull("raw_data", "profile", site=site)


def pull_slow_flux(site: str) -> None:
    """Pull raw slow-flux data from the remote store for a remote-collected site."""
    _require_remote_original(site, "flux_slow", "pull_slow_flux")
    pull("raw_data", "flux_slow", site=site)


# Pull, global


def pull_rtmc_images() -> None:
    """Pull RTMC snapshot images from the source remote to local staging."""
    pull("network", "rtmc_pull")


# Push, site-scoped


def push_aux_fast_flux(site: str) -> None:
    """Push raw auxiliary fast-flux (TOB3) data to the remote store."""
    push("raw_data", "flux_fast_aux", site=site, exclude=["TMP/**"], timeout=1200)


def push_main_fast_flux(site: str) -> None:
    """Push raw main fast-flux (TOB3) data to the remote store."""
    push("raw_data", "flux_fast", site=site, exclude=["TMP/**"], timeout=1200)


def push_profile_processed(site: str) -> None:
    """Push processed profile data (CO2 storage term) to the remote store."""
    push("processed_data", "profile", site=site)


def push_profile_raw(site: str) -> None:
    """Push raw profile data to the remote store for a non-remote-collected site."""
    _require_local_original(site, "profile", "push_profile_raw")
    push("raw_data", "profile", site=site)


def push_slow_flux(site: str) -> None:
    """Push raw slow-flux data to the remote store for a non-remote-collected site."""
    _require_local_original(site, "flux_slow", "push_slow_flux")
    push("raw_data", "flux_slow", site=site)


def _tls_site_code(site: str) -> str:
    """Return the TLS SFTP directory name for a site (FLUXNET ID, '-' -> '_')."""
    fluxnet_id = sites.site_metadata(site).fluxnet_id
    if not fluxnet_id:
        raise ValueError(f"'{site}' has no fluxnet_id; cannot locate its TLS data")
    return fluxnet_id.replace("-", "_")


def push_tls_raw(site: str) -> None:
    """Push raw terrestrial laser scanner (TLS) data to the remote store."""
    rclone_transfer.transfer(
        src=paths.get_local_stream_path(
            "raw_data_tls", "tls", site=_tls_site_code(site)
        ),
        dst=paths.get_remote_stream_path("raw_data_tls", "tls", site=site),
        exclude=["dummy.txt"],
        timeout=1200,
    )


def push_cosmoz(site: str) -> None:
    """Push raw COSMOZ soil-moisture data to its remote incoming/ directory."""
    remote_dir = COSMOZ_ALIASES.get(site, site)
    rclone_transfer.transfer(
        src=paths.get_local_stream_path("raw_data", "cosmoz", site=site),
        dst=f"{paths.get_remote_stream_path('raw_data', 'cosmoz')}/{remote_dir}",
    )


# Push, global


def push_site_details_json() -> None:
    """Push the site_info.json details file to the remote store."""
    push_file(
        paths.get_local_stream_path("network", "info") / "site_info.json",
        "network",
        "info",
        set_modtime=False,
    )


def push_rtmc_toa5(dry_run: bool = False) -> None:
    """Push the homogenised TOA5 RTMC data source files to the remote store."""
    push("homogenised_data", "toa5", timeout=180, dry_run=dry_run)


def push_L1_nc(dry_run: bool = False) -> None:
    """Push L1 NetCDF output files to the remote store."""
    push("homogenised_data", "nc", timeout=180, dry_run=dry_run)


def push_legacy_status_geojson() -> None:
    """Push the legacy-format network_status.json.

    See oversight/legacy_network_status.py for removal notes.
    """
    push_file(
        paths.get_local_stream_path("network", "status") / "network_status.json",
        "network",
        "status",
        set_modtime=False,
    )


def push_rtmc_images() -> None:
    """Push RTMC snapshot images from local staging to the destination remote.

    The status website's SFTP server can't set modification times; with
    them on, a changed image failed at its last step and the site kept
    showing the old one. Content is still compared by checksum.
    """
    push("network", "rtmc_push", set_modtime=False)
