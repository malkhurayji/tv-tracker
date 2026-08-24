"""Shared helpers for the import pipeline."""
import re
import pandas as pd

MAP_KV_RE = re.compile(r'(\w+):(\S+)')


def us_epoch_to_dt(x):
    """Convert microsecond-epoch float (e.g. 1.525910864e+15) to a datetime."""
    if pd.isna(x):
        return pd.NaT
    return pd.to_datetime(float(x), unit='us')


def s_epoch_to_dt(x):
    """Convert second-epoch value (e.g. 1525910864) to a datetime."""
    if pd.isna(x):
        return pd.NaT
    return pd.to_datetime(float(x), unit='s')


def parse_go_flat_map(s):
    """Parse a flat Go `map[key:value key:value]` string into a dict.

    Only handles flat maps with no nested map/slice values and no spaces
    inside values -- sufficient for `most_recent_ep_watched`, whose values
    are always bare tokens (ids, uuids, epoch floats). NOT sufficient for
    lists-prod-lists.csv, which nests maps inside slices and has
    space-containing string values (e.g. `name:Favorite Shows`) -- that
    file is out of scope for this import (see build spec section 4.2/7)
    and would need a real recursive-descent parser if ever revisited.
    """
    if pd.isna(s) or not isinstance(s, str):
        return {}
    inner = s.strip()
    if inner.startswith('map[') and inner.endswith(']'):
        inner = inner[4:-1]
    out = {}
    for key, val in MAP_KV_RE.findall(inner):
        out[key] = None if val == '<nil>' else val
    return out


def to_nullable_int(series):
    """Cast a float-ish (id) series to pandas nullable Int64, safely."""
    return pd.to_numeric(series, errors='coerce').astype('Int64')
