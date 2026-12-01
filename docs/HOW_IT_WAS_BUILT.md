# How DFM.v1 and DFMS.v1 were built

The scripts in `pipeline/` are cleaned copies of the scripts that built the Zenodo v1.0 files (`dfm_v1_06102026`,
`dfms_v1_07222026`, `dfms_v1_station_matches_07222026`). Cleaning removed comments, dead code and host paths and gave
the files plain names; no constant, filter, rounding, column or output format changed. The originals are kept offline
and are available on request. Logs in `docs/logs/` are copies of the originals with host paths replaced by `<ROOT>`.

## Steps

| Step | Script | Ran | Log |
|---|---|---|---|
| USGS measurements, 73,833 sites | `1_download/usgs_measurements_2025.py` | 2025-02-25 | kept offline (415 MB); every cached response carries `# Retrieved: 2025-02-25` |
| Consolidation, SI units | `2_build_dfm/consolidate_usgs.py` | 2026-01-25 | `consolidate_usgs.log` |
| USGS update, measurements after 2025-02-01 | `1_download/usgs_measurements_2026_update.py` | 2026-01-25 | `usgs_measurements_2026_update.log` |
| Merge of the update | `2_build_dfm/merge_update.py` | 2026-01-26, 2026-02-05 | — |
| USGS site information | `1_download/usgs_site_info.py` | 2026-02-24 | `usgs_site_info.log` |
| Drainage areas from site information | `1_download/usgs_drainage_area.py` | 2026-02-24 | — |
| Brazil import and ANA station join | missing (see below) | 2026-03-26 | — |
| Combined export | `2_build_dfm/export_tables.py` | 2026-04-15 | — |
| Quality flags | `2_build_dfm/quality_flags.py` | 2026-04-15 | — |
| Station metadata (state, altitude, drainage area) | `2_build_dfm/station_metadata.py` | 2026-04-17 | `station_metadata.log` |
| Clean-up and de-duplication (4,022 rows) | `2_build_dfm/cleanup.py` | 2026-04-23 | — |
| USGS channel details (OGC API) | missing (see below) | 2026-04-24 to 04-28 | `usgs_ogc_channel_pull.md` |
| **DFM.v1** | `2_build_dfm/build_dfm.py` | 2026-06-10 | `build_dfm.log` |
| **DFMS.v1** (SWORD match, rules, reviewer decisions) | `3_build_dfms/build_dfms.py` | 2026-07-22 | `build_dfms.log` |
| Figures, tables, Usage Notes numbers, overlap | `4_paper/` | 2026-06 to 2026-11 | — |

The pairing rules are in `3_build_dfms/filters.py` (tested in `tests/test_filters.py`).

## Missing code and logs

**USGS site list** (1.75 M sites, Nov 2024 – Feb 2025): a state-by-state pull of the NWIS site service.

**Brazil import and ANA station join** (2026-03-26). Measurements come from an export provided by SGB (264,398 rows,
1,966 stations, 1913–2025, already in SI units). The export file is not in the repository; its rows are in DFM.v1.
Columns were mapped as follows:

| DFM | SGB export | DFM | SGB export |
|---|---|---|---|
| `site_no` | `EstacaoCodigo` | `measured_area_m2` | `Wet_Area_m2` |
| `measurement_datetime_utc` | `DATE` + `TIME` | `measured_velocity_ms` | `Flow_Speed_m/s` |
| `measurement_nu` | `Number_of_measure` | `calculated_depth_m` | `Depth_m` |
| `discharge_m3s` | `FLOW_m3/s` | `gage_height_m` | `Water_level_meters` |
| `measured_width_m` | `Widht_m` | | |

Station metadata came from ANA `HidroInventario` (`telemetriaws1.ana.gov.br/ServiceANA.asmx/HidroInventario`,
`tpEst=1`, other parameters empty; 24,175 stations). Fields taken: `Codigo`, `Nome`, `Latitude`, `Longitude`,
`Altitude`, `AreaDrenagem`, `RioNome`, `SubBaciaCodigo`, `nmEstado`, `nmMunicipio`. The join `EstacaoCodigo = Codigo`
matched 1,948 of 1,966 stations; all Brazil coordinates in DFM.v1 come from it.

**USGS channel details** (adds `meas_location_cd`, `meas_location_dist_m`, `chan_stability`, `chan_material`,
`velocity_method`): see `docs/logs/usgs_ogc_channel_pull.md`. The raw responses are kept.

**Merge of the reviewer decision files** (July 2026): the latest decision per station was kept. The combined log is
available on request.

## Check

`3_build_dfms/build_dfms.py` was re-run on 2026-09-09 and again on 2026-11-30 (after the files were renamed) against the
deposited DFM.v1, SWORD v17b and the decision log. The Parquet outputs are identical to the deposit (MD5); the `.csv.gz`
outputs are identical after decompression (the gzip header carries a timestamp).

The viewer (`viewer/`) is an update, made in November 2026, of the tool used for the 2026 manual review. The original
tool drew a static image of every pair on Esri World Imagery and bundled the images with a static HTML page in a zip
file. After further interest in the viewer it was made easier to use and new basemaps were added: users now generate the
pairing view for their own gauges, on an interactive map with USGS imagery, the USGS topographic map, Sentinel-2
cloudless and OpenStreetMap. The viewer applies the same pairing rules as the pipeline (`tests/test_rules_match.py`).
