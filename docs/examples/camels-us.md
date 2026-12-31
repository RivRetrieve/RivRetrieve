---
description: Worked Python example downloading 2015 to 2026 daily USGS streamflow observations for CAMELS-US gauges using RivRetrieve and plotting the results.
---

# Daily streamflow for CAMELS-US gauges, 2015 to 2026

[Documentation index](../README.md) · [Usage](../usage.md)

The CAMELS-US version 1.2 record lists time-series coverage through 31 December
2014. USGS publishes the same gauges' daily discharge up to the present, so you can
pick up where CAMELS stops. This example downloads daily discharge from 1 January
2015 to 30 September 2026 for three CAMELS gauges in Maine and plots it.

The identifiers and names come from the
[CAMELS gauge list](https://zenodo.org/records/15529996/files/camels_name.txt).

| Station ID | Name in CAMELS |
|---|---|
| `01013500` | Fish River near Fort Kent, Maine |
| `01022500` | Narraguagus River at Cherryfield, Maine |
| `01030500` | Mattawamkeag River near Mattawamkeag, Maine |

## Download the data

Install RivRetrieve and matplotlib with `uv add rivretrieve matplotlib`. Run the
Python blocks below in order in the same session. Retrieval needs network access and
no required credentials; for larger multi-gauge downloads, you can set an optional
`USGS_API_KEY` for higher rate limits (see
[Supplied credentials](../usage.md#supplied-credentials) and the
[USGS provider page](../providers/us_usgs.md)). Keep gauge identifiers as strings
so their leading zeros survive.

`find` filters the packaged catalogue, `pick` keeps our three gauges and `fetch`
downloads the days from `start` to `end`, both included. Leave `end` out to get
everything up to the latest day USGS has published.

```python
import rivretrieve as rr

gauges = rr.find(provider="us_usgs", quantity="discharge", frequency="P1D", statistic="mean")
camels = rr.pick(gauges, station=["01013500", "01022500", "01030500"])
result = rr.fetch(camels, start="2015-01-01", end="2026-09-30")

print(result.issues)
```

Output:

```text
()
```

Each row is one gauge and one day. The last rows:

```python
print(result.data.select("station_id", "time", "value", "unit").tail(3))
```

Output:

```text
shape: (3, 4)
┌────────────┬─────────────────────┬──────────┬──────┐
│ station_id ┆ time                ┆ value    ┆ unit │
│ ---        ┆ ---                 ┆ ---      ┆ ---  │
│ str        ┆ datetime[μs]        ┆ f64      ┆ str  │
╞════════════╪═════════════════════╪══════════╪══════╡
│ 01030500   ┆ 2026-09-28 00:00:00 ┆ 0.778713 ┆ m3/s │
│ 01030500   ┆ 2026-09-29 00:00:00 ┆ 0.818357 ┆ m3/s │
│ 01030500   ┆ 2026-09-30 00:00:00 ┆ 0.767387 ┆ m3/s │
└────────────┴─────────────────────┴──────────┴──────┘
```

USGS publishes these daily means; RivRetrieve does not calculate them from
instantaneous observations. Values are converted from ft³/s to m³/s. Daily labels
are plain calendar dates (`time_zone="unknown"`), so do not treat them as UTC.

## Check what came back

Print the dates before plotting. A gauge that stopped reporting looks the same as
a quiet one on a plot.

```python
import polars as pl

coverage = (
    result.data.group_by("station_id")
    .agg(
        pl.len().alias("days"),
        pl.col("time").min().dt.date().cast(pl.String).alias("first"),
        pl.col("time").max().dt.date().cast(pl.String).alias("last"),
    )
    .sort("station_id")
)
print(coverage.rows())
```

Output:

```text
[('01013500', 4291, '2015-01-01', '2026-09-30'), ('01022500', 4291, '2015-01-01', '2026-09-30'), ('01030500', 4291, '2015-01-01', '2026-09-30')]
```

All three gauges have a value for every day from 2015-01-01 to 2026-09-30. For other
gauges, compare `days` with the number of days between `first` and `last`. Missing
days are not in the USGS record and are not filled in.

## Plot it

```python
import matplotlib.pyplot as plt

names = {
    "01013500": "Fish River near Fort Kent",
    "01022500": "Narraguagus River at Cherryfield",
    "01030500": "Mattawamkeag River near Mattawamkeag",
}

fig, axes = plt.subplots(3, 1, figsize=(10, 6.4), sharex=True)
for ax, (station, name) in zip(axes, names.items()):
    rows = result.data.filter(pl.col("station_id") == station).sort("time")
    ax.plot(rows["time"], rows["value"], lw=0.8)
    ax.set_title(f"{name}, Maine", loc="left", fontsize=10)
    ax.set_ylim(bottom=0)
fig.supylabel("Discharge (m³/s)")
fig.tight_layout()
fig.savefig("camels_daily_discharge.png", dpi=150)
```

![Daily discharge since 2015 at three CAMELS-US gauges](../assets/camels-us-daily.png)


The figure above was made with this code (plus some styling, see
`docs/scripts/camels_example_plot.py`) from a request on 5 October 2026.

## Gauge metadata

`rr.metadata` returns one row per gauge in a fixed ten-column shared core table
(name, water body, coordinates, gross drainage area in `km²`, elevation in `m`,
and vertical datum). Pass `extra=True` on a single-provider selection to include
USGS's verbatim native columns alongside the core fields. It reads the packaged
catalogue offline without making a network request.

```python
meta = rr.metadata(camels, extra=True)

with pl.Config(fmt_str_lengths=60, tbl_width_chars=160):
    print(
        meta.select(
            "station_id",
            "station_name",
            "latitude",
            "longitude",
            "drainage_area_km2",
            "drainage_area",
            "contributing_drainage_area",
        )
    )
```

Output:

```text
shape: (3, 7)
┌────────────┬─────────────────────────────────────────────┬───────────┬────────────┬───────────────────┬───────────────┬────────────────────────────┐
│ station_id ┆ station_name                                ┆ latitude  ┆ longitude  ┆ drainage_area_km2 ┆ drainage_area ┆ contributing_drainage_area │
│ ---        ┆ ---                                         ┆ ---       ┆ ---        ┆ ---               ┆ ---           ┆ ---                        │
│ str        ┆ str                                         ┆ f64       ┆ f64        ┆ f64               ┆ f64           ┆ f64                        │
╞════════════╪═════════════════════════════════════════════╪═══════════╪════════════╪═══════════════════╪═══════════════╪════════════════════════════╡
│ 01013500   ┆ Fish River near Fort Kent, Maine            ┆ 47.2375   ┆ -68.582778 ┆ 2253.289656       ┆ 870.0         ┆ 870.0                      │
│ 01022500   ┆ Narraguagus River at Cherryfield, Maine     ┆ 44.608056 ┆ -67.935278 ┆ 587.927301        ┆ 227.0         ┆ 227.0                      │
│ 01030500   ┆ Mattawamkeag River near Mattawamkeag, Maine ┆ 45.501111 ┆ -68.305833 ┆ 3675.193129       ┆ 1419.0        ┆ 1419.0                     │
└────────────┴─────────────────────────────────────────────┴───────────┴────────────┴───────────────────┴───────────────┴────────────────────────────┘
```

Latitude and longitude are in decimal degrees. Core `drainage_area_km2` converts
USGS's total drainage area (`drainage_area`, published in square miles)
to square kilometres, while `extra=True` preserves both `drainage_area` and the
contributing drainage area (`contributing_drainage_area`) verbatim in their original
units. Elevation is also in the metadata (`elevation_m`, `elevation_datum`, and
verbatim `altitude`), and USGS describes it as gage or land-surface altitude, so
read [station metadata](../station-metadata.md#interpret-elevations) before
using it.

## Use it in your own study

Pass more gauge identifiers to `pick` and change the dates in `fetch`. Check
`result.issues` and the dates per gauge before combining results with CAMELS.
Before putting both on one axis, remember:

- CAMELS and the numbers above both come from USGS, but CAMELS is a frozen
  version. USGS can revise past values, so the two can differ for the same day.
- Recent values are provisional and USGS may revise them (see the
  [provider page](../providers/us_usgs.md)).
- Check units and the daily time definition on both sides.

Save the table with `result.data.write_parquet("usgs_daily.parquet")`. To keep the
source definitions, outcomes, provenance metadata and `catalogue_provenance_sha256`
fingerprint with it, use `rr.to_bundle(result)` (or
`rr.to_bundle(result, include_provenance=True)` to embed the full Profile 3
catalogue provenance tables for offline inspection with `rr.bundle_provenance(...)`).
The [usage guide](../usage.md) explains issues, time handling and cache reuse.

## Licence, citation and credit

USGS-produced data are in the
[U.S. Public Domain](https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits),
so you can plot and share them, figures included. USGS asks for credit; see the
[USGS provider page](../providers/us_usgs.md#access-terms-and-citation) for the
wording.

The [CAMELS version 1.2 record](https://zenodo.org/records/15529996) gives separate
citations for the time series and catchment attributes. Cite the parts you use.

For streamflow and forcing time series:

- Newman et al. (2014). *A large-sample watershed-scale hydrometeorological dataset
  for the contiguous USA*. UCAR/NCAR.
  [doi:10.5065/D6MW2F4D](https://doi.org/10.5065/D6MW2F4D)
- Newman et al. (2015). *Development of a large-sample watershed-scale
  hydrometeorological dataset for the contiguous USA: dataset characteristics and
  assessment of regional variability in hydrologic model performance*.
  [doi:10.5194/hess-19-209-2015](https://doi.org/10.5194/hess-19-209-2015)

For catchment attributes:

- Addor et al. (2017). *CAMELS: Catchment Attributes and MEteorology for Large-sample Studies*. UCAR/NCAR.
  [doi:10.5065/D6G73C3Q](https://doi.org/10.5065/D6G73C3Q)
- Addor et al. (2017). *The CAMELS data set: catchment attributes and meteorology
  for large-sample studies*.
  [doi:10.5194/hess-21-5293-2017](https://doi.org/10.5194/hess-21-5293-2017)

The observations retrieved here come from USGS, not from the CAMELS archive.
Cite USGS and RivRetrieve as well.
