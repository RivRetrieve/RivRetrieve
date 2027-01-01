import json
from importlib.metadata import version
from pathlib import Path

import polars as pl
import pytest

import rivretrieve
from rivretrieve import __version__, to_utc
from rivretrieve._internal.catalogues.artifact import load_packaged_catalogue_artifact
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    PROVIDER_INFO_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
)
from rivretrieve._internal.observations import ReceiptMode
from rivretrieve._internal.provider_manifest import BUILTIN_PROVIDER_IDS


def test_version() -> None:
    assert __version__ == version("rivretrieve")


def test_init_public_surface_exports_catalogue_and_retrieval_functions() -> None:
    module_defined_names = [name for name in dir(rivretrieve) if not name.startswith("_")]

    assert "__version__" in vars(rivretrieve)
    assert module_defined_names == [
        "AccountQuotaAllowance",
        "RequestPolicy",
        "ServicePolicyOverride",
        "annotations",
        "as_frame",
        "audit_cache",
        "bundle_provenance",
        "cache_status",
        "clear_cache",
        "describe",
        "download",
        "fetch",
        "fetch_by_provider",
        "find",
        "from_bundle",
        "from_frame",
        "map",
        "metadata",
        "metadata_by_provider",
        "metadata_fields",
        "pick",
        "policy",
        "products",
        "provenance",
        "providers",
        "recover_cache",
        "series",
        "to_bundle",
        "to_utc",
    ]
    removed = (
        "ProviderHandle",
        "CatalogSource",
        "map_stations",
        "observations",
        "product_info",
        "provider",
        "provider_info",
        "stations",
    )
    assert all(not hasattr(rivretrieve, name) for name in removed)
    assert not hasattr(rivretrieve, "source_metadata")
    assert not hasattr(rivretrieve, "ReceiptMode")
    assert ReceiptMode.OMIT.value == "omit"
    assert ReceiptMode.INCLUDE.value == "include"
    assert rivretrieve.to_utc is to_utc


def test_all_packaged_catalogues_expose_exact_reduced_carriers() -> None:
    providers_root = Path(__file__).parents[1] / "src/rivretrieve/_internal/providers"
    expected_station_products = {
        "ar_ina": (10_777, 0, 0),
        "ar_snih": (7_002, 0, 0),
        "at_ehyd": (8_206, 0, 0),
        "au_bom": (146_160, 0, 0),
        "ba_fhmzbih": (180, 0, 0),
        "be_hic": (2_849, 0, 0),
        "be_vmm": (97_309, 0, 0),
        "be_wal": (20_956, 0, 0),
        "bg_nimh": (136, 0, 0),
        "it_bolzano": (150, 0, 0),
        "br_ana": (107_484, 0, 0),
        "ca_eccc": (16_114, 0, 0),
        "ch_foen": (48_276, 0, 0),
        "cl_dga": (1_568, 0, 0),
        "co_ideam": (27_440, 0, 0),
        "cz_chmi": (4_155, 0, 0),
        "de_bayern": (7_116, 0, 0),
        "de_berlin": (918, 0, 0),
        "de_bw": (1_020, 0, 0),
        "de_niwis": (790, 0, 0),
        "de_nrw": (502, 0, 0),
        "de_pegelonline": (3_820, 0, 0),
        "de_rlp": (552, 0, 0),
        "de_sh": (735, 0, 0),
        "dk_vanda": (4_695, 0, 0),
        "ee_est": (1_080, 0, 0),
        "es_aca": (310, 310, 310),
        "es_cedex": (3_016, 0, 0),
        "fi_syke": (7_629, 0, 0),
        # Native inventories acquired 2026-09-21; these are snapshot checks.
        "fr_hubeau": (20_297, 0, 0),
        "fr_hydroportail": (12_818, 0, 0),
        "ie_opw": (4_620, 0, 0),
        "il_iwa": (2_295, 0, 0),
        "is_imo": (198, 187, 187),
        "it_arpae": (525, 496, 525),
        "it_lombardia": (230, 0, 0),
        "it_piemonte": (1_334, 1_219, 1_219),
        "it_sir": (370, 0, 0),
        "it_umbria": (285, 0, 0),
        "lt_lhmt": (194, 0, 0),
        "lv_lvgmc": (148, 0, 0),
        "nl_rws": (5_512, 0, 0),
        "no_nve": (44_118, 0, 0),
        "pa_acp": (34, 0, 0),
        "pe_senamhi": (11_565, 0, 0),
        "pl_imgw": (3_903, 0, 0),
        "se_smhi": (2_012, 0, 0),
        "si_arso": (11_142, 4_038, 4_038),
        "th_thaiwater": (1_650, 0, 0),
        # Modern metadata UTC ranges do not establish calendar observation support.
        "us_usgs": (177_750, 0, 0),
        "uk_ea": (12_502, 0, 0),
        "uk_nrfa": (9_052, 0, 0),
        "za_iucma": (100, 0, 0),
    }
    expected_station_product_columns = (
        "provider_id",
        "station_id",
        "product_id",
        "availability",
        "availability_reason",
        "published_record_start_date",
        "published_record_end_date",
        "last_catalogue_check",
    )
    expected_provider_terms: dict[str, tuple[str | None, str | None]] = {
        "ar_ina": ("Creative Commons Atribución 4.0 Internacional", None),
        "ar_snih": (
            None,
            "Sin embargo, la utilización, reproducción, modificación o distribución de los conjuntos de datos supone siempre la obligación de reconocer, citar y/o enlazar a la entidad SIPH y/o a la/s otras redes que contribuyen al portal web, como fuente de los conjuntos de datos.",
        ),
        "at_ehyd": ("CC BY 4.0", "Datenquelle: ehyd.gv.at"),
        "au_bom": (
            "Unless otherwise noted, all material on this page is licensed under the Creative Commons Attribution Australia Licence",
            "Bureau of Meteorology, © Commonwealth of Australia. Licensed from the Commonwealth of Australia under a Creative Commons Attribution 4.0 International licence.",
        ),
        "ba_fhmzbih": (None, None),
        "be_hic": (
            None,
            "Flanders Hydraulics Research. Measurements and forecasts from the database of the Hydrological Information Centre [DATA]. [date of retrieval: dd/mm/jjjj].",
        ),
        "be_vmm": (
            "modellicentie voor gratis hergebruik Vlaanderen v1.0",
            "Bij hergebruik van de data vermeld je steeds als bron de VMM-website "
            "(bv. https://vmm.vlaanderen.be,  https://waterinfo.vlaanderen.be, "
            "www.zonderisgezonder.be ...) waar je de data hebt verkregen.",
        ),
        "be_wal": (
            None,
            "« Sources des données : Service public de Wallonie » ou « Sources des données : SPW »",
        ),
        "bg_nimh": (
            None,
            "При всяко публикуване, разпространение или интегриране на данните — независимо от формата и целта — потребителят е длъжен ясно и видимо да посочи НИМХ като източник на първичните данни, включително когато данните са обработени, агрегирани или комбинирани с други източници.",
        ),
        "br_ana": (
            "Os dados abertos são disponibilizados livremente para a utilização de toda a sociedade, sem restrição de licenças, patentes ou mecanismos de controle.",
            None,
        ),
        "ca_eccc": (
            "Use of any Information indicates your acceptance of the terms below. The Information Provider grants you a worldwide, royalty-free, perpetual, non-exclusive licence to use the Information, including for commercial purposes, subject to the terms below.",
            "For real-time data retrieved from the Wateroffice web site:“Extracted from the Environment and Climate Change Canada Real-time Hydrometric Data web site (https://wateroffice.ec.gc.ca/mainmenu/real_time_data_index_e.html) on [DATE]” For historical data retrieved from the Wateroffice web site:“Extracted from the Environment and Climate Change Canada Historical Hydrometric Data web site (https://wateroffice.ec.gc.ca/mainmenu/historical_data_index_e.html) on [DATE]” For historical data retrieved from the MDB file:“Extracted from Environment and Climate Change Canada’s HYDAT.mdb, released on [DATE]”",
        ),
        "ch_foen": ("Freie Nutzung. Quellenangabe ist Pflicht.", None),
        "cl_dga": (None, None),
        "co_ideam": (
            "Creative Commons Attribution | Share Alike 4.0 International",
            "Instituto de Hidrología, Meteorología y Estudios Ambientales - IDEAM, Bogotá D.C.",
        ),
        "cz_chmi": (
            "Produkty Českého hydrometeorologického ústavu dostupné na těchto webových stránkách podléhají licenci Creative Commons 4.0 CC-BY.",
            "Dílo smíte sdílet a upravovat za podmínky uvedení původu (zdroje ČHMÚ).",
        ),
        "de_bayern": (
            "Namensnennung 4.0 International (CC BY 4.0)",
            "Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de",
        ),
        "de_berlin": (
            "dl-de/by-2-0",
            "Wasserportal Berlin / [Titel des Datensatzes/ Nummer der Messstelle]",
        ),
        "de_bw": (
            None,
            'Bei der Weiterverwendung der Daten ist an geeigneter Stelle wie folgt auf die LUBW hinzuweisen: „Grundlage: Daten aus dem Umweltinformationssystem (UIS) der LUBW Landesanstalt für Umwelt Baden-Württemberg".',
        ),
        "de_niwis": (None, None),
        "de_nrw": ("Datenlizenz Deutschland – Zero – Version 2.0", None),
        "de_pegelonline": (
            "Informationen, Produkte oder Dienste, die Sie von dieser Website erhalten, dürfen übernommen werden. Dies geschieht auf der Grundlage der Lizenz DL-DE->Zero-2.0",
            None,
        ),
        "de_rlp": ("CC BY 4.0", None),
        "de_sh": (None, None),
        "dk_vanda": (
            "http://publications.europa.eu/resource/authority/licence/CC0",
            "Danmarks Miljøportal",
        ),
        "ee_est": (
            "CC-BY 4.0",
            "Tuginedes keskkonnaseire seaduse § 13 lõikele 4 on riikliku keskkonnaseire andmete kasutamisel ja avaldamisel kohustuslik viidata Keskkonnaagentuurile.",
        ),
        "es_aca": (
            None,
            "Cal citar la font de la informació de la manera següent: Generalitat de Catalunya. Departament de [nom departament]. [organisme autònom, empresa pública], llevat dels casos en què hi hagi una llicència específica, on caldrà reconèixer-ne l'autoria i la titularitat dels drets d'explotació.",
        ),
        "es_cedex": (
            None,
            "Fuente: «© Ministerio para la Transición Ecológica y el Reto Demográfico»",
        ),
        "fi_syke": (
            "Open data distributed by the Finnish Environment Institute (Syke) is licenced under Creative Commons Attribution 4.0 International licence. The data covered by the license can be freely used in any way, provided that the source of the data is mentioned: the name of the licensor and the name of the data.",
            "Example: Groundwater bodies / Source: Finnish Environment Institute (Syke). The detailed source information for each individual dataset can be found on each dataset’s metadata description.",
        ),
        "fr_hubeau": (
            "La réutilisation des Jeux de données est régie par la licence ouverte Etalab, https://www.etalab.gouv.fr/licence-ouverte-open-licence. Les Jeux de données sont donc librement et gratuitement utilisables et réutilisables, y compris dans un but commercial.",
            "L'utilisateur de ces données doit néanmoins veiller à citer l'auteur des Jeux de données.",
        ),
        "fr_hydroportail": (None, None),
        "ie_opw": (
            "CC BY 4.0",
            "Contains Irish Public Sector Information licensed under a Creative Commons Attribution 4.0 International (CC BY 4.0) licence (source http://waterlevel.ie/hydro-data/ - provided by the Office of Public Works.)",
        ),
        "il_iwa": (None, "בשימוש במידע, עליך לציין את מקור המידע."),
        "is_imo": (
            "CC BY 4.0",
            "When open data from the Icelandic Meteorological Office is used under this licence, the source of the information (the Icelandic Meteorological Office), the name of the dataset, and the licence terms must always be cited.",
        ),
        "it_arpae": (
            "Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0)",
            "citare la fonte, indicando “Arpae Emilia-Romagna” e l’indirizzo URL: https://www.arpae.it/, e segnalare se sono state apportate modifiche; fornire un link alla licenza (https://creativecommons.org/licenses/by/4.0/deed.it)",
        ),
        "it_bolzano": (
            "Creative Commons CC0 1.0 Universale - Public Domain Dedication (CC0 1.0)",
            None,
        ),
        "it_lombardia": (None, None),
        "it_piemonte": (
            "Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0)",
            "Fonte: Arpa Piemonte - www.arpa.piemonte.it",
        ),
        "it_sir": (
            "Creative Commons Attribuzione-CondividiAlloStessoModo 4.0 Internazionale (CC BY-SA 4.0)",
            "Settore Idrologico e Geologico Regionale (SIR) - Regione Toscana. Dati distribuiti con licenza Creative Commons CC BY-SA 4.0.",
        ),
        "it_umbria": (
            "CC-BY 4.0",
            "Questo significa che, ove non diversamente specificato, i contenuti di questo sito sono liberamente distribuibili e riutilizzabili, a patto che sia sempre citata la fonte e – ove possibile – riportato l’indirizzo web della pagina originale.",
        ),
        "lt_lhmt": (
            "Per Meteo LT API teikiami duomenys (toliau – duomenys) yra viešai prieinami ir nemokami visuomeniniam naudojimui, platinimui ir tolimesniam apdorojimui, laikantis šių duomenų naudojimo sąlygų: 1) duomenys, jeigu nenustatyta kitaip, teikiami pagal Creative Commons Attribution-ShareAlike 4.0 (CC BY-SA 4.0) tarptautinę duomenų naudojimo licenciją, būtina susipažinti su licencijos sąlygomis;",
            "5) publikuojant, pakartotinai atkartojant ar kitaip naudojant duomenis, būtina nurodyti, kad duomenų šaltinis yra Tarnyba. Nenurodant duomenų šaltinio, gali būti nutraukta prieiga prie duomenų.",
        ),
        "lv_lvgmc": ("CC0-1.0", None),
        "nl_rws": (
            "Op de inhoud van deze website is de Creative Commons zero verklaring (CC0) van toepassing. Dit houdt in dat hergebruik van de inhoud van deze site is toegestaan, tenzij bij een bepaald onderdeel staat aangegeven dat een auteursrechtelijke uitzondering van toepassing is.",
            None,
        ),
        "no_nve": (
            "The data provided by the API is licensed under the Norwegian License for Open Government Data (NLOD) "
            "which is compatible with CC Navngivelse 3.0 Norge (CC BY 3.0).",
            "When using data from this service, if possible, please refer to this service as origin of data.",
        ),
        "pa_acp": (None, None),
        "pe_senamhi": (None, None),
        "pl_imgw": (None, None),
        "se_smhi": (
            "Creative commons Erkännande 4.0 SE",
            None,
        ),
        "si_arso": (
            "Podatki so dostopni pod Creative Commons - Attribution 4.0 International (CC BY 4.0) licenco. (https://creativecommons.org/licenses/by/4.0)",
            "Pri objavi, distribuciji ali uporabi podatkov v kakršnekoli namene je potrebno citirati vir podatkov: Agencije Republike Slovenije za okolje (ali skrajšano: ARSO).",
        ),
        "th_thaiwater": (None, None),
        "uk_ea": (
            "OGL 3",
            "© Environment Agency copyright and/or database right 2015. All rights reserved.",
        ),
        "uk_nrfa": (
            "Click-Through Licence for Access to UK National River Flow Archive Data "
            "Available from the UK Centre for Ecology & Hydrology",
            "Data from the UK National River Flow Archive",
        ),
        "us_usgs": (
            "USGS-authored or produced data and information are considered to be in the U.S. Public Domain.",
            "Example of how to cite USGS Water Data for the Nation in general: U.S. Geological Survey, [2024], USGS Water Data for the Nation: U.S. Geological Survey National Water Information System database, accessed [April 8, 2024], at https://doi.org/10.5066/F7P55KJN.",
        ),
        "za_iucma": (None, None),
    }
    assert set(expected_station_products) == set(BUILTIN_PROVIDER_IDS)
    assert set(expected_provider_terms) == set(BUILTIN_PROVIDER_IDS)
    for provider_id in BUILTIN_PROVIDER_IDS:
        catalogue_path = providers_root / provider_id / "catalogue"
        raw_provider_info = json.loads((catalogue_path / "provider.json").read_text())
        assert set(raw_provider_info) == set(PROVIDER_INFO_CATALOG_SCHEMA.polars_schema)
        assert (raw_provider_info["license"], raw_provider_info["citation"]) == expected_provider_terms[provider_id]

        artifact = load_packaged_catalogue_artifact(catalogue_path, on_issue="raise")
        assert artifact.products.schema == PRODUCT_CATALOG_SCHEMA.polars_schema
        assert artifact.stations.schema == STATION_CATALOG_SCHEMA.polars_schema
        assert artifact.station_products.schema == STATION_PRODUCT_CATALOG_SCHEMA.polars_schema
        row_count, start_count, end_count = expected_station_products[provider_id]
        assert artifact.station_products.height == row_count
        assert tuple(artifact.station_products.columns) == expected_station_product_columns
        assert artifact.station_products.schema["published_record_start_date"] == pl.Date
        assert artifact.station_products.schema["published_record_end_date"] == pl.Date
        assert "start_date" not in artifact.station_products.columns
        assert "end_date" not in artifact.station_products.columns
        assert artifact.station_products["published_record_start_date"].count() == start_count
        assert artifact.station_products["published_record_end_date"].count() == end_count
        assert tuple(artifact.provider_info) == tuple(PROVIDER_INFO_CATALOG_SCHEMA.polars_schema)
        assert (artifact.provider_info["license"], artifact.provider_info["citation"]) == expected_provider_terms[
            provider_id
        ]
        assert "metadata" not in artifact.provider_info


@pytest.mark.derived("research/usgs-modern-coverage/legacy-catalogue/station_products.parquet")
def test_usgs_legacy_calendar_period_claims_remain_independent_evidence(retained_evidence_root: Path) -> None:
    root = Path(__file__).parents[1]
    legacy = pl.read_parquet(
        retained_evidence_root / "research/usgs-modern-coverage/legacy-catalogue/station_products.parquet"
    )
    modern = pl.read_parquet(root / "src/rivretrieve/_internal/providers/us_usgs/catalogue/station_products.parquet")
    assert legacy.height == 157_548
    # Six supported products across the independently reconciled modern station scope.
    assert modern.height == 6 * 29_625
    for column in ("published_record_start_date", "published_record_end_date"):
        assert legacy[column].count() == 57_450
        assert modern[column].count() == 0
