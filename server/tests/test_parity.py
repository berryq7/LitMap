"""Parity tests: server/parsing.py must match web/js/core.js exactly.

The fixture server/tests/fixtures/core_js_parity.json was produced by running
the real web/js/core.js (+ web/js/demo.js) in headless Chrome on the same
inputs reproduced below. Any difference in normalization, parsing, dedupe,
record ids or pool fingerprints fails these tests.
"""

import json
from pathlib import Path

import pytest

from server import parsing

FIXTURE = Path(__file__).parent / "fixtures" / "core_js_parity.json"


@pytest.fixture(scope="module")
def js():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


WOS_SAMPLE = (
    "FN SCOPUS\nVR 1.0\nPT J\nTI First paper\nPY 2021\nSO Journal A\nDI 10.1/a\n"
    "AB Some abstract here.\nER\n\nPT J\nTI First paper\nPY 2021\nSO Journal A\nDI 10.1/a\n"
    "AB Some abstract here.\nER\n\nPT J\nTI Second paper\nPY 2022\nSO Journal B\nDI 10.1/b\n"
    "AB Another abstract.\nER\n\nEF\n"
)

CSV_SAMPLE = "\r\n".join(
    [
        "﻿Title,Year,Journal,DOI,Abstract,Author Keywords,Authors,Document Type",
        '"Birds, cities and ""green"" space",2020,Journal C,https://doi.org/10.2/C,'
        '"Line one\nLine two",urban birds,"Doe J, Roe K",Article',
        'Shorter title,2019,Journal D,,,,"Smith A",Review',
        "Shorter title,2018,Journal E,10.9/e,,,,",
        ",,,,,,,",
    ]
) + "\r\n"

WOS_CONT = (
    "PT J\nTI Multi line\n   title continued\nPY 2023\nSO Journal F\nDI doi: 10.3/F\n"
    "AB First part of abstract\n   second part\n   third part\nDE kw1; kw2\nER\nEF\n"
)

# Mirror of web/js/demo.js RAW (title, year, journal, doi, abstract, author_keywords, authors).
DEMO_RAW = [
    ["Urban green space connectivity and bird diversity in European cities", 2021, "Journal of Applied Ecology", "10.1111/1365-2664.13801",
     "We assessed how connectivity of urban green spaces relates to bird species richness across 24 European cities. Landscape connectivity was measured with graph-based metrics, and bird communities were surveyed along transects. Results show that higher patch connectivity supports higher native bird diversity, while species richness declines with impervious surface cover.",
     "urban ecology; connectivity; birds; biodiversity", "Lindgren E, Moretti M"],
    ["Fragmentation of riparian forests and avian community structure", 2019, "Biological Conservation", "10.1016/j.biocon.2019.108312",
     "Riparian forest fragments in agricultural landscapes were surveyed for breeding birds over three seasons. We tested whether fragment size and isolation explain changes in community composition. Isolation was a strong predictor of specialist bird loss, suggesting that corridor restoration is needed.",
     "riparian forest; fragmentation; birds; corridors", "Santos R, Oliveira P"],
    ["A global synthesis of temperature effects on insect phenology", 2020, "Nature Ecology & Evolution", "10.1038/s41559-020-1194-9",
     "Using 1,200 time series from six continents, we quantify shifts in insect emergence timing under warming. Mean first-appearance advanced by 2.3 days per decade. No bird or vegetation variables were measured.",
     "phenology; climate warming; insects", "Huang J, Zhao L"],
    ["Connectivity metrics for urban park networks: a methodological review", 2022, "Landscape and Urban Planning", "10.1016/j.landurbplan.2022.104511",
     "We review graph-theoretic and circuit-theory approaches to quantifying park connectivity, and discuss how structural connectivity differs from functional connectivity for dispersing organisms. Few studies validate connectivity metrics against actual bird movement data.",
     "connectivity; urban parks; graph theory", "Novak A, Weiss B"],
    ["Citizen science reveals bird assemblages along urban–rural gradients", 2018, "Ecography", "10.1111/ecog.03612",
     "Citizen science observations from 3,500 sites were used to model bird assemblage turnover along an urban–rural gradient. Generalist species increased toward city centers while specialists declined. Connectivity of green infrastructure moderated this turnover.",
     "citizen science; urban gradient; birds", "Gardner T, Kim S"],
    ["Soil microbial diversity under contrasting land-use intensities", 2020, "Soil Biology & Biochemistry", "10.1016/j.soilbio.2020.107890",
     "We compared bacterial and fungal communities across forest, pasture and cropland soils using amplicon sequencing. Land-use intensity reduced microbial richness but had no effect on avian or plant communities, which were not sampled.",
     "soil microbes; land use; diversity", "Petersen K, Duarte L"],
    ["Green roofs as stepping stones for migratory songbirds", 2023, "Urban Ecosystems", "10.1007/s11252-023-01355-8",
     "Stopover use of green roofs by migratory songbirds was monitored by radio telemetry in two cities. Roof connectivity within 2 km predicted stopover duration, indicating that small green roofs can function as stepping stones when networks are well connected.",
     "green roofs; migratory birds; stepping stones; connectivity", "Berg M, Alvarez C"],
    ["The role of hedgerows in maintaining woodland bird populations", 2017, "Agriculture, Ecosystems & Environment", "10.1016/j.agee.2017.05.014",
     "Breeding bird density in woodland patches was compared between landscapes with and without hedgerow networks. Hedgerow connectivity increased woodland bird occupancy by 34%, highlighting the value of linear features in farmland.",
     "hedgerows; woodland birds; connectivity", "Fischer J, Weber N"],
    ["Marine protected areas and fish biomass: a meta-analysis", 2021, "Fish and Fisheries", "10.1111/faf.12544",
     "We synthesized 210 studies on marine protected areas and report average increases in fish biomass inside reserves. Terrestrial birds and urban green space were outside the scope of this review.",
     "marine protected areas; fish biomass; meta-analysis", "Costa V, Rahman A"],
    ["Functional connectivity of street-tree networks for urban birds", 2024, "Landscape Ecology", "10.1007/s10980-024-01822-3",
     "We combined movement simulation with empirical bird counts to evaluate street-tree network connectivity. Functional connectivity explained bird species richness better than total tree cover alone, supporting network-based urban planning.",
     "street trees; functional connectivity; urban birds", "Yamamoto S, Patel D"],
    ["Effects of light pollution on nocturnal bird migration", 2019, "Journal of Avian Biology", "10.1111/jav.02045",
     "Nocturnal migration calls were recorded along an artificial-light gradient. Artificial lighting increased disorientation risk near urban centers, but green-space connectivity was not measured.",
     "light pollution; bird migration; urban", "Kovacs A, Reed T"],
    ["Designing connected green infrastructure for urban biodiversity", 2022, "Current Landscape Ecology Reports", "10.1007/s40823-022-00071-9",
     "A conceptual paper proposing design principles for connected urban green infrastructure. We synthesize evidence that connectivity, patch quality and matrix permeability jointly shape bird diversity, and identify the lack of functional connectivity validation as a key research gap.",
     "green infrastructure; connectivity; urban biodiversity; birds", "Müller F, Chen Y"],
]


def demo_wos_text() -> str:
    tag = {"title": "TI", "year": "PY", "journal": "SO", "doi": "DI", "abstract": "AB",
           "author_keywords": "DE", "authors": "AU"}
    cols = ["title", "year", "journal", "doi", "abstract", "author_keywords", "authors"]
    out = "FN SCOPUS\nVR 1.0\n"
    for row in DEMO_RAW:
        out += "PT J\n"
        for c, v in zip(cols, row):
            out += f"{tag[c]} {v}\n"
        out += "ER\n\n"
    return out + "EF\n"


def test_normalization_parity(js):
    assert parsing.normalize_doi("https://doi.org/10.1111/ABC.123") == js["normDoi1"]
    assert parsing.normalize_doi("doi: 10.1111/ABC.123") == js["normDoi2"]
    assert parsing.normalize_doi("http://dx.doi.org/10.1/X ") == js["normDoi3"]
    assert parsing.normalize_title("Urban Green-Space & Birds!") == js["normTitle"]


def test_fnv1a_parity(js):
    assert parsing.fnv1a("") == js["fnv1aEmpty"]
    assert parsing.fnv1a("hello") == js["fnv1aHello"]
    assert parsing.fnv1a("鸟类 connectivity\n") == js["fnv1aUnicode"]


def test_wos_sample_parity(js):
    assert parsing.import_file("sample.txt", WOS_SAMPLE) == js["sample"]


def test_demo_pool_parity(js):
    result = parsing.import_file("demo.txt", demo_wos_text())
    assert result == js["demo"]
    assert result["validation"]["uniqueCount"] == 12
    assert result["validation"]["fingerprint"] == "b45bd0cb-12"


def test_csv_parity(js):
    assert parsing.import_file("sample.csv", CSV_SAMPLE) == js["csv"]


def test_wos_continuation_lines_parity(js):
    assert parsing.import_file("cont.txt", WOS_CONT) == js["wosCont"]


def test_dedupe_short_titles_parity(js):
    rows = [
        {"title": "Shorter title", "doi": ""},
        {"title": "Shorter title", "doi": ""},
        {"title": "A sufficiently long title here", "doi": ""},
        {"title": "A sufficiently long title here!", "doi": ""},
    ]
    assert parsing.dedupe(rows) == js["dedupeShort"]


def test_error_branches_parity(js):
    assert parsing.is_citation_report("Citation Report\nTimes Cited\n2020 5 3") is js["citationReport"]
    assert parsing.import_file("x.ris", "TY  - JOUR") == js["ris"]
    assert parsing.import_file("empty.txt", "FN x\nVR 1.0\nEF\n") == js["empty"]


def test_golden_expectations_in_python():
    # The same numbers asserted by web/tests/golden.html.
    result = parsing.import_file("sample.txt", WOS_SAMPLE)
    assert result["validation"]["uniqueCount"] == 2
    assert result["validation"]["duplicates"] == 1
    assert result["records"][0]["title"] == "First paper"
    assert result["records"][0]["year"] == 2021
    assert result["validation"]["missingAbstract"] == 0
    assert [r["rec_id"] for r in result["records"]] == ["R001", "R002"]

    # Chinese column aliases are accepted exactly as in core.js FIELD_ALIASES.
    csv_cn = "文献标题,出版年,期刊,DOI,摘要,作者关键词\n中文标题,2020,期刊A,10.9/z,摘要,关键词\n"
    res = parsing.import_file("cn.csv", csv_cn)
    assert res["records"][0]["title"] == "中文标题"
    assert res["records"][0]["year"] == 2020
    assert res["records"][0]["journal"] == "期刊A"
    assert res["records"][0]["author_keywords"] == "关键词"


def test_pool_fingerprint_stability():
    text = demo_wos_text()
    a = parsing.import_file("demo.txt", text)["validation"]["fingerprint"]
    b = parsing.import_file("demo.txt", text)["validation"]["fingerprint"]
    assert a == b == parsing.pool_fingerprint(parsing.parse_wos_text(text))
