# Public historical catalogue controls

`usgs_registered_baseline.json` retains the complete reconstructed provenance
from the public v4 USGS catalogue. The graph was decoded with
`parse_catalogue_evidence` and `reconstruct_provenance`, not rebuilt by a
provider generator.

The metadata contains the unchanged v4 wide row for station `01010000` and the
packaged `metadata_fields.json` catalog. These cover all adopted fields,
`source_scopes` and the elevation-datum association. The fixture tests
historical projection and declaration validation independently of full
retained-input verification and the ordered historical source oracle. No
publisher response bodies are included.
