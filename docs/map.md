---
title: Global River Gauge Station Map
description: Interactive map of catalogued river discharge, stage, and water temperature gauging stations worldwide across national and regional providers in RivRetrieve.
---

<div class="station-map-bar" markdown="1">
<div class="station-map-bar__title">
<h1>Global river gauge station map</h1>
<span class="station-map-bar__stats"><!-- rivretrieve:map-stats --></span>
</div>
<div class="station-map-bar__links" markdown="1">
[About this map](#about-the-station-map)
[All providers](providers/index.md)
</div>
</div>

<iframe id="station-explorer" title="Station catalogue and Python request builder" src="../assets/station-explorer/index.html"></iframe>

<section class="station-map-overview" markdown="1">

## About the station map

<!-- rivretrieve:map-summary -->

Use the map panel to filter stations by provider, physical quantity (discharge,
stage, or water temperature), sampling frequency, and statistic, then copy the
generated `rivretrieve` Python snippet to fetch observations locally.

### Practical notes

- **Offline catalogue:** The map displays stations from RivRetrieve's packaged
  catalogue. Filtering happens in the browser without contacting upstream
  agencies.
- **Stations without coordinates:** Gauges that have no published coordinates
  in their source catalogue remain selectable by station ID in Python
  (`rr.find()` and `rr.pick()`), but do not appear on the map.
- **Availability:** A station being listed on the map does not guarantee
  continuous observations for every quantity or requested period.

### Next steps

- [River data providers](providers/index.md): full provider directory with
  station counts, credential requirements, and data reuse terms.
- [Usage guide](usage.md): run `rr.find()`, `rr.pick()`, and `rr.fetch()` from
  Python, inspect retrieval issues, and work with source annotations.
- [Station metadata](station-metadata.md): inspect station names, water-body
  names, coordinates, drainage areas, and elevations offline.

</section>
