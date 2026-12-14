"""Regression tests for oversight.data_monitor.get_missing_records.

These guard against a real bug: a gapless file was reporting nonzero
pct_missing because the rolling window handed to analyse_data_gaps was
built from a live "now" reference (not an actual expected timestamp), so
pd.date_range's inclusive-both-ends behaviour counted one phantom slot too
many. See fluxtools.datetime_utils.floor_to_interval.
"""

import unittest
from datetime import datetime, timedelta
from unittest import mock

import numpy as np
import pandas as pd
import xarray as xr

from oversight.data_monitor import (
    _build_monitor_series,
    _coverage_by_variable,
    get_missing_records,
    monitor_columns,
)


def _gapless_series(end: datetime, days: int, interval_minutes: int = 30) -> pd.Series:
    """A gapless 30-min-cadence series ending exactly at `end`, spanning `days`."""
    periods = days * 24 * 60 // interval_minutes + 1
    index = pd.date_range(end=end, periods=periods, freq=f"{interval_minutes}min")
    return pd.Series(range(len(index)), index=index)


class TestGetMissingRecords(unittest.TestCase):
    def test_gapless_data_with_grid_aligned_reference_is_zero(self):
        end = datetime(2026, 8, 25, 12, 0, 0)
        series = _gapless_series(end=end, days=31)
        result = get_missing_records(df=series, reference_date=end, interval_minutes=30)
        self.assertEqual(result["pct_missing_last_1_days"], 0.0)
        self.assertEqual(result["pct_missing_last_7_days"], 0.0)
        self.assertEqual(result["pct_missing_last_30_days"], 0.0)

    def test_gapless_data_with_non_aligned_reference_is_still_zero(self):
        # reference_date has arbitrary seconds/microseconds, replicating a
        # live "now" check -- this is the exact case that triggered the bug.
        last_record = datetime(2026, 8, 25, 12, 0, 0)
        reference_date = last_record + timedelta(
            minutes=6, seconds=8, microseconds=744667
        )
        series = _gapless_series(end=last_record, days=31)
        result = get_missing_records(
            df=series, reference_date=reference_date, interval_minutes=30
        )
        self.assertEqual(result["pct_missing_last_1_days"], 0.0)
        self.assertEqual(result["pct_missing_last_7_days"], 0.0)
        self.assertEqual(result["pct_missing_last_30_days"], 0.0)

    def test_a_genuine_gap_is_still_detected(self):
        end = datetime(2026, 8, 25, 12, 0, 0)
        series = _gapless_series(end=end, days=31)
        # Drop one record from within the trailing 1-day window.
        series = series.drop(series.index[-2])
        result = get_missing_records(df=series, reference_date=end, interval_minutes=30)
        self.assertAlmostEqual(result["pct_missing_last_1_days"], 100 / 48, places=2)

    def test_boundary_just_passed_with_no_data_yet_is_not_counted_missing(self):
        # Data is complete up to 11:30. reference_date lands exactly on the
        # next boundary (12:00), simulating a task run moments after a
        # boundary ticks over -- before that boundary's record has had time
        # to sync locally. This is normal collection/sync latency, not a
        # real gap, and must not be scored as missing.
        last_record = datetime(2026, 8, 25, 11, 30, 0)
        reference_date = datetime(2026, 8, 25, 12, 0, 0)
        series = _gapless_series(end=last_record, days=31)
        result = get_missing_records(
            df=series, reference_date=reference_date, interval_minutes=30
        )
        self.assertEqual(result["pct_missing_last_1_days"], 0.0)


class TestBuildMonitorSeries(unittest.TestCase):
    """_build_monitor_series masks values outside the shared default range."""

    COLUMNS = {"Fco2": ("Fco2", "Av")}

    def test_out_of_range_values_are_dropped(self):
        idx = pd.date_range("2026-01-01", periods=4, freq="30min")
        df = pd.DataFrame({"Fco2": [1.0, 500.0, -80.0, -5.0]}, index=idx)
        out = _build_monitor_series(df, "Fco2", self.COLUMNS)
        # _range_defaults.yml gives Fco2 [-50, 30]
        self.assertEqual(out.tolist(), [1.0, -5.0])

    def test_quantity_without_a_default_is_left_unfiltered(self):
        idx = pd.date_range("2026-01-01", periods=2, freq="30min")
        df = pd.DataFrame({"Fco2": [1.0, 500.0]}, index=idx)
        with mock.patch("oversight.data_monitor._range_defaults", return_value={}):
            out = _build_monitor_series(df, "Fco2", self.COLUMNS)
        self.assertEqual(out.tolist(), [1.0, 500.0])


class TestMonitorColumns(unittest.TestCase):
    """monitor_columns picks continuous average columns of the L1 store."""

    def test_only_continuous_average_columns_qualify(self):
        time = pd.date_range("2026-01-01", periods=2, freq="30min")
        data = {
            name: ("time", np.zeros(2), attrs)
            for name, attrs in {
                "Fco2": {"statistic_type": "average"},
                "Fco2_QCFlag": {},
                "Fsd": {},
                "Ta_2m_Sd": {"statistic_type": "standard_deviation"},
            }.items()
        }
        data["crs"] = ((), 0, {})  # a scalar, as in the stores
        columns = monitor_columns(xr.Dataset(data, coords={"time": time}))
        self.assertEqual(columns, {"Fco2": ("Fco2", "Av"), "Fsd": ("Fsd", None)})


class TestCoverageByVariable(unittest.TestCase):
    def test_a_column_with_nothing_in_the_window_is_all_missing(self):
        empty = pd.Series([], index=pd.DatetimeIndex([]), dtype=float)
        result = _coverage_by_variable(
            {"Fsd": empty, "Fco2": None},
            reference_date=datetime(2026, 8, 25, 12),
            interval_minutes=30,
            days=[1, 7],
        )
        self.assertIsNone(result["Fco2"])
        self.assertEqual(
            result["Fsd"],
            {
                "pct_outside_range_last_1_days": 100.0,
                "pct_outside_range_last_7_days": 100.0,
            },
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
