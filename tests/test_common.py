"""
Unit tests for import/common.py -- the trickiest parsing gotchas called out
in the build spec (µs-vs-s epoch timestamps, Go-serialized map strings).

`import` is a reserved word, so `import/` can't be imported as a normal
Python package (`import import.common` is a SyntaxError) -- this mirrors
how the stage scripts themselves load it: put import/ on sys.path and
import the bare module name.
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent / "import"))
import common  # noqa: E402


def test_us_epoch_to_dt():
    # 1.525910864e+15 us since epoch -> 2018-05-10 (from the real export data)
    result = common.us_epoch_to_dt(1.525910864e15)
    assert result == pd.Timestamp("2018-05-10 00:07:44")


def test_us_epoch_to_dt_nan_is_nat():
    assert pd.isna(common.us_epoch_to_dt(float("nan")))


def test_s_epoch_to_dt():
    # 1525910864 s since epoch -> same real moment, seconds not microseconds
    result = common.s_epoch_to_dt(1525910864)
    assert result == pd.Timestamp("2018-05-10 00:07:44")


def test_epoch_helpers_disagree_by_1000x_on_the_same_raw_number():
    # The exact bug the spec warns about: same numeric literal, wrong unit
    # picked, and you land in 1970 instead of 2018.
    raw = 1525910864
    as_seconds = common.s_epoch_to_dt(raw)
    as_micros = common.us_epoch_to_dt(raw)
    assert as_seconds.year == 2018
    assert as_micros.year == 1970


def test_parse_go_flat_map_basic():
    s = ("map[ep_id:7.411531e+06 ep_no:3 s_no:1 "
         "uuid:21443ac1-4300-48b1-8fdb-0d5affd55f09 watch_date:1.525910864e+15]")
    result = common.parse_go_flat_map(s)
    assert result == {
        "ep_id": "7.411531e+06",
        "ep_no": "3",
        "s_no": "1",
        "uuid": "21443ac1-4300-48b1-8fdb-0d5affd55f09",
        "watch_date": "1.525910864e+15",
    }


def test_parse_go_flat_map_nil_becomes_none():
    result = common.parse_go_flat_map("map[order:<nil> name:x]")
    assert result["order"] is None
    assert result["name"] == "x"


def test_parse_go_flat_map_handles_nan_input():
    assert common.parse_go_flat_map(float("nan")) == {}


def test_parse_go_flat_map_handles_empty_string():
    assert common.parse_go_flat_map("") == {}


def test_to_nullable_int_casts_float_ids():
    # pandas infers id columns as float64 because of nulls (e.g. 7411529.0);
    # this must become a real integer, not stay a float, or joins on it fail.
    s = pd.Series(["7411529.0", "362051.0", None])
    result = common.to_nullable_int(s)
    assert result.tolist() == [7411529, 362051, pd.NA]
    assert str(result.dtype) == "Int64"
