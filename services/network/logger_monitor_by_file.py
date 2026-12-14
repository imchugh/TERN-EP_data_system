#!/usr/bin/env python3
"""Logger status check via locally mirrored status files.

Sites are configured to periodically write a status file (same fields as
the logger's own HTTP status API) into their raw-data landing directory.
This is the active path for `logger_status` in `state_task_orchestrator.py`
— it works uniformly across all sites, including the ones where firewall
rules block the direct HTTP API that `logger_monitor.py` uses. That module
is kept for reference/fallback rather than removed, in case file delivery
breaks for a site and a direct API check is needed to diagnose it.
"""

import csv
import logging
from pathlib import Path
from typing import Any

import pandas as pd
from fluxcore.infrastructure import file_io

from facts import paths, sites
from fluxtools.datetime_utils import get_local_datetime_now, get_tz_aware_datetime
from infrastructure.safe_ops import safe_component
from services.network.logger_monitor import STATUS_SUBSET, SUMMARY_SUBSET

logger = logging.getLogger(__name__)

FILE_SUFFIX = "Status.dat"

# Status files carry sub-second precision that fluxcore's TOA5 date parsing
# does not handle (its DATA_TIME_FORMAT has no %f) — timestamps are parsed
# locally with this format instead.
TS_FORMAT = "%Y-%m-%d %H:%M:%S.%f"

# Mirrors fluxcore's (private) TOA5 file layout — a fixed property of the
# TOA5 format, not something specific to status files, so it's safe to
# restate here rather than reach into fluxcore internals.
_STATUS_LAYOUT = {
    "header_lines": {"info": 0, "variable": 1, "units": 2, "sampling": 3},
    "separator": ",",
    "non_numeric_cols": ["TIMESTAMP"],
    "na_values": "NAN",
    "quoting": csv.QUOTE_NONNUMERIC,
}

_EXTRA_FIELDS = ["last_status_time", "minutes_since_last_status"]
NULL_RESULT: dict[str, Any] = {
    key: None for key in SUMMARY_SUBSET + STATUS_SUBSET + _EXTRA_FIELDS
} | {"error": None}


def get_logger_status(site: str, input_data_path: Path, tz_name: str) -> dict[str, Any]:
    """Parse the latest row of a site's locally mirrored logger status file.

    Args:
        site: Site name; the file is ``<site>_EC_Status.dat``.
        input_data_path: The site's raw slow-data folder, where the file lands.
        tz_name: The site's time zone (the logger keeps local standard time).

    Returns:
        Flat dict containing ``model``, each field in ``STATUS_SUBSET``,
        ``last_status_time`` (ISO-8601, site-local time), and
        ``minutes_since_last_status``. Does not include an ``error`` key;
        see ``check_logger_status`` for the full uniform-shape result.

    Raises:
        FileNotFoundError: If no status file exists yet for the site.
        ValueError: If the status file has no data rows.
    """
    file_path = input_data_path / f"{site}_EC_{FILE_SUFFIX}"

    if not file_path.exists():
        raise FileNotFoundError(
            f"No status file found for site {site!r} at {file_path}"
        )

    df = file_io.read_csv_data(
        file_path=file_path,
        layout=_STATUS_LAYOUT,
        usecols=["TIMESTAMP", *STATUS_SUBSET],
        on_bad_lines="skip",
    )
    if df.empty:
        raise ValueError(f"Status file for site {site!r} contains no data rows")

    # Ring-buffer status tables can hold more than one historical row —
    # always take the most recent rather than assuming a single row.
    last = df.iloc[-1]

    last_status_naive = pd.to_datetime(
        last["TIMESTAMP"], format=TS_FORMAT
    ).to_pydatetime()
    last_status_tzaware = get_tz_aware_datetime(
        naive_dt=last_status_naive, tz_name=tz_name, as_iso=True
    )
    local_now_naive = get_local_datetime_now(tz_name=tz_name, return_tz_aware=False)

    return (
        {"model": last["OSVersion"].split(".")[0]}
        | {key: None if pd.isna(last[key]) else last[key] for key in STATUS_SUBSET}
        | {
            "last_status_time": last_status_tzaware,
            "minutes_since_last_status": round(
                (local_now_naive - last_status_naive).total_seconds() / 60
            ),
        }
    )


def check_logger_status(site: str) -> dict[str, Any]:
    """Fetch datalogger status for a named pipeline site, via its status file.

    Resolves the site's raw-data folder and time zone from facts and delegates to
    ``get_logger_status``. File and parse errors are caught and returned as
    a ``NULL_RESULT`` with the ``error`` key populated, so the output shape
    is always identical regardless of whether a status file has arrived —
    matching the contract of ``logger_monitor.check_logger_status`` so this
    is a drop-in replacement in the state-task registry.

    Staleness is not itself treated as an error: ``minutes_since_last_status``
    is returned as data so a consumer can apply its own threshold, the same
    way ``nc_monitor.check_nc_last_record`` reports elapsed days rather than
    judging freshness itself.

    Args:
        site: Site name (its L1 site-config name).

    Returns:
        Dict containing ``model``, each field in ``STATUS_SUBSET``,
        ``last_status_time``, ``minutes_since_last_status``, and ``error``
        (``None`` on success, error string on failure).
    """
    input_data_path = paths.get_local_stream_path(
        resource="raw_data", stream="flux_slow", site=site
    )
    tz_name = sites.site_metadata(site).time_zone

    return safe_component(
        lambda: get_logger_status(site, input_data_path, tz_name) | {"error": None},
        logger=logger,
        component="logger_status_by_file_failed",
        fallback=NULL_RESULT,
        include_error=True,
        log_extra={"site": site},
    )
