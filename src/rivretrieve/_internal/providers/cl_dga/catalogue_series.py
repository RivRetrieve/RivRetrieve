"""Source-series catalogue descriptions for Chile DGA historical discharge."""

from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
from rivretrieve._internal.catalogues.source_descriptions import generic_source_descriptions
from rivretrieve._internal.catalogues.source_series import SourceDescriptions
from rivretrieve._internal.providers.cl_dga.series import SERIES_MAPPINGS


def describe_catalogue(artifact: PackagedCatalogArtifact) -> SourceDescriptions:
    """Describe packaged Chile DGA historical products using established physical facts."""
    return generic_source_descriptions(artifact, None, mappings=SERIES_MAPPINGS)
