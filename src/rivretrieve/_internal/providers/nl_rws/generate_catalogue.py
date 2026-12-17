"""Rijkswaterstaat DDAPI 2.0 catalogue maintenance : build(NativeTable x OriginDeclarations) -> GeneratedNlRwsCatalogue."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, cast

import polars as pl

if TYPE_CHECKING:
    from rivretrieve._internal.catalogues.artifact import PackagedCatalogArtifact
    from rivretrieve._internal.catalogues.source_series import SourceDescriptions

from rivretrieve._internal.acquisition_provenance import (
    AcquisitionProvenance,
    CatalogueBuildInputs,
    verify_provenance_statement_recordings,
)
from rivretrieve._internal.catalogue_origins import OriginDeclarations, enforce_catalogue_origins
from rivretrieve._internal.catalogues.inputs import (
    guard_catalogue_output_dir,
    read_verified_input_bytes,
    verify_retained_input_files,
    verify_terminal_http_receipt,
)
from rivretrieve._internal.catalogues.native import NativeTable, RetrievedAt, stamp_native_table
from rivretrieve._internal.catalogues.products import product_row
from rivretrieve._internal.catalogues.schemas import (
    PRODUCT_CATALOG_SCHEMA,
    STATION_CATALOG_SCHEMA,
    STATION_PRODUCT_CATALOG_SCHEMA,
    AvailabilityDtype,
    ProductCatalog,
    StationCatalog,
    StationProductCatalog,
)
from rivretrieve._internal.issues import FatalContractError
from rivretrieve._internal.primitives import ProviderId
from rivretrieve._internal.providers.nl_rws.series import (
    ADMITTED_PRODUCT_KEY_TO_ID,
    CATALOGUS_EVIDENCE,
    PRODUCT_BY_ID,
    PRODUCT_DEFINITIONS,
    build_physical_facts,
)

PROVIDER_ID = ProviderId("nl_rws")
PROVIDER_NAME = "Rijkswaterstaat"

NATIVE_SOURCE_SCHEMA = pl.Schema(
    {
        "Code": pl.String,
        "Locatie_MessageID": pl.Int64,
        "Naam": pl.String,
        "Omschrijving": pl.String,
        "Coordinatenstelsel": pl.String,
        "Lat": pl.Float64,
        "Lon": pl.Float64,
    }
)
NATIVE_SCHEMA = pl.Schema({**NATIVE_SOURCE_SCHEMA, "retrieved_at": pl.Datetime(time_unit="us", time_zone="UTC")})

ASSOCIATION_SCHEMA = pl.Schema({"Code": pl.String, "product_id": pl.String})

# Ad-hoc pre-release river-only filter for nl_rws (issue #1179).
# Keeps European Netherlands river, tidal lower-river, and flowing inland canal
# gauges while excluding marine/offshore, Wadden Sea, Ems-Dollard, Zeeland /
# Delta sea-arm and impounded basin, IJsselmeer / Markermeer / Randmeren,
# Caribbean Netherlands (Bonaire), coastal/lake barrier sluice, and isolated
# recreational/swimming-lake stations.
MIN_EUROPEAN_NL_LATITUDE = 50.0
EXCLUDED_WAVE_HEIGHT_GROOTHEDEN: frozenset[str] = frozenset({"Hm0", "H1/3"})
EXCLUDED_STATION_TEXT_PATTERN = re.compile(
    r"km\s*uit\s*de\s*kust|kmuitdekust|strand|triathlon|recreatieplas|"
    r"recreatiepark|recreatiegebied|recreatieoord|recreatieterrein|"
    r"badpaviljoen|camping|rivierabeach|grindgat|zwem|watersportcentrum",
    re.IGNORECASE,
)

EXCLUDED_OFFSHORE_AND_COASTAL_STATIONS: frozenset[str] = frozenset(
    {
        "4epetroleumhaven",
        "7epetroleumhaven",
        "beerkanaal.midden",
        "beneluxhaven",
        "bergenaanzee",
        "bleekersvallei",
        "bloemendaalaanzee",
        "brielle",
        "brielsegat",
        "callantsoog",
        "camperduin",
        "castricumaanzee",
        "dekoog",
        "dekrim",
        "europahaven",
        "grootekeeten",
        "grotevlak",
        "hoekvanholland",
        "hoekvanholland.midden",
        "hoekvanholland.noordoever",
        "hoekvanholland.zuidoever",
        "hollandsekust.noord.windparknoord",
        "hollandsekust.noord.windparkzuid",
        "huisduinen",
        "ijmuiden",
        "ijmuiden.buitenhaven",
        "ijmuiden.buitenhaven.1",
        "ijmuiden.buitenhaven.2",
        "ijmuiden.buitenhaven.3",
        "ijmuiden.buitenhaven.4",
        "ijmuiden.buitenhaven.5",
        "ijmuiden.buitenhaven.6",
        "ijmuiden.buitenhaven.7",
        "ijmuiden.buitenhaven.8",
        "ijmuiden.havenhoofd.zuid",
        "ijmuiden.noordersluis.west",
        "ijmuiden.semafoor",
        "julianadorp",
        "katwijk.paal",
        "katwijkaanzee",
        "katwijkaanzee.boulevard.noord",
        "katwijkaanzee.boulevard.zuid",
        "kijkduin",
        "maasvlakte.amaliahaven",
        "maasvlakte.europahaven",
        "maasvlakte.hartelhaven",
        "mississippihaven",
        "noorderdam",
        "noordwijk.aanzee",
        "noordwijkaanzee.boulevard",
        "oostkapelle",
        "oostvoorne",
        "oranjezon",
        "petten",
        "petten.zuid",
        "rockanje.2eslag",
        "rotterdam.dintelhaven",
        "scheurhaven",
        "scheurwest",
        "scheveningen",
        "scheveningen.buitenhaven",
        "scheveningen.zwartepad",
        "sintmaartenszee",
        "suurhofbrug",
        "suurhofbrug.noordzijde",
        "tennesseehaven",
        "vlaktevanderaan",
        "vrouwenpolder",
        "wassenaarseslag",
        "wielingen",
        "wijkaanzee",
        "zandmotor.monsterterheijde",
        "zandvoortaanzee",
        "zwarteweg.heemskerk",
    }
)

EXCLUDED_WADDEN_AND_EMS_DOLLARD_STATIONS: frozenset[str] = frozenset(
    {
        "ameland.noord",
        "ameland.oost",
        "amelandergat",
        "amsteldiep",
        "blauweslenk.oost",
        "blauweslenk.west",
        "bochtvanwatum",
        "bochtvanwatum.midden.oost",
        "bochtvanwatum.midden.west",
        "boomkensdiep",
        "boontjes",
        "borndiep",
        "bornrif",
        "boschgat",
        "boschgat.west",
        "boschnaad.oost",
        "boschwad",
        "breehorn",
        "breezanddijk",
        "breezanddijk.binnen",
        "breezanddijk.buiten",
        "dantziggat",
        "dantziggat.noord",
        "delfzijl",
        "delfzijl.buitenhaven",
        "denhelder.marsdiep",
        "denhelder.veersteiger",
        "denoever",
        "denoever.spuisluis.binnen",
        "denoever.spuisluizen",
        "denoever.waddenzee.voorhaven",
        "denoever.waddenzee.voorhaven.kolk",
        "doekegat",
        "dollard.hoogzand",
        "dollard.west",
        "doovebalg.midden",
        "doovebalg.oost",
        "doovebalg.west",
        "eemscentrale",
        "eemshaven.haven",
        "eierland",
        "emden.vaarwater",
        "emshornplate",
        "engelsmanplaat",
        "engelsmanplaat.noord",
        "gaatjebocht.noord",
        "gaatjebocht.noordwest",
        "gaatjebocht.west",
        "gatvanschiermonnikoog",
        "geisedam",
        "groningerwad",
        "grootegat.noord",
        "grootegat.zuid",
        "harlingen.havenmond.west",
        "harlingen.vaargeul",
        "harlingen.voorhaven",
        "harlingen.waddenzee",
        "helsdeur",
        "holwerd.veersteiger",
        "holwerderbalg",
        "hond.noord",
        "hoogzand.west",
        "horsborngat",
        "horsbornzand",
        "huibertgat",
        "huibertgat.noordoost",
        "huibertgat.oost",
        "inschot",
        "kimstergat.oost",
        "kimstergat.west",
        "kornwerd",
        "kornwerderzand.voorhaven",
        "kornwerderzand.waddenzee.buitenhaven",
        "kornwerderzand.waddenzee.voorhaven.kolk",
        "langezand",
        "lauwers",
        "lauwers.zuid",
        "lauwersoog.buitenhaven",
        "lauwersoog.havenmond",
        "lauwersoog.spuisluisbuiten",
        "lauwersoog.waddenzee",
        "lutjewad",
        "malzwin",
        "malzwin.marinehaven",
        "marsdiep.noord",
        "molengat",
        "mondvandedollard",
        "mondvandedollard.noord",
        "nieuwestatenzijl.buiten",
        "nieuwestatenzijl.dollard",
        "noorderbalgen",
        "noordmeep.oost",
        "noordpolderzijl",
        "omdraai",
        "oort",
        "oosterhoofd",
        "oosterom",
        "oosterom.oost",
        "oostfriesegaatje",
        "oostfriesegaatje.midden",
        "oostfriesegaatje.noord",
        "oostmahorn",
        "oostmeep",
        "oostmeep.oost",
        "oostmeep.west",
        "oostoever",
        "oterdum",
        "oudewestereems",
        "oudewestereems.noord",
        "paap",
        "pogum",
        "pollendam",
        "ranselgat",
        "ranselgat.zuid",
        "reide",
        "robbengat",
        "robbenplaat",
        "roptazijl",
        "schiermonnikoog.eilanderbalg",
        "schildnoord",
        "schore",
        "schuitengatii",
        "schulpengatii",
        "slenkzuid",
        "smeriggat",
        "spruit",
        "stortemelk",
        "termunterzijl.waddenzee",
        "terschelling.noordzee",
        "terschelling.west",
        "texel.noordzee",
        "texel.oudeschild",
        "texel.westgat",
        "texelstroom",
        "vingegatii",
        "vlieland.haven",
        "vlieland.jachthaven",
        "vliestroom",
        "vliestroom.zuid",
        "vrijheidsplaat",
        "waddenzee.ra",
        "westerhoofd",
        "westkomscheurrak",
        "westmeep",
        "westmeep.west",
        "wierbalg.noord",
        "wierumergronden",
        "wolfshoek",
        "zeehavenkanaal.monding",
        "zoutkamperlaag",
        "zoutkamperlaag.zeegat",
        "zuiderspruit",
        "zuidoostlauwers.noordoost",
        "zuidoostlauwers.noordwest",
        "zuidoostlauwers.oost",
        "zuidoostrak",
        "zuidoostrak.zuid",
        "zwartehaan",
    }
)

EXCLUDED_ZEELAND_AND_DELTA_BASIN_STATIONS: frozenset[str] = frozenset(
    {
        "antwerpen.prosperpolder",
        "arnemuiden.oranjeplaat",
        "bath.boei68",
        "bath.boei71",
        "bergenopzoom",
        "bergenopzoom.noord",
        "binnenschaar",
        "binnenschelde",
        "bochtvanstjacob",
        "bommenede",
        "bommenede.boeigb2",
        "borssele",
        "borssele.noordnol",
        "bovensluis",
        "breskens",
        "breskens.fortfrederikhendrik",
        "breskens.handelshaven",
        "breskens.veerhaven",
        "brouwersdam.binnen",
        "brouwersdam.brouwershavensegat.8",
        "brouwersdam.buiten",
        "brouwersdam.kabbelaarsbank",
        "brouwersdam.spui.binnen.schuif6",
        "brouwersdam.spui.buiten.schuif2",
        "brouwershaven",
        "brouwershavensche.gat.08",
        "bruinisse",
        "bruinisse.binnen",
        "bruinisse.krammersluis.krammerput",
        "bruinisse.krammersluis.laagbekken",
        "bruinisse.krammersluis.oosterschelde.1",
        "bruinisse.krammersluis.oosterschelde.2",
        "bruinisse.krammersluis.volkeraknoord",
        "bruinisse.krammersluis.volkerakzuid",
        "bruinisse.krammersluizen.krammernoord",
        "burghsluis",
        "burghsluis.tussen.westboutenburghsluis",
        "colijnsplaat",
        "denosse",
        "depiet",
        "dinteloord.volkerak",
        "dinteloord.volkerak.voorheenboeinv3",
        "dreischor",
        "dreischor.gemaal",
        "flakkeesespuisluis.meerzijde",
        "galatheahaven",
        "gatvanborssele",
        "geersdijk",
        "goedereede",
        "goedereede.noordzee.meetpaal",
        "gorishoek",
        "grevelingenmeer.hals",
        "hammen.boeih16.plompetoren",
        "hammen.boeih2",
        "hammen.boeih9.gemaal",
        "hammen.oost",
        "hammen.west",
        "hansweert.boeiohmg",
        "hansweert.geul",
        "haringvliet.1",
        "haringvliet.10",
        "haringvliet.2",
        "haringvliet.20",
        "haringvliet.21",
        "haringvliet.22",
        "haringvliet.23",
        "haringvliet.24",
        "haringvliet.25",
        "haringvliet.26",
        "haringvliet.27",
        "haringvliet.28",
        "haringvliet.29",
        "haringvliet.3",
        "haringvliet.30",
        "haringvliet.31",
        "haringvliet.4",
        "haringvliet.44",
        "haringvliet.45",
        "haringvliet.46",
        "haringvliet.47",
        "haringvliet.49",
        "haringvliet.50",
        "haringvliet.51",
        "haringvliet.52",
        "haringvliet.53",
        "haringvliet.ponton.2",
        "haringvlietbrug",
        "haringvlietbrug.1",
        "haringvlietbrug.oost",
        "haringvlietbrug.west",
        "haringvlietsluizen",
        "haringvlietsluizen.binnen",
        "haringvlietsluizen.binnen.noord",
        "haringvlietsluizen.binnen.zuid",
        "hellegat",
        "hellevoetsluis",
        "herkingen",
        "hoedekenskerke.boei4",
        "hoekvanbaarlandboei29",
        "hollandschdiep.1.holldp1",
        "hollandschdiep.10",
        "hollandschdiep.11",
        "hollandschdiep.12",
        "hollandschdiep.13",
        "hollandschdiep.14",
        "hollandschdiep.15",
        "hollandschdiep.16",
        "hollandschdiep.17",
        "hollandschdiep.18",
        "hollandschdiep.19",
        "hollandschdiep.2.holldp02",
        "hollandschdiep.2.holldp2",
        "hollandschdiep.3",
        "hollandschdiep.4",
        "hollandschdiep.5",
        "hollandschdiep.6",
        "hollandschdiep.7",
        "hollandschdiep.8",
        "hollandschdiep.9",
        "hollandschdiep.midden",
        "hollandschdiep.monddordtschekil.west",
        "hollandsdiep.noordwest2",
        "honte",
        "hoofdplaat",
        "hoogeplaten",
        "kabbelaarsbank.grevelingen",
        "kamperland.schotsman",
        "kamperland.schotsman.ruiterplaat",
        "kats.zandkreekdam",
        "kats.zandkreeksluis",
        "kats.zandkreeksluis.kolk1",
        "katsbinnen",
        "keeten.boeikt22.slikkenvanviane",
        "kloosterzande.baalhoek",
        "klundert",
        "kortgene",
        "kortgene.gebrokendak",
        "krabbenkreek",
        "krammer",
        "krammersluizen",
        "krammersluizen.west",
        "kreekrak.noord",
        "kreekrakoudediensthaven",
        "kreekraksluizen",
        "lamswaarde.boei59",
        "lodijkschegat.speelmansplaten",
        "middelharnis",
        "middelharnis.meetboei",
        "molenplaat.midden",
        "neeltjejans.buitenhaven",
        "nieuwvossemeer",
        "numansdorp",
        "nunnenplaatje.zuidwest",
        "oesterdam",
        "oliegeul",
        "oosterschelde.14",
        "oosterschelde.15",
        "oosterschelde.roompotsluis.binnen",
        "ossenisse",
        "ouddorp",
        "ouddorp.depunt.grevelingen",
        "ouddorp.diepeput",
        "pasvanrilland.boei81a",
        "perkpolder.walsoorden",
        "philipsdam.oost",
        "plaatvanoudetonge.oost",
        "prosperpolder",
        "razernijpolder",
        "rilland.bathsespuisluis",
        "rilland.bathsespuisluis.binnen",
        "rilland.bathsespuisluis.buiten",
        "roggenplaatgeulwest",
        "roompot.bekken",
        "saeftinge.boei76",
        "schaarvandenoord",
        "schaarvanspijkerplaat.vlissingen",
        "schaarvanwaarde.boeisvw3",
        "scharendijke.diepeput",
        "scharendijke.repart",
        "scheelhoek",
        "schoreloswal",
        "sintannaland.havensteiger",
        "sintphilipsland.slaak.noord",
        "sintphilipsland.slaak.oost",
        "sintphilipsland.slaak.zuid",
        "slaakdambrug",
        "slijkgat.boeisg14",
        "slijkgat.boeisg18",
        "slikkenvanflakkee",
        "soelekerkepolder.oost",
        "stadaantharingvliet.drinkwaterinnnamepunt",
        "stampersplaat.noord",
        "stavenisse",
        "stellendam.binnen",
        "stellendam.buiten",
        "stellendam.buitenhaven",
        "stellendam.zuiderdiep",
        "terneuzen",
        "terneuzen.boei20",
        "terneuzen.westsluis.buiten",
        "tholen.bergsediepsluis.buiten",
        "tholen.nieuwehaven.boeinh7",
        "valkenisse.boei65",
        "veere",
        "veere.havenmond",
        "veere.schutsluis",
        "veersegat.dam",
        "veersemeer.deelgebied",
        "ventjagersgaatje",
        "vlietepolder",
        "vlissingen",
        "vlissingen.boeissvh",
        "vlissingen.roeiershoofd",
        "volkerak.meetplaats2",
        "vuilegat.hv13",
        "walsoorden",
        "wemeldinge",
        "wemeldinge.oudesluizen",
        "westnieuwland",
        "wilhelminadorp.galgenplaat",
        "willemstad",
        "willemstad.hollandschdiep",
        "willemstad.hollandschdiep.volkerakspuisluis",
        "willemstad.volkerak",
        "willemstad.volkeraksluizen.schuif2",
        "willemstad.volkeraksluizen.schuif3",
        "wissenkerke",
        "wissenkerke.boei7",
        "wolphaartsdijk",
        "yerseke",
        "yerseke.boeipk3",
        "yerseke.verwaterplaats",
        "zandkreek",
        "zandkreek.boeiz1",
        "zandkreeksluis.binnen",
        "zandkreeksluis.inloop.2",
        "zandvliet",
        "zierikzee",
        "zierikzee.deval",
        "zijpe",
        "zuidergat.boei44",
    }
)

EXCLUDED_IJSSELMEER_AND_RANDMEREN_STATIONS: frozenset[str] = frozenset(
    {
        "almere.hollandsebrug",
        "andijk",
        "andijk.ijsselmeer",
        "dehegegerzen.oudemirdum",
        "dehollepoarte.makkum",
        "denoever.ijsselmeer.binnenhaven",
        "denoever.ijsselmeer.stevinsluizen.zuid",
        "denoever.ijsselmeer.vaargeul",
        "deoudepol",
        "deral",
        "deven",
        "deweed",
        "dezwaan",
        "dronten.reevesluis.drontermeer",
        "dronten.reevesluis.vossemeer",
        "dronten.roggebotsluis.drontermeer",
        "dronten.roggebotsluis.vossemeer",
        "drontermeerdijk.km0p4",
        "durgerdam",
        "edam",
        "eekt",
        "eemmeerdijk.km23",
        "elburg.elburgerbrug",
        "enkhuizen",
        "enkhuizerzand",
        "ermelo",
        "flevocentrale",
        "friesekust.ijsselmeer",
        "gammels",
        "gooierhoofdzomerkade",
        "gooimeer.midden",
        "hardersluis.noord",
        "hardersluis.zuid",
        "harderwijk.ijsselmeer",
        "hindeloopen",
        "hooft",
        "hoorn",
        "hoorn.hoornschehop.meetpaal43",
        "hoornschehop",
        "horn",
        "houtrib",
        "houtribdijk.ijsselmeer",
        "huizen",
        "huizen.dedodehond",
        "huizen.harderwijkerzand",
        "hulshorst.badhoophuizen",
        "ijsselmeer.wagenpad",
        "itsoal.workum",
        "kadoelen.zwanediep",
        "ketelhaven.ketelmeer",
        "kornwerderzand.ijsselmeer.binnenhaven",
        "kornwerderzand.ijsselmeer.middelgronden",
        "kornwerderzand.ijsselmeer.spui",
        "kornwerderzand.ijsselmeer.spuihavenzuid",
        "kornwerderzand.ijsselmeer.vaargeul",
        "krabbersgat.buiten",
        "krabbersgat.ijsselmeer",
        "krabbersgat.markermeer",
        "kuilvanmarken",
        "lelystad",
        "lelystad.haven",
        "lelystad.houtribbaai",
        "lelystad.houtribhoek",
        "lelystad.houtribsluis.noord",
        "lelystad.houtribsluis.zuid",
        "lelystad.julianapad.markermeer",
        "lemmer.ijsselmeer",
        "lemmer.ijsselmeer.woudagemaal",
        "makkum.sluis.buiten",
        "marken.vuurtoren",
        "markengouwzee",
        "markermeer.noordoost",
        "medemblik.vooroever.hetnesbos",
        "medemblik.vooroever.vlietsingelpoel",
        "mirnserklif.mirns",
        "molkwerum.molkwerum",
        "muiden.haven",
        "muiderberg",
        "munnikplaat",
        "naarden",
        "naarderbos",
        "nijkerk.2",
        "nijkerk.nijkerkernauw",
        "nijkerk.nijkerkersluis",
        "nijkerk.nuldernauw",
        "nulderhoek",
        "oosterdijk",
        "oosterleek",
        "oostvaardersdiep",
        "oranjesluizen.oost",
        "oudemirdum",
        "oudezeug",
        "oudnaarden",
        "oudvalkeveen",
        "paardenboer",
        "pampus.noord",
        "pampus.oost",
        "pampus.west",
        "pottengat",
        "ramsdiep",
        "ramspolbrug.ramsdiep",
        "ramspolkering.ketelmeer",
        "reve",
        "roggebotsluis.roggebotbrug",
        "rotterdamsehoek",
        "schellingwoude",
        "schellinkhouterdijk.hoorn",
        "schokkerhaven",
        "schokland",
        "slobbeland.volendam",
        "spakenburg",
        "stavoren.gemaalhoogland.buiten",
        "stavoren.ijsselmeer",
        "steilebank",
        "swifterbant.ketelmeer",
        "uitdam",
        "urk",
        "valvanurk",
        "veluwemeer.midden",
        "vooroeverandijkkoopmanspolder",
        "vossemeerdijkkm0p3",
        "vrouwezand",
        "warder",
        "wieringen.ijsselmeer.oost",
        "wolderwijd.midden",
        "zonenvreugd.hoorn",
        "zuidermeerdijk",
    }
)

EXCLUDED_INLAND_LAKE_AND_RECREATION_STATIONS: frozenset[str] = frozenset(
    {
        "aalst.deneswaarden",
        "bemmelsewaard",
        "debisonbaai",
        "degoudenham.demaaslanden",
        "degoudenham.demaasterp",
        "degoudenham.hanzeland",
        "demosterdpot",
        "gelresend.noordzijde",
        "gravenbol",
        "heeswijksekampen",
        "kerkdriel.dezandmeren.noord",
        "kerkdriel.dezandmeren.westzijde",
        "kraaijenbergseplassen.2",
        "kraaijenbergseplassen.3",
        "loenderveenseplas",
        "maasgouw.dilkensplas.1",
        "middelwaard",
        "olburgen.zwarteschaar",
        "oolerplas",
        "plasvanwijck.heteren",
        "plaswrceijsden",
        "plaswrceijsden.oostmaarland.noord",
        "portaisola",
        "rhederlaag.giesekop",
        "rhederlaag.noordoever",
        "tullentwaal.oost",
        "tullentwaal.west",
        "wellseind",
        "wessem.molengreend",
        "zwanenbad",
    }
)

EXCLUDED_STATIONS: frozenset[str] = (
    EXCLUDED_OFFSHORE_AND_COASTAL_STATIONS
    | EXCLUDED_WADDEN_AND_EMS_DOLLARD_STATIONS
    | EXCLUDED_ZEELAND_AND_DELTA_BASIN_STATIONS
    | EXCLUDED_IJSSELMEER_AND_RANDMEREN_STATIONS
    | EXCLUDED_INLAND_LAKE_AND_RECREATION_STATIONS
)


@dataclass(frozen=True)
class GeneratedNlRwsCatalogue:
    provider_info: dict[str, object]
    products: ProductCatalog
    stations: StationCatalog
    station_products: StationProductCatalog
    acquisition_provenance: AcquisitionProvenance


def _as_dict(value: object) -> dict[str, object] | None:
    if isinstance(value, dict):
        return cast("dict[str, object]", value)
    return None


def _nested_code(entry: dict[str, object], key: str) -> str:
    nested = _as_dict(entry.get(key))
    if nested is not None:
        code = nested.get("Code")
        if isinstance(code, str):
            return code
    return ""


def _is_excluded_non_river_station(
    loc_row: Mapping[str, object],
    *,
    wave_location_ids: set[int],
) -> bool:
    code = str(loc_row["Code"])
    lid = loc_row["Locatie_MessageID"]
    lat = loc_row["Lat"]
    if isinstance(lid, int) and not isinstance(lid, bool) and lid in wave_location_ids:
        return True
    if isinstance(lat, (int, float)) and not isinstance(lat, bool) and float(lat) < MIN_EUROPEAN_NL_LATITUDE:
        return True
    if code in EXCLUDED_STATIONS:
        return True
    text = f"{code} {loc_row['Naam']} {loc_row['Omschrijving']}"
    return EXCLUDED_STATION_TEXT_PATTERN.search(text) is not None


def station_native_table(
    catalogus_doc: Mapping[str, object],
    *,
    retrieved_at: RetrievedAt,
) -> tuple[NativeTable, pl.DataFrame]:
    """Extract the river-related OW meting station native table and deduplicated product links."""
    locs_raw = catalogus_doc.get("LocatieLijst")
    meta_raw = catalogus_doc.get("AquoMetadataLijst")
    xref_raw = catalogus_doc.get("AquoMetadataLocatieLijst")
    if not isinstance(locs_raw, list) or not isinstance(meta_raw, list) or not isinstance(xref_raw, list):
        raise FatalContractError("nl_rws OphalenCatalogus payload missing required list fields")

    # Map admitted AquoMetadata_MessageID -> product_id and record wave-height metadata IDs
    meta_to_product: dict[int, str] = {}
    wave_meta_ids: set[int] = set()
    for raw_entry in meta_raw:
        entry = _as_dict(raw_entry)
        if entry is None:
            continue
        mid = entry.get("AquoMetadata_MessageID")
        grootheid = _nested_code(entry, "Grootheid")
        if grootheid in EXCLUDED_WAVE_HEIGHT_GROOTHEDEN and isinstance(mid, int) and not isinstance(mid, bool):
            wave_meta_ids.add(mid)
        if _nested_code(entry, "Compartiment") != "OW":
            continue
        if entry.get("ProcesType") != "meting":
            continue
        if _nested_code(entry, "Groepering") != "":
            continue
        key = (
            grootheid,
            _nested_code(entry, "Eenheid"),
            _nested_code(entry, "Hoedanigheid"),
            _nested_code(entry, "WaardeBewerkingsMethode"),
        )
        product_id = ADMITTED_PRODUCT_KEY_TO_ID.get(key)
        if product_id is None:
            continue
        if not isinstance(mid, int) or isinstance(mid, bool):
            raise FatalContractError(f"nl_rws AquoMetadata entry has invalid AquoMetadata_MessageID: {mid!r}")
        meta_to_product[mid] = product_id

    # Validate all locations and index by Locatie_MessageID
    seen_codes: set[str] = set()
    loc_by_id: dict[int, dict[str, object]] = {}
    for raw_loc in locs_raw:
        loc = _as_dict(raw_loc)
        if loc is None:
            raise FatalContractError("nl_rws LocatieLijst entry must be a mapping")
        code = loc.get("Code")
        lid = loc.get("Locatie_MessageID")
        naam = loc.get("Naam")
        oms = loc.get("Omschrijving")
        crs = loc.get("Coordinatenstelsel")
        lat = loc.get("Lat")
        lon = loc.get("Lon")
        if not isinstance(code, str) or not code.strip():
            raise FatalContractError(f"nl_rws location has invalid Code: {code!r}")
        if code in seen_codes:
            raise FatalContractError(f"nl_rws LocatieLijst has duplicate Code: {code!r}")
        seen_codes.add(code)
        if not isinstance(lid, int) or isinstance(lid, bool):
            raise FatalContractError(f"nl_rws location {code!r} has invalid Locatie_MessageID: {lid!r}")
        if lid in loc_by_id:
            raise FatalContractError(f"nl_rws LocatieLijst has duplicate Locatie_MessageID: {lid!r}")
        if not isinstance(naam, str) or not naam.strip():
            raise FatalContractError(f"nl_rws location {code!r} has blank or invalid Naam: {naam!r}")
        if oms is not None and not isinstance(oms, str):
            raise FatalContractError(f"nl_rws location {code!r} has invalid Omschrijving: {oms!r}")
        if crs != "ETRS89":
            raise FatalContractError(
                f"nl_rws location {code!r} has unexpected Coordinatenstelsel (expected ETRS89): {crs!r}"
            )
        if (
            not isinstance(lat, (int, float))
            or not isinstance(lon, (int, float))
            or isinstance(lat, bool)
            or isinstance(lon, bool)
        ):
            raise FatalContractError(f"nl_rws location {code!r} has missing or non-numeric Lat/Lon")
        loc_by_id[lid] = {
            "Code": code,
            "Locatie_MessageID": lid,
            "Naam": naam,
            "Omschrijving": oms if oms is not None else "",
            "Coordinatenstelsel": crs,
            "Lat": float(lat),
            "Lon": float(lon),
        }

    # Identify locations linked to marine/lake wave-height metadata (Hm0, H1/3)
    wave_location_ids: set[int] = set()
    for raw_link in xref_raw:
        link = _as_dict(raw_link)
        if link is None:
            continue
        mid = link.get("AquoMetaData_MessageID")
        if mid is None:
            mid = link.get("AquoMetadata_MessageID")
        lid = link.get("Locatie_MessageID")
        if (
            isinstance(mid, int)
            and not isinstance(mid, bool)
            and isinstance(lid, int)
            and not isinstance(lid, bool)
            and mid in wave_meta_ids
        ):
            wave_location_ids.add(lid)

    excluded_codes: set[str] = {
        str(row["Code"])
        for row in loc_by_id.values()
        if _is_excluded_non_river_station(row, wave_location_ids=wave_location_ids)
    }

    # Resolve deduplicated (Code, product_id) pairs for retained river-related stations
    pairs: set[tuple[str, str]] = set()
    admitted_codes: set[str] = set()
    for raw_link in xref_raw:
        link = _as_dict(raw_link)
        if link is None:
            continue
        mid = link.get("AquoMetaData_MessageID")
        if mid is None:
            mid = link.get("AquoMetadata_MessageID")
        lid = link.get("Locatie_MessageID")
        if not isinstance(mid, int) or isinstance(mid, bool) or not isinstance(lid, int) or isinstance(lid, bool):
            continue
        product_id = meta_to_product.get(mid)
        if product_id is None:
            continue
        loc_row = loc_by_id.get(lid)
        if loc_row is None:
            continue
        code = str(loc_row["Code"])
        if code in excluded_codes:
            continue
        pairs.add((code, product_id))
        admitted_codes.add(code)

    native_rows = [row for row in loc_by_id.values() if row["Code"] in admitted_codes]
    if not native_rows:
        raise FatalContractError("nl_rws OphalenCatalogus produced no in-scope OW meting stations")

    source = pl.DataFrame(native_rows, schema=NATIVE_SOURCE_SCHEMA).sort("Code")
    associations = pl.DataFrame(
        [{"Code": code, "product_id": pid} for code, pid in sorted(pairs)],
        schema=ASSOCIATION_SCHEMA,
    )
    return stamp_native_table(source, retrieved_at), associations


def build_products() -> ProductCatalog:
    rows = [
        product_row(
            PROVIDER_ID,
            d.product_id,
            d.native_id,
            build_physical_facts(d, time_zone_offset=None),
        )
        for d in PRODUCT_DEFINITIONS
    ]
    return pl.DataFrame(rows, schema=PRODUCT_CATALOG_SCHEMA.polars_schema).sort("product_id")


def build_stations(native_table: NativeTable) -> StationCatalog:
    rows = [
        {
            "provider_id": PROVIDER_ID,
            "station_id": row["Code"],
            "latitude": row["Lat"],
            "longitude": row["Lon"],
            "crs": "EPSG:4258",
        }
        for row in native_table.data.iter_rows(named=True)
    ]
    return pl.DataFrame(rows, schema=STATION_CATALOG_SCHEMA.polars_schema).sort("station_id")


def build_station_products(
    *,
    station_ids: list[str],
    associations: pl.DataFrame,
    catalogue_date: date,
) -> StationProductCatalog:
    witnessed = {(row["Code"], row["product_id"]) for row in associations.iter_rows(named=True)}
    rows = [
        {
            "provider_id": PROVIDER_ID,
            "station_id": station_id,
            "product_id": d.product_id,
            "availability": "available" if (station_id, d.product_id) in witnessed else "unknown",
            "availability_reason": None
            if (station_id, d.product_id) in witnessed
            else "Not linked in Rijkswaterstaat DDAPI 2.0 AquoMetadataLocatieLijst for this product",
            "published_record_start_date": None,
            "published_record_end_date": None,
            "last_catalogue_check": catalogue_date,
        }
        for station_id in station_ids
        for d in PRODUCT_DEFINITIONS
    ]
    return pl.DataFrame(rows, schema=STATION_PRODUCT_CATALOG_SCHEMA.polars_schema).with_columns(
        pl.col("availability").cast(AvailabilityDtype)
    )


def build_provider_info(
    catalogue_date: date,
    *,
    license_text: str | None,
    citation_text: str | None,
) -> dict[str, object]:
    return {
        "provider_id": PROVIDER_ID,
        "name": PROVIDER_NAME,
        "live_stations": False,
        "live_products": False,
        "live_station_products": False,
        "bulk_observations": "none",
        "catalogue_version": catalogue_date.isoformat(),
        "license": license_text,
        "citation": citation_text,
    }


def build_catalogue(
    native_table: NativeTable,
    origins: OriginDeclarations,
    *,
    associations: pl.DataFrame,
    checked_on: date,
    provenance: AcquisitionProvenance,
) -> GeneratedNlRwsCatalogue:
    """Assemble the official Netherlands Rijkswaterstaat (nl_rws) offline catalogue."""
    if native_table.data.schema != NATIVE_SCHEMA:
        raise FatalContractError("nl_rws native table does not have the exact required schema")
    if native_table.data.is_empty():
        raise FatalContractError("nl_rws native table must not be empty")
    products = build_products()
    stations = build_stations(native_table)
    enforce_catalogue_origins(PROVIDER_ID, origins, native_table, stations)
    station_products = build_station_products(
        station_ids=stations["station_id"].to_list(),
        associations=associations,
        catalogue_date=checked_on,
    )
    if provenance is None or provenance.provider_id != "nl_rws":
        raise FatalContractError("Official nl_rws catalogue requires its selected acquisition provenance")
    statements = {
        statement.kind: statement.exact_text for source in provenance.source_records for statement in source.statements
    }
    provider_info = build_provider_info(
        checked_on,
        license_text=statements.get("license"),
        citation_text=statements.get("citation"),
    )
    from rivretrieve._internal.catalogues.artifact import packaged_catalogue_artifact_from_components

    packaged_catalogue_artifact_from_components(
        provider_info,
        products,
        stations,
        station_products,
        acquisition_provenance=provenance,
        on_issue="raise",
    )
    return GeneratedNlRwsCatalogue(provider_info, products, stations, station_products, provenance)


def describe_catalogue(artifact: PackagedCatalogArtifact) -> SourceDescriptions:
    """Build catalogue-tier source descriptions for nl_rws offline discovery.

    Catalogue metadata carries no ``Tijdstip`` offsets, so ``time_zone`` stays
    ``not_established`` here; runtime responses establish explicit offsets in
    ``series.py``. Unestablished product semantics (NVT cadence/statistic,
    GEM24H day anchor, and PLAATSLR vertical-reference category) remain
    ``not_established``.
    """
    from rivretrieve._internal.catalogues.source_series import SourceDescription, SourceDescriptions
    from rivretrieve._internal.source_series import SourceIdentity

    descriptions: list[SourceDescription] = []
    for row in artifact.products.iter_rows(named=True):
        product_id = str(row["product_id"])
        definition = PRODUCT_BY_ID[product_id]
        facts = build_physical_facts(definition, time_zone_offset=None, facts_id=product_id)
        descriptions.append(
            SourceDescription(
                product_id=product_id,
                native_coordinate=row["native_id"],
                identity=SourceIdentity(
                    namespace=f"nl_rws/{product_id}",
                    origin="response",
                    description=(
                        "Rijkswaterstaat DDAPI 2.0 AquoMetadata physical/aggregation product "
                        "(Compartiment=OW, ProcesType=meting, Groepering=''); distinct "
                        "WaardeBepalingsMethode series are separated at retrieval/parse time"
                    ),
                    evidence=(CATALOGUS_EVIDENCE,),
                ),
                facts=(facts,),
            )
        )
    return SourceDescriptions(provider_id="nl_rws", descriptions=tuple(descriptions))


def write_catalogue(
    catalogue: GeneratedNlRwsCatalogue,
    out_dir: Path | str,
    *,
    build_inputs: CatalogueBuildInputs,
    native_table: NativeTable,
) -> None:
    """Publish candidate runtime tables through the shared evidence-aware publication path."""
    from rivretrieve._internal.catalogues.publication import publish_catalogue_dir
    from rivretrieve._internal.providers.nl_rws.origins import (
        STATION_CATALOGUE_ORIGINS,
        STATION_METADATA_FIELDS,
        STATION_METADATA_NOTICE,
    )

    publish_catalogue_dir(
        Path(out_dir),
        provider_info=catalogue.provider_info,
        products=catalogue.products,
        stations=catalogue.stations,
        station_products=catalogue.station_products,
        provenance=catalogue.acquisition_provenance,
        origins=(STATION_CATALOGUE_ORIGINS,),
        build_inputs=build_inputs,
        native_table=native_table,
        metadata_fields=STATION_METADATA_FIELDS,
        station_metadata_notice=STATION_METADATA_NOTICE,
        source_describer=describe_catalogue,
    )


@dataclass(frozen=True)
class CatalogueSources:
    native_table: NativeTable
    associations: pl.DataFrame
    checked_on: date
    provenance: AcquisitionProvenance


def _parse_utc_timestamp(value: object, label: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise FatalContractError(f"nl_rws receipt {label} must be a non-empty ISO-8601 UTC timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise FatalContractError(f"nl_rws receipt {label} has invalid timestamp {value!r}") from error
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise FatalContractError(f"nl_rws receipt {label} must use UTC (+00:00), got {value!r}")
    return parsed


def read_catalogue_sources(
    evidence_root: Path,
    *,
    input_receipt: object,
) -> CatalogueSources:
    """Read and verify retained nl_rws OphalenCatalogus, acquisition receipts, and native.parquet inputs offline."""
    from rivretrieve._internal.acquisition_provenance import (
        AcquisitionRecord,
        FactBinding,
        NativeTableIdentity,
        RecordingReference,
        RetainedInputReceipt,
        SourceStatement,
    )
    from rivretrieve._internal.catalogues.native import read_native_table
    from rivretrieve._internal.providers.nl_rws import origins

    if not isinstance(input_receipt, RetainedInputReceipt):
        raise FatalContractError("nl_rws catalogue build requires a RetainedInputReceipt")

    verify_retained_input_files(input_receipt, evidence_root)
    selected = {item.consumer_path: item for item in input_receipt.inputs}

    catalogus_rel = "maintenance/catalogue/nl_rws/official/access/01b_catalogus_extended.json"
    receipts_rel = "maintenance/catalogue/nl_rws/official/access/acquisition-receipts.json"
    copyright_rel = "maintenance/catalogue/nl_rws/official/access/copyright.body"
    copyright_receipt_rel = "maintenance/catalogue/nl_rws/official/access/copyright.receipt.json"
    native_rel = "maintenance/catalogue/nl_rws/official/native.parquet"

    native_member = selected.get(native_rel)
    if native_member is None:
        raise FatalContractError("nl_rws build requires native.parquet in input receipt")
    retained_native = read_native_table(
        evidence_root / native_rel,
        expected_sha256=native_member.sha256,
        expected_byte_size=native_member.byte_size,
    )
    native_rev = native_member.archive_revision
    native_sha = native_member.sha256
    native_size = native_member.byte_size

    catalogus_bytes = read_verified_input_bytes(
        evidence_root, catalogus_rel, input_receipt=input_receipt, label="nl_rws retained input"
    )
    receipts_bytes = read_verified_input_bytes(
        evidence_root, receipts_rel, input_receipt=input_receipt, label="nl_rws retained input"
    )
    copyright_bytes = read_verified_input_bytes(
        evidence_root, copyright_rel, input_receipt=input_receipt, label="nl_rws retained input"
    )
    copyright_receipt_bytes = read_verified_input_bytes(
        evidence_root, copyright_receipt_rel, input_receipt=input_receipt, label="nl_rws retained input"
    )
    catalogus_sha256 = selected[catalogus_rel].sha256
    catalogus_size = len(catalogus_bytes)
    copyright_sha256 = selected[copyright_rel].sha256
    _, copyright_retrieved_at, copyright_media_type = verify_terminal_http_receipt(
        copyright_receipt_bytes,
        copyright_bytes,
        source_url=origins.COPYRIGHT_URL,
        media_type_exact="text/html",
        expected_body_file="copyright.body",
        error_message="nl_rws retained copyright receipt violates its acquisition identity",
    )

    try:
        catalogus_doc = json.loads(catalogus_bytes)
        receipts_doc = json.loads(receipts_bytes)
    except (ValueError, UnicodeDecodeError) as error:
        raise FatalContractError("nl_rws retained JSON input could not be decoded") from error

    if not isinstance(receipts_doc, dict):
        raise FatalContractError("nl_rws acquisition-receipts.json must be a JSON object")
    acquired_date_raw = receipts_doc.get("acquired_date")
    if not isinstance(acquired_date_raw, str):
        raise FatalContractError("nl_rws acquisition-receipts.json missing acquired_date string")
    try:
        checked_on = date.fromisoformat(acquired_date_raw)
    except ValueError as error:
        raise FatalContractError(f"nl_rws invalid acquired_date in receipts: {acquired_date_raw!r}") from error

    raw_requests = receipts_doc.get("requests")
    if not isinstance(raw_requests, list) or not raw_requests:
        raise FatalContractError("nl_rws acquisition-receipts.json missing requests list")
    request_entries = [entry for entry in raw_requests if isinstance(entry, dict)]
    if len(request_entries) != len(raw_requests):
        raise FatalContractError("nl_rws acquisition-receipts.json entries must be JSON objects")

    catalogus_matches = [entry for entry in request_entries if entry.get("file") == "01b_catalogus_extended.json"]
    if len(catalogus_matches) != 1:
        raise FatalContractError(
            "nl_rws acquisition-receipts.json must contain exactly one entry for 01b_catalogus_extended.json"
        )
    cat_entry = catalogus_matches[0]
    if cat_entry.get("sha256") != catalogus_sha256:
        raise FatalContractError("nl_rws 01b_catalogus_extended.json sha256 disagrees with acquisition-receipts.json")
    if cat_entry.get("bytes") != catalogus_size:
        raise FatalContractError(
            "nl_rws 01b_catalogus_extended.json byte count disagrees with acquisition-receipts.json"
        )
    catalogus_url = cat_entry.get("url")
    if not isinstance(catalogus_url, str) or not catalogus_url:
        raise FatalContractError("nl_rws 01b_catalogus_extended.json entry missing url in acquisition-receipts.json")
    catalogus_retrieved_at = _parse_utc_timestamp(cat_entry.get("utc"), "01b_catalogus_extended.json")

    native, associations = station_native_table(catalogus_doc, retrieved_at=RetrievedAt(catalogus_retrieved_at))
    if not native.data.equals(retained_native.data):
        raise FatalContractError("nl_rws recomputed native table differs from its separately retained identity")

    provenance = origins.build_acquisition_provenance(
        NativeTableIdentity(
            location_kind="retained",
            repository_path=native_rel,
            revision=native_rev,
            sha256=native_sha,
            byte_size=native_size,
        ),
        (
            RecordingReference(
                recording_id="nl_rws_catalogus_extended",
                repository_path=catalogus_rel,
                source_url=catalogus_url,
                retrieved_at=catalogus_retrieved_at,
                media_type="application/json",
                sha256=catalogus_sha256,
            ),
            RecordingReference(
                recording_id="nl_rws_copyright_html",
                repository_path=copyright_rel,
                source_url=origins.COPYRIGHT_URL,
                retrieved_at=copyright_retrieved_at,
                media_type=copyright_media_type,
                sha256=copyright_sha256,
            ),
        ),
        acquisitions=(
            AcquisitionRecord(
                acquisition_id="nl_rws_catalogus_2026_11_25",
                method="http_request",
                instant_type="retrieval",
                description="Extended DDAPI 2.0 OphalenCatalogus snapshot (nl_rws-access-2026-11-25-v1)",
                requested_from=(catalogus_url,),
                retrieved_at_start=catalogus_retrieved_at,
                recording_ids=("nl_rws_catalogus_extended",),
            ),
            AcquisitionRecord(
                acquisition_id="nl_rws_terms_2026_12_16",
                method="http_request",
                instant_type="retrieval",
                description="Rijkswaterstaat copyright page CC0 notice (nl_rws-copyright-2026-12-16-v1)",
                requested_from=(origins.COPYRIGHT_URL,),
                retrieved_at_start=copyright_retrieved_at,
                recording_ids=("nl_rws_copyright_html",),
            ),
        ),
        source_bindings=(
            FactBinding(
                fact_group="nl_rws_catalogus_source",
                facts=(
                    "source.station.ophalen_catalogus_locations",
                    "source.station.etrs89_coordinates",
                    "source.product.aquo_metadata_catalogue",
                    "source.station_product.aquo_metadata_location_links",
                ),
                source_id="nl_rws",
                acquisition_id="nl_rws_catalogus_2026_11_25",
            ),
            FactBinding(
                fact_group="nl_rws_terms_source",
                facts=("source.provider.license",),
                source_id="nl_rws",
                acquisition_id="nl_rws_terms_2026_12_16",
            ),
        ),
        statements=(
            SourceStatement(
                kind="license",
                exact_text=origins.VERIFIED_LICENSE,
                recording_id="nl_rws_copyright_html",
                fact="source.provider.license",
            ),
        ),
    )
    verify_provenance_statement_recordings(provenance, evidence_root)
    return CatalogueSources(native, associations, checked_on, provenance)


def main(argv: list[str] | None = None) -> int:
    """Compose an offline official nl_rws catalogue candidate outside source checkouts."""
    import argparse

    from rivretrieve._internal.acquisition_provenance import RetainedInputReceipt
    from rivretrieve._internal.providers.nl_rws.origins import STATION_CATALOGUE_ORIGINS

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--input-receipt", type=Path, required=True)
    parser.add_argument("--build-inputs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    evidence_root = args.evidence_root.resolve(strict=True)
    output = guard_catalogue_output_dir(args.out, evidence_root, allow_empty_existing=True)
    receipt = RetainedInputReceipt.model_validate_json(args.input_receipt.read_bytes())
    sources = read_catalogue_sources(evidence_root, input_receipt=receipt)
    catalogue = build_catalogue(
        sources.native_table,
        STATION_CATALOGUE_ORIGINS,
        associations=sources.associations,
        checked_on=sources.checked_on,
        provenance=sources.provenance,
    )
    write_catalogue(
        catalogue,
        output,
        build_inputs=CatalogueBuildInputs.model_validate_json(args.build_inputs.read_bytes()),
        native_table=sources.native_table,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
