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
countries tracked in #870.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import polars as pl

import rivretrieve as rr
from rivretrieve._internal.providers.plugin import load_all_provider_plugins
from rivretrieve._internal.providers.registration import CatalogueOnly

BOUNDARIES = "https://naturalearth.s3.amazonaws.com/50m_cultural/ne_50m_admin_0_countries.zip"


def provider_countries() -> dict[str, tuple[str, ...]]:
    """Resolve ISO-3 country codes per built-in provider from plugins."""
    return {plugin.provider_id: plugin.countries for plugin in load_all_provider_plugins()}


PROVIDER_COUNTRIES: dict[str, tuple[str, ...]] = provider_countries()
PLANNED_COUNTRY = {
    "GRC": "Greece",
    "KOR": "South Korea",
    "PRT": "Portugal",
    "RWA": "Rwanda",
    "TWN": "Taiwan",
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
    _render_map(world, stations, out, transparent=True, figsize=(14, 7), dpi=200)


def draw_social_card(world, stations: pl.DataFrame, out: Path) -> None:
    """Render an opaque 1200x630 social preview card (Bluesky, X, Open Graph)."""
    _render_map(
        world,
        stations,
        out,
        transparent=False,
        figsize=(12, 6.3),
        dpi=100,
        title="RivRetrieve",
        subtitle="Global river gauge data in Python",
    )


def _render_map(
    world,
    stations: pl.DataFrame,
    out: Path,
    *,
    transparent: bool,
    figsize: tuple[float, float],
    dpi: int,
    title: str | None = None,
    subtitle: str | None = None,
) -> None:
    """Render implemented and planned countries without station geometry."""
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
    fig, ax = plt.subplots(figsize=figsize, dpi=dpi)
    if not transparent:
        fig.patch.set_facecolor("white")
        ax.set_facecolor("white")
    land.plot(ax=ax, color=LAND, edgecolor="white", linewidth=0.25)
    land.loc[land["gauges"].notna()].plot(ax=ax, color=IMPLEMENTED, edgecolor="white", linewidth=0.25)
    if not planned.empty:
        planned.plot(ax=ax, facecolor="none", edgecolor=PLANNED, hatch="////", linewidth=0.5)
    ax.set_axis_off()
    ax.margins(0.01)
    if title:
        fig.subplots_adjust(left=0.02, right=0.98, top=0.84, bottom=0.10)
        fig.text(0.5, 0.935, title, ha="center", va="top", fontsize=22, fontweight="bold", color="#0F172A")
        if subtitle:
            fig.text(0.5, 0.875, subtitle, ha="center", va="top", fontsize=12.5, color="#475569")
    else:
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
        borderpad=0.6 if title else 0.8,
    )
    fig.savefig(out, dpi=dpi, transparent=transparent, facecolor="none" if transparent else "white")
    plt.close(fig)


def main() -> None:
    import geopandas as gpd

    parser = argparse.ArgumentParser(description="Draw country coverage by unique gauging station count")
    parser.add_argument("--world", default=BOUNDARIES, help="Natural Earth Admin 0 Countries ZIP or shapefile")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--social-out",
        type=Path,
        default=None,
        help="Output path for the opaque 1200x630 Open Graph social card (defaults to social-card.png beside --out)",
    )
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
    world = gpd.read_file(args.world)
    draw(world, stations, args.out)
    social_out = args.social_out or args.out.with_name("social-card.png")
    social_out.parent.mkdir(parents=True, exist_ok=True)
    draw_social_card(world, stations, social_out)


if __name__ == "__main__":
    main()
