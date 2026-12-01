# Viewer: pair gauges to SWORD and check the pairs

![The viewer](../docs/viewer.jpg)

Pairs river gauges to SWOT River Database (SWORD) nodes and lets reviewers check each pair on a map. For each gauge it
shows the nearby SWORD nodes and reach lines, the paired node, the distance threshold and the gauge and SWORD
attributes. Reviewers record a decision per gauge (pair, exclude, skip, flag SWORD as wrong, or choose another node by
clicking it) and export the decisions as a CSV file.

## Use

Needs Python 3.10+ (`pip install -r requirements.txt`), SWORD node and reach GeoPackages for your regions
(https://www.swordexplorer.com), and an internet connection for the basemap.
The viewer reads the SWORD v17b GeoPackages used for DFMS.v1 (`<region>_sword_{nodes,reaches}_v17b.gpkg`). SWORD v17c
puts nodes and reaches in one file per continent and renames some fields; the viewer does not read v17c yet.

```bash
python dfm_images.py my_gauges.csv review_out --sword-dir /path/to/SWORD/gpkg --map
python dfm_bundle.py review_out --title "My gauges" --project my_review --zip my_review.zip
```

The input CSV can hold (see `examples/stations_example.csv`):

- USGS site numbers only: located and described through the USGS Water Data API;
- `lat`, `lon` only: points named pt0001, pt0002, ...;
- your own gauge list with `site_no`, `lat`, `lon`, `drainage_area_km2`, ...;
- pairs you already have: add `sword_node_id`, and the pair is checked, not re-paired.

Reviewers open `index.html` in the bundle. `--project` names the browser storage, so use a new name for each review.
To pair without the viewer: `python dfm_pairs.py my_gauges.csv pairs.csv --sword-dir /path/to/SWORD/gpkg`.
Without `--map`, `dfm_images.py` draws a fixed image per gauge instead (`--basemap open | open-cc-by | esri`; `esri` images may not be shared); every
image carries its imagery source and licence. `--help` lists the other options.

## Pairing rules

The same rules built DFMS.v1 (`tests/test_rules_match.py` checks that they agree); constants are in `dfm_common.py`.

| Rule | Value |
|---|---|
| Candidate node | nearest SWORD node (great-circle distance) |
| Distance threshold | max(2 × SWORD node width, 200 m); 500 m when the width is missing |
| Absolute limit | 5 km |
| Drainage area (when the gauge has one) | \|DA − facc\| / max(DA, facc) ≤ 0.30 |
| Not a river match | SWORD lakeflag 1 (lake or reservoir) or 2 (canal) |

Gauges are sorted into review groups: `01_matched`, `02_da_borderline` (distance passes, drainage-area ratio 0.30–0.50),
`03_da_pass_dist_fail` (drainage area passes, node within 2 km but beyond the threshold), `04_no_da_near_miss` (no
drainage area, node within 2 km) and `05_other_unmatched`. A `group` column in the input overrides this.
