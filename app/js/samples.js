// Citation metadata only. The drawings are original covers, never paper figures.
// PubMed links can be checked at https://pubmed.ncbi.nlm.nih.gov/{pmid}/
const rows = [
  ["Highly accurate protein structure prediction with AlphaFold", "Jumper et al.", "Nature", 2021, "10.1038/s41586-021-03819-2", "34265844", "Bioinformatics", "Reading"],
  ["Conserved cell types with divergent features in human versus mouse cortex", "Hodge et al.", "Nature", 2019, "10.1038/s41586-019-1506-7", "31435019", "Neuroscience", "Unread"],
  ["The complete sequence of a human genome", "Nurk et al.", "Science", 2022, "10.1126/science.abj6987", "35357919", "Genomics", "Read"],
  ["The hallmarks of aging", "López-Otín et al.", "Cell", 2013, "10.1016/j.cell.2013.05.039", "23746838", "Cell biology", "Read"],
  ["Fern genomes elucidate land plant evolution and cyanobacterial symbioses", "Li et al.", "Nature Plants", 2018, "10.1038/s41477-018-0188-8", "29967517", "Genomics", "Reading"],
  ["A proteome-scale map of the human interactome network", "Rolland et al.", "Cell", 2014, "10.1016/j.cell.2014.10.050", "25416956", "Bioinformatics", "Unread"],
  ["Global warming and recurrent mass bleaching of corals", "Hughes et al.", "Nature", 2017, "10.1038/nature21707", "28300113", "Ecology", "Read"],
  ["A global phylogeny of butterflies reveals their evolutionary history, ancestral hosts and biogeographic origins", "Kawahara et al.", "Nature Ecology & Evolution", 2023, "10.1038/s41559-023-02041-9", "37188966", "Ecology", "Unread"],
  ["A multi-modal parcellation of human cerebral cortex", "Glasser et al.", "Nature", 2016, "10.1038/nature18933", "27437579", "Neuroscience", "Reading"],
  ["Chloroplast genomes of the diatoms Phaeodactylum tricornutum and Thalassiosira pseudonana: comparison with other plastid genomes of the red lineage", "Oudot-Le Secq et al.", "Molecular Genetics and Genomics", 2007, "10.1007/s00438-006-0199-4", "17252281", "Genomics", "Unread"],
  ["Comprehensive Human Red Blood Cell Membrane and Cytoplasmic Proteome Analyses", "Zhang et al.", "Scientific Data", 2026, "10.1038/s41597-026-06792-5", "41654503", "Cell biology", "Unread"],
  ["Accelerated global glacier mass loss in the early twenty-first century", "Hugonnet et al.", "Nature", 2021, "10.1038/s41586-021-03436-z", "33911269", "Ecology", "Read"]
]

export function examples() {
  return rows.map(([title, authors, journal, year, doi, pmid, folder, status], i) => ({
    id: "example-" + i, sample: true, title, authors, journal, year: String(year),
    doi, pmid, folder, status, cover: i, added: rows.length - i, source: "PubMed",
    star: [0, 3, 5, 7].includes(i)
  }))
}
