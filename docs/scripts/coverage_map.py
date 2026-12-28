"""coverage_map : CatalogueStationIdentities × Admin0Boundaries → CoverageStatusPNG.

Reproduce from the checkout catalogue and Natural Earth 1:50m Admin 0 Countries:

    uv run python docs/scripts/coverage_map.py \
        --out docs/assets/coverage-map.png

The default boundary URL is public. For offline regeneration, pass --world with a
saved copy of that ZIP. Match ADM0_A3, not sovereign ownership of dependencies.
Counts are unique provider/station identities for observation-capable providers;
they do not assert continuous observations or complete national network coverage.
No station coordinates or station CRS assumptions enter this figure.
Planned countries are fetchers in the legacy kratzert/RivRetrieve-Python repository,
merged or in open pull requests, that have no provider here yet, plus unblocked candidate
countries tracked in #870 and South Africa.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import polars as pl

import rivretrieve as rr
from rivretrieve._internal.providers.plugin import load_all_provider_plugins
from rivretrieve._internal.providers.registration import CatalogueOnly

BOUNDARIES = "https://naturalearth.s3.amazonaws.com/50m_cultural/ne_50m_admin_0_countries.zip"
_LEGACY_PROVIDER_COUNTRY = {
    "ar_ina": "ARG",
    "ar_snih": "ARG",
    "at_ehyd": "AUT",
    "au_bom": "AUS",
    "ba_fhmzbih": "BIH",
    "be_wal": "BEL",
    "bg_nimh": "BGR",
    "br_ana": "BRA",
    "ca_eccc": "CAN",
    "ch_foen": "CHE",
    "co_ideam": "COL",
    "cz_chmi": "CZE",
    "de_bayern": "DEU",
    "de_niwis": "DEU",
    "de_pegelonline": "DEU",
    "de_rlp": "DEU",
    "ee_est": "EST",
    "es_aca": "ESP",
    "es_cedex": "ESP",
    "fi_syke": "FIN",
    "fr_hubeau": "FRA",
    "fr_hydroportail": "FRA",
    "ie_opw": "IRL",
    "il_iwa": "ISR",
    "is_imo": "ISL",
    "it_arpae": "ITA",
    "it_bolzano": "ITA",
    "it_piemonte": "ITA",
    "it_sir": "ITA",
    "lv_lvgmc": "LVA",
    "nl_rws": "NLD",
    "no_nve": "NOR",
    "pe_senamhi": "PER",
    "pl_imgw": "POL",
    "se_smhi": "SWE",
    "si_arso": "SVN",
    "th_thaiwater": "THA",
    "uk_ea": "GBR",
    "uk_nrfa": "GBR",
    "usgs_nwis": "USA",
}


def provider_countries() -> dict[str, tuple[str, ...]]:
    """Resolve ISO-3 country codes per built-in provider from plugins, falling back only for unmigrated providers."""
    mapping: dict[str, tuple[str, ...]] = {}
    for plugin in load_all_provider_plugins():
        if plugin.countries:
            mapping[plugin.provider_id] = plugin.countries
        else:
            mapping[plugin.provider_id] = (_LEGACY_PROVIDER_COUNTRY[plugin.provider_id],)
    return mapping


PROVIDER_COUNTRIES: dict[str, tuple[str, ...]] = provider_countries()
PROVIDER_COUNTRY: dict[str, str] = {
    provider_id: codes[0] for provider_id, codes in PROVIDER_COUNTRIES.items() if len(codes) == 1
}
PLANNED_COUNTRY = {
    "GRC": "Greece",
    "KOR": "South Korea",
    "PRT": "Portugal",
    "RWA": "Rwanda",
    "TWN": "Taiwan",
    "ZAF": "South Africa",
}
# Countries with unblocked open provider:port issues (#870) that are not legacy fetchers.
RESEARCHED_COUNTRY = {
    "AFG": "Afghanistan",
    "ARM": "Armenia",
    "BEN": "Benin",
    "BFA": "Burkina Faso",
    "CIV": "Ivory Coast",
    "CMR": "Cameroon",
    "GIN": "Guinea",
    "IDN": "Indonesia",
    "LKA": "Sri Lanka",
    "MEX": "Mexico",
    "MLI": "Mali",
    "MYS": "Malaysia",
    "NER": "Niger",
    "NGA": "Nigeria",
    "NZL": "New Zealand",
    "TCD": "Chad",
}
PLANNED_COUNTRY |= RESEARCHED_COUNTRY
ROBINSON = "ESRI:54030"
LAND = "#E3E8EC"
IMPLEMENTED = "#127B8C"
PLANNED = "#F29E38"


def country_counts(
    stations: pl.DataFrame,
    *,
    countries_by_provider: dict[str, tuple[str, ...]] | None = None,
) -> dict[str, int]:
    """Count distinct provider/station identities, combining providers per country."""
    resolved = PROVIDER_COUNTRIES if countries_by_provider is None else countries_by_provider
    counts: dict[str, int] = {}
    for provider, count in (
        stations.select("provider_id", "station_id").unique().group_by("provider_id").len().iter_rows()
    ):
        for country in resolved[provider]:
            counts[country] = counts.get(country, 0) + count
    if not counts:
        raise ValueError("Coverage requires at least one observation-capable station")
    return counts


def draw(world, stations: pl.DataFrame, out: Path) -> None:
    """Render implemented and planned countries on a transparent sea, without station geometry."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    counts = country_counts(stations)
    missing = counts.keys() - set(world["ADM0_A3"])
    if missing:
        raise ValueError(f"Boundary source lacks ADM0_A3 countries: {sorted(missing)}")
    land = world.loc[world["ADM0_A3"] != "ATA"].copy()
    land["gauges"] = land["ADM0_A3"].map(counts)
    land = land.to_crs(ROBINSON)
    planned = land.loc[land["ADM0_A3"].isin(PLANNED_COUNTRY.keys() - counts.keys())]
    plt.rcParams["hatch.linewidth"] = 0.9
    fig, ax = plt.subplots(figsize=(14, 7))
    land.plot(ax=ax, color=LAND, edgecolor="white", linewidth=0.25)
    land.loc[land["gauges"].notna()].plot(ax=ax, color=IMPLEMENTED, edgecolor="white", linewidth=0.25)
    if not planned.empty:
        planned.plot(ax=ax, facecolor="none", edgecolor=PLANNED, hatch="////", linewidth=0.5)
    ax.set_axis_off()
    ax.margins(0.01)
    fig.subplots_adjust(left=0, right=1, top=1, bottom=0.08)
    handles = [
        Patch(facecolor=IMPLEMENTED, edgecolor="none", label="Implemented"),
        Patch(facecolor="none", edgecolor=PLANNED, hatch="////", label="Coming soon"),
    ]
    fig.legend(
        handles=handles,
        loc="lower center",
        ncol=2,
        fontsize=11,
        handlelength=2.2,
        handleheight=1.2,
        frameon=True,
        facecolor="white",
        edgecolor="none",
        framealpha=1,
        labelcolor="#1F2328",
        borderpad=0.8,
    )
    fig.savefig(out, dpi=200, transparent=True)
    plt.close(fig)


def main() -> None:
    import geopandas as gpd

    parser = argparse.ArgumentParser(description="Draw country coverage by unique gauging station count")
    parser.add_argument("--world", default=BOUNDARIES, help="Natural Earth Admin 0 Countries ZIP or shapefile")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    supported = [
        plugin.provider_id
        for plugin in load_all_provider_plugins()
        if not isinstance(plugin.observations, CatalogueOnly)
    ]
    stations = (
        rr.as_frame(rr.find())
        .filter(pl.col("provider_id").is_in(supported))
        .select("provider_id", "station_id")
        .unique()
    )
    counts = country_counts(stations)
    print(stations.group_by("provider_id").len().sort("provider_id"))
    print(
        f"{sum(counts.values()):,} unique provider-station records; {len(supported)} providers; {len(counts)} countries"
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    draw(gpd.read_file(args.world), stations, args.out)


if __name__ == "__main__":
    main()
