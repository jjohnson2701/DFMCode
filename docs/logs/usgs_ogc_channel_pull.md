# USGS channel details: OGC API pull and merge (2026-04-24 to 04-28)

Channel details for the measurements added in the January 2026 update were pulled from the USGS Water Data OGC API,
because the legacy `nwis/measurements` service had closed. The merge script was not kept; this note records what it did.

- **Endpoint:** `https://api.waterdata.usgs.gov/ogcapi/v0/collections/channel-measurements/items`, filter
  `monitoring_location_id = 'USGS-{site_no}'`, one request per site.
- **Sites:** the 10,691 US sites with measurements not covered by the channel-detail table built from the legacy-service
  responses, which supplied most rows.
- **Completeness:** 10,689 sites complete; 2 partial after server errors (`01663500`, `02024000`), marked in their files.
- **Merge key:** `site_no`, `measurement_nu`, `chan_nu` (`chan_nu` from the end digits of `channel_name`, default 1).
  `channel_location_distance` was converted from feet to metres.

The OGC terms were mapped to the codes of the legacy service so that old and new rows agree:

| DFM column | OGC value → legacy code |
|---|---|
| `meas_location_cd` | Unspecified → UNSP, Downstream → DNST, Upstream → UPST, AtTheGage → ATGA, Unknown → unkn |
| `chan_stability` | Unspecified → UNSP, Firm → FIRM, Soft → SOFT, Unknown → unkn |
| `chan_material` | Unspecified → UNSP, Sand → SAND, Gravel → GRVL, Cobbles → CBLS, CobblesBoulders → CBLS ¹, SiltMud → silt, BedrockLedgeArtificial → LDGE, Unknown → unkn |
| `velocity_method` | adcp → VADCP, point_velocity → VELC ², engineered_structure → V-EST, volumetric and other_method kept as written |

¹ The legacy service separated cobbles (CBLS) and boulders (BLDR); the OGC API does not, so newer rows use CBLS.
² The legacy service had finer codes for point-velocity methods (e.g. VADV, VPAA, VPYG); newer rows use VELC.
