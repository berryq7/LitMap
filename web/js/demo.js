/* Fictional demo records (12) so the full workflow can be tried without any licensed WoS data. */
(function (root) {
  "use strict";
  const RAW = [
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
     "green infrastructure; connectivity; urban biodiversity; birds", "Müller F, Chen Y"]
  ];
  const COLS = ["title", "year", "journal", "doi", "abstract", "author_keywords", "authors"];
  function records() {
    return RAW.map((r, i) => {
      const o = { rec_id: "R" + String(i + 1).padStart(3, "0") };
      COLS.forEach((c, j) => { o[c] = r[j]; });
      o.doc_type = "Article";
      o.keywords_plus = "";
      o.addresses = "";
      return o;
    });
  }
  function wosText() {
    const tag = { title: "TI", year: "PY", journal: "SO", doi: "DI", abstract: "AB", author_keywords: "DE", authors: "AU", doc_type: "DT" };
    let out = "FN SCOPUS\nVR 1.0\n";
    RAW.forEach(r => {
      out += "PT J\n";
      COLS.forEach((c, j) => { out += tag[c] + " " + r[j] + "\n"; });
      out += "ER\n\n";
    });
    return out + "EF\n";
  }
  root.LitDemo = { records, wosText };
})(window);
