# DFMCode

Code for DFM.v1 and DFMS.v1 (Zenodo, https://doi.org/10.5281/zenodo.21656490, CC BY 4.0), described in *Discharge field
measurements from the United States and Brazil with a SWORD-linked subset* (Scientific Data). DFM is an archive of
discharge field measurements; DFMS is the subset of stations paired to a node of the SWOT River Database (SWORD).

## Viewer: pair your own gauges to SWORD and check them (`viewer/`)

Works with DFMS stations or any gauge list (USGS site numbers, coordinates, or existing pairs). It shows each gauge with
nearby SWORD nodes on an interactive map and records a decision per gauge in a CSV file.

```bash
pip install -r viewer/requirements.txt
python viewer/dfm_images.py my_gauges.csv review_out --sword-dir /path/to/SWORD/gpkg --map
python viewer/dfm_bundle.py review_out --title "My gauges" --project my_review   # then open review_out/index.html
```

Details and pairing rules: `viewer/README.md`.

![The viewer: a USGS gauge (yellow) paired to a SWORD node (magenta), with the gauge, match and SWORD attributes on the right](docs/viewer.jpg)
*USGS 07374000, Mississippi River at Baton Rouge, on the USGS topographic map (The National Map, public domain).*

## Pipeline: the code that built the datasets (`pipeline/`)

| Folder | Contents |
|---|---|
| `1_download/` | USGS measurement downloads (2025, 2026 update), USGS site information and drainage areas |
| `2_build_dfm/` | consolidation and SI units, merge, quality flags, station metadata, de-duplication, DFM.v1 |
| `3_build_dfms/` | SWORD v17b matching, distance / drainage-area / lake rules, reviewer decisions, DFMS.v1 |
| `4_paper/` | Figures 1–4, Tables 2–3, Usage Notes numbers, overlap with HyG, HYDRoSWOT and RSQ |

`docs/HOW_IT_WAS_BUILT.md` lists when each step ran and its log. `docs/data_dictionary.csv` describes every column.
`docs/dfms_v1_pairs_under_revision.csv` lists 22 DFMS.v1 pairs found to be wrong after release.

Rebuilding DFMS.v1 from the deposited DFM.v1 reproduces the deposit exactly (identical Parquet files):

```bash
conda env create -f environment.yml && conda activate dfm-v1
export DFM_DATA=/path/to/data SWORD_DIR=/path/to/SWORD/gpkg   # paths: dfm_paths.py
python pipeline/3_build_dfms/build_dfms.py                    # ~4 min, ~8 GB RAM
python -m pytest tests/
```

## Inputs

- **SWORD v17b** for North and South America (Altenau et al., https://doi.org/10.5281/zenodo.15299138, CC BY 4.0).
  SWORD has since moved to v17c. DFMS.v1 stays on v17b; we plan to re-match the stations and release a new DFMS version
  after SWORD v18 is released.
- **Reviewer decision log** (`dfms_review_decisions_combined_07222026.csv`): available from the authors on request;
  `build_dfms.py` needs it.
- **USGS measurements**: the NWIS measurements service (`nwis.waterdata.usgs.gov/nwis/measurements`, expanded RDB) used in 2025–2026 is closed (replaced by
  `api.waterdata.usgs.gov`), so the download scripts no longer run; the cached responses are available on request.
- **Brazil measurements and stations**: measurements at stations of Brazil's national hydrometeorological network,
  provided by the Serviço Geológico do Brasil (Geological Survey of Brazil, SGB) as an export file (not in this repository; its rows are in DFM.v1).
  Station metadata came from the ANA `HidroInventario` service (closed on 2026-06-30). ANA network data are published as
  open data under Brazil's federal open-data policy (Decreto 8.777/2016); please credit ANA and SGB.

## Licence and citation

Code: MIT (`LICENSE`). Data: CC BY 4.0. Cite the Data Descriptor and the dataset DOI (`CITATION.cff`).
