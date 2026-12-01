"""Filesystem layout for the DFM.v1 / DFMS.v1 pipeline.

Every script imports its input and output locations from here. Override any of
them with an environment variable; the defaults assume a ``data/`` directory next
to this file.

    DFM_DATA      builds, decision logs, nwis_site_info/, dated *Export/ dirs   (was .../SWOT/data/List1_DFM)
    DFM_RAW_RDB   per-site NWIS RDB caches: rdb_files/, rdb_files_update_jan2026/, all_stations.csv
                                                                                (was .../SWOT_vol2/{Feb24/usgs_data,usgs_data})
    DFM_INTL      SGB measurement export and ANA inventory                       (was .../SWOT/data/International_DFM)
    SWORD_DIR     SWORD v17b GeoPackages ({na,sa}_sword_{nodes,reaches}_v17b.gpkg)
    DFM_FIG       figure output directory
    DFM_TABLES    table output directory (pipeline/4_paper; default tables/)
    DFM_EXTERNAL  HyG, HYDRoSWOT and RSQ downloads for external_overlap.py (default DATA/external)
"""
import os
from pathlib import Path

REPO = Path(__file__).resolve().parent


def _env(name: str, default: Path) -> Path:
    return Path(os.environ.get(name, default))


DATA = _env("DFM_DATA", REPO / "data")
RAW_RDB = _env("DFM_RAW_RDB", DATA / "raw_rdb")
INTL = _env("DFM_INTL", DATA / "international")
SWORD_DIR = _env("SWORD_DIR", DATA / "SWORD" / "SWORDv17" / "gpkg")
FIG_DIR = _env("DFM_FIG", REPO / "figures")
