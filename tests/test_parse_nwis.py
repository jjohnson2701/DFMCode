"""Tests for NWIS site-RDB parsing (site_no and drain_area_va extraction)."""

import pytest
import textwrap
from pathlib import Path
import pandas as pd
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline" / "1_download"))
from usgs_drainage_area import parse_nwis_rdb_batch, collect_drainage_areas


SAMPLE_RDB = textwrap.dedent("""\
    #
    # U.S. Geological Survey
    # retrieved: 2026-01-01 00:00:00
    #
    agency_cd\tsite_no\tstation_nm\tsite_tp_cd\tlat_va\tlong_va\tdec_lat_va\tdec_long_va\tcoord_meth_cd\tcoord_acy_cd\tcoord_datum_cd\tdec_coord_datum_cd\tdistrict_cd\tstate_cd\tcounty_cd\tcountry_cd\tland_net_ds\tmap_nm\tmap_scale_fc\talt_va\talt_meth_cd\talt_acy_va\talt_datum_cd\thuc_cd\tbasin_cd\ttopo_cd\tinstruments_cd\tconstruction_dt\tinventory_dt\tdrain_area_va\tcontrib_drain_area_va\ttz_cd\tlocal_time_fg\treliability_cd\tgw_file_cd\tnat_aqfr_cd\taqfr_cd\taqfr_type_cd\twell_depth_va\thole_depth_va\tdepth_src_cd\tproject_no
    5s\t15s\t50s\t7s\t16s\t16s\t16n\t16n\t1s\t1s\t10s\t10s\t3s\t2s\t3s\t2s\t23s\t20s\t8s\t8s\t1s\t3s\t10s\t16s\t2s\t1s\t30s\t8s\t8s\t8s\t8s\t6s\t1s\t1s\t30s\t10s\t10s\t1s\t8s\t8s\t1s\t12s
    USGS\t01010000\tSt. John River at Ninemile Bridge\tST\t470038\t0694937\t47.010556\t-69.827083\tM\tS\tNAD27\tNAD83\t01\t23\t003\tUS\t\tFORTKENT\t62500\t860\tL\t5\tNGVD29\t01010001\t\t\tYNNNYNNN\t\t\t3560\t\tEST\tY\t\tNNNNNNNN\t\t\t\t\t\t
    USGS\t01010070\tSt. John River below Fish River\tST\t470451\t0694320\t47.080833\t-69.722222\tM\tS\tNAD27\tNAD83\t01\t23\t003\tUS\t\tFORTKENT\t62500\t590\tL\t5\tNGVD29\t01010001\t\t\tYNNNYNNN\t\t\t\t\tEST\tY\t\tNNNNNNNN\t\t\t\t\t\t
    USGS\t01010500\tSt. John River at Fort Kent\tST\t471510\t0684000\t47.252778\t-68.666667\tM\tS\tNAD27\tNAD83\t01\t23\t003\tUS\t\tFORTKENT\t62500\t480\tL\t5\tNGVD29\t01010001\t\t\tYNNNYNNN\t\t\t8960\t\tEST\tY\t\tNNNNNNNN\t\t\t\t\t\t
""")


def test_parse_extracts_site_no(tmp_path):
    rdb_file = tmp_path / "batch_001.rdb"
    rdb_file.write_text(SAMPLE_RDB)
    result = parse_nwis_rdb_batch(rdb_file)
    assert list(result["site_no"]) == ["01010000", "01010070", "01010500"]


def test_parse_extracts_drain_area(tmp_path):
    rdb_file = tmp_path / "batch_001.rdb"
    rdb_file.write_text(SAMPLE_RDB)
    result = parse_nwis_rdb_batch(rdb_file)
    # 01010000: 3560 sq mi, 01010070: missing, 01010500: 8960 sq mi
    assert result.loc[result["site_no"] == "01010000", "drain_area_sqmi"].iloc[0] == pytest.approx(3560.0)
    assert pd.isna(result.loc[result["site_no"] == "01010070", "drain_area_sqmi"].iloc[0])
    assert result.loc[result["site_no"] == "01010500", "drain_area_sqmi"].iloc[0] == pytest.approx(8960.0)


def test_parse_converts_to_km2(tmp_path):
    rdb_file = tmp_path / "batch_001.rdb"
    rdb_file.write_text(SAMPLE_RDB)
    result = parse_nwis_rdb_batch(rdb_file)
    expected_km2 = 3560.0 * 2.58999
    assert result.loc[result["site_no"] == "01010000", "drain_area_km2"].iloc[0] == pytest.approx(expected_km2, rel=1e-4)


def test_parse_returns_all_rows(tmp_path):
    rdb_file = tmp_path / "batch_001.rdb"
    rdb_file.write_text(SAMPLE_RDB)
    result = parse_nwis_rdb_batch(rdb_file)
    assert len(result) == 3


def test_parse_empty_file(tmp_path):
    rdb_file = tmp_path / "batch_empty.rdb"
    rdb_file.write_text("# No data\n# Error: no sites found\n")
    result = parse_nwis_rdb_batch(rdb_file)
    assert len(result) == 0


def test_parse_missing_file(tmp_path):
    result = parse_nwis_rdb_batch(tmp_path / "nonexistent.rdb")
    assert len(result) == 0


def test_collect_deduplicates(tmp_path):
    # Two batch files with one overlapping site
    rdb1 = tmp_path / "batch_001.rdb"
    rdb1.write_text(SAMPLE_RDB)
    rdb2 = tmp_path / "batch_002.rdb"
    # Same first site (01010000) in second file
    rdb2.write_text(SAMPLE_RDB)
    result = collect_drainage_areas(tmp_path)
    assert result["site_no"].nunique() == 3  # deduplicated
