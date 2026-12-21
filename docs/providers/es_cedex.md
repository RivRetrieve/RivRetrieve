# Spain: MITECO & CEDEX Anuario de Aforos

[Documentation index](../README.md) · [Usage](../usage.md)

> **Port in progress (Step 2 — Catalogue only):** `es_cedex` currently exposes the
> verified offline Format v4 station catalogue and station metadata (`rr.find`,
> `rr.metadata`, `rr.metadata_fields`, `rr.describe`, `rr.provenance`). Series
> physical semantics, bulk observation download/compilation, and complete
> provider documentation will follow in subsequent steps on `port/es-cedex`.

| | |
|---|---|
| Provider | `es_cedex` |
| Country | Spain |
| Published by | Ministerio para la Transición Ecológica y el Reto Demográfico (MITECO) and Centro de Estudios Hidrográficos (CEH) del CEDEX (compiling 9 *Confederaciones Hidrográficas* plus Augas de Galicia) |
| Read from | CEDEX *Anuario de Aforos* per-basin CSV portal (`ceh.cedex.es/anuarioaforos/demarcaciones.asp`, edition 2021–2022) |
| Quantities | Discharge, stage |
| Stations in the catalogue | 1,508 river gauging stations (953 in service, 555 historical) across 10 basins (9 inter-community basins plus Galicia Costa; excludes Catalonia internal basins `es_aca`) |
| Station metadata | Station name (`lugar`), water-body name (`corriente`), station drainage area (`suprest`, `km²`), station elevation (`alti`, `m`, no published vertical datum), plus `gr_cuenca`, `munombre`, `prov_nombre`, `serv`, `cod_saih`, `suprcnc` (`km²`), `altimax` (`m`), `comentario`, and `observ1` via `extra=True`. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit (`ceh.cedex.es` negotiates static RSA TLSv1.2 `AES256-GCM-SHA384`). Inspect with `rr.policy("es_cedex")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | No SPDX licence identifier; MITECO authorizes free reuse with attribution (`Fuente: «© Ministerio para la Transición Ecológica y el Reto Demográfico»`) under [MITECO IDE Anuario de Aforos](https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/agua/anuario-de-aforos.html) and [MITECO Aviso Legal](https://www.miteco.gob.es/es/atencion-al-ciudadano/aviso-legal.html) (Ley 37/2007 RISP). CEH–CEDEX's site-wide [Aviso Legal](https://ceh.cedex.es/web/aviso_legal.htm) carries general website restrictions and portal data include provisional/informative caveats |
| Agency documentation | [CEDEX Anuario de Aforos](https://ceh.cedex.es/anuarioaforos/default.asp), [MITECO Sistema de Información del Anuario de Aforos](https://www.miteco.gob.es/es/agua/temas/evaluacion-de-los-recursos-hidricos/sistema-informacion-anuario-aforos.html) |
