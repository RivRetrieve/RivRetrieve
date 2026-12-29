"""Netherlands Rijkswaterstaat (nl_rws) source declarations for offline discovery."""

from __future__ import annotations

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    AcquisitionRecord,
    FactBinding,
    NativeTableIdentity,
    RecordingReference,
    SourceStatement,
)
from rivretrieve._internal.catalogue_origins import (
    Authored,
    AuthoredValue,
    ConversionName,
    Field,
    MappedCrsConversion,
    NativeColumn,
)
from rivretrieve._internal.catalogues.selected_provenance import (
    SelectedAcquisitionProvenanceSpec,
    StatementRequirement,
    build_selected_acquisition_provenance,
)
from rivretrieve._internal.catalogues.station_metadata import StationMetadataField

from .plugin import PROVIDER_ID

_ETRS89_CRS = MappedCrsConversion(
    ConversionName(f"{PROVIDER_ID}.etrs89_to_epsg4258"),
    mapping={"ETRS89": "EPSG:4258"},
    on_unmapped="error",
)


COPYRIGHT_URL = "https://www.rijkswaterstaat.nl/copyright"
VERIFIED_LICENSE = (
    "Op de inhoud van deze website is de Creative Commons zero verklaring (CC0) van toepassing. "
    "Dit houdt in dat hergebruik van de inhoud van deze site is toegestaan, tenzij bij een bepaald "
    "onderdeel staat aangegeven dat een auteursrechtelijke uitzondering van toepassing is."
)

STATION_CATALOGUE_ORIGINS = {
    "provider_id": Authored(AuthoredValue(str(PROVIDER_ID))),
    "station_id": Field(NativeColumn("Code")),
    "latitude": Field(NativeColumn("Lat")),
    "longitude": Field(NativeColumn("Lon")),
    "crs": Field(NativeColumn("Coordinatenstelsel"), _ETRS89_CRS),
}

STATION_METADATA_NOTICE = (
    "Station metadata from Rijkswaterstaat Waterwebservices DDAPI 2.0 "
    "(https://ddapi20-waterwebservices.rijkswaterstaat.nl). Published under "
    "Public Domain Mark 1.0 / CC0 1.0 (https://www.rijkswaterstaat.nl/copyright, "
    "https://data.overheid.nl/dataset/9442-waterinfo-rijkswateren); recommended "
    "attribution is 'Bron: Rijkswaterstaat – Waterwebservices'. Source station "
    "names and descriptions remain unchanged; this metadata projection is "
    "produced by RivRetrieve."
)

STATION_METADATA_FIELDS: tuple[StationMetadataField, ...] = (
    StationMetadataField("Naam", "String", core_column="station_name"),
    StationMetadataField("Omschrijving", "String"),
)

CATALOGUE_BUILD_DECLARATIONS = (
    (f"maintenance/catalogue/{PROVIDER_ID}/station_metadata.json", None),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "build_acquisition_provenance"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_FIELDS"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/origins.py", "STATION_METADATA_NOTICE"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "build_catalogue"),
    (f"src/rivretrieve/_internal/providers/{PROVIDER_ID}/generate_catalogue.py", "describe_catalogue"),
)

NATIVE_TABLE_REVISION = "cc35ef296dc5801f673476b4fac764a87dd2b40f"
NATIVE_TABLE_ACQUISITION_IDS: tuple[str, ...] = (f"{PROVIDER_ID}_catalogus_2026_11_25",)

CATALOGUE_SUPPORTING_INPUTS: dict[str, tuple[str, ...]] = {
    f"maintenance/catalogue/{PROVIDER_ID}/official/access/copyright.receipt.json": ("source.provider.license",),
}

_CATALOGUE_SOURCE_FACTS = {
    "station": (
        "source.station.ophalen_catalogus_locations",
        "source.station.etrs89_coordinates",
    ),
    "product": ("source.product.aquo_metadata_catalogue",),
    "station_product": ("source.station_product.aquo_metadata_location_links",),
}


_PROVENANCE_SPEC = SelectedAcquisitionProvenanceSpec(
    provider_id=str(PROVIDER_ID),
    issuer="Rijkswaterstaat (Ministerie van Infrastructuur en Waterstaat)",
    operator="Rijkswaterstaat Waterwebservices DDAPI 2.0",
    evidence_description="Selected official Rijkswaterstaat catalogue source",
    carrier_source_facts=_CATALOGUE_SOURCE_FACTS,
    extra_required_facts=("source.provider.license",),
    required_statements=(StatementRequirement("license", require_fact=True),),
    forbidden_statement_kinds=("citation",),
    carrier_transformation_name=f"{PROVIDER_ID} DDAPI 2.0 source facts to canonical {{carrier}}; unestablished facts remain unknown",
    terms_transformation_name="Selected Rijkswaterstaat CC0 copyright terms",
    provider_transformation_name="RivRetrieve Netherlands Rijkswaterstaat identity and offline catalogue capabilities",
)


def build_acquisition_provenance(
    native_identity: NativeTableIdentity,
    recordings: tuple[RecordingReference, ...],
    *,
    acquisitions: tuple[AcquisitionRecord, ...],
    source_bindings: tuple[FactBinding, ...],
    statements: tuple[SourceStatement, ...] = (),
) -> AcquisitionProvenance:
    """Bind selected official Rijkswaterstaat DDAPI 2.0 evidence to catalogue facts."""
    return build_selected_acquisition_provenance(
        _PROVENANCE_SPEC,
        native_identity,
        recordings,
        acquisitions=acquisitions,
        source_bindings=source_bindings,
        statements=statements,
    )
