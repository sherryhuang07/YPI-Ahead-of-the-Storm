# Experimental field water-stress outlook

Use this model for a crop and field whose soil, crop calendar and starting moisture can be described. It runs alongside the regional US Drought Monitor forecast in Farmer View option 17. Option 18 displays the last field outlook written to the standard output path.

```sh
python scripts/farm_water_stress.py data/farm-water-stress/field.json --output outputs/farm-water-stress/latest.json
```

Add `--noaa-archive path/to/issued-forecast.json` to read direct NBM precipitation from an existing project archive. Pass the issued JSON itself. The model requires Python 3.9 or newer and uses the standard library. On Windows, install the Python `tzdata` package if timezone data is unavailable when using the NOAA archive option.

## Field input

The following JSON shows the minimum structure. Its values are synthetic. Supply **all 14 dates after the issue date** in each scenario. The example shows one day to illustrate the daily fields.

```json
{
  "issue_date": "2026-06-15",
  "farm": {
    "id": "example-field",
    "latitude": 41.3,
    "elevation_m": 30,
    "soil": {
      "field_capacity_vwc": 0.30, "wilting_point_vwc": 0.12,
      "depth_m": 0.75, "daily_infiltration_limit_mm": 25
    },
    "crop": {
      "name": "example crop", "planting_date": "2026-05-15",
      "root_depth_m": 0.5, "allowable_depletion_fraction": 0.45,
      "initial": {"days": 20, "kc": 0.4},
      "development": {"days": 25, "kc": 1.05},
      "midseason": {"days": 40, "kc": 1.05},
      "late": {"days": 30, "kc": 0.65}
    }
  },
  "scenarios": [{
    "id": "member-01", "weight": 1,
    "initial_vwc": 0.24, "initial_vwc_date": "2026-06-15",
    "weather_issue_date": "2026-06-15",
    "weather": [{
      "date": "2026-06-16",
      "rain_mm": 1, "snowmelt_mm": 0, "effective_irrigation_mm": 0,
      "tmin_c": 15, "tmax_c": 26, "rh_min_pct": 45, "rh_max_pct": 90,
      "wind_2m_m_s": 2, "solar_mj_m2": 19
    }]
  }],
  "sources": {}
}
```

Use volumetric fractions for moisture and millimeters of water for daily fluxes. Root-zone moisture represents the end of the issue date. The profile uses fixed effective rooting depth over 14 days, capped by physical soil depth. Compute profile-average field capacity and wilting point over that depth from the soil horizons. Supply a daily infiltration cap only when estimated for that field. Saturated hydraulic conductivity alone gives a rate under saturated conditions and cannot be converted into a daily infiltration cap without assumptions about rainfall and field conditions.

Each scenario may provide grass-reference `eto_mm` and optional `vpd_kpa` in place of the forecast meteorology. For FAO-56 Penman–Monteith, use daily minimum and maximum temperature and relative humidity, wind adjusted to 2 m, and daily shortwave radiation. Convert a daily mean in W/m² to MJ/m²/day by multiplying by 0.0864. Crop coefficient changes with growth stage, with linear transitions during development and late season. Use a root-zone moisture observation representative of the field or a documented estimate with scenarios spanning plausible initial moisture. See [FAO-56](https://www.fao.org/4/x0490e/x0490e00.htm).

Supply effective irrigation reaching the root zone after application losses, with explicit zero where no irrigation is assumed. Optional `capillary_rise_mm` defaults to zero. Supply liquid rain and snowmelt as separate inputs so snowfall water equivalent is counted only when it melts. With an archive, set `nbm_rain_fraction` between 0 and 1 on each day that should use direct NBM QPF. The field ID must match the archive. Other days use explicitly supplied rain. The archive adapter rejects requests for unavailable or extrapolated QPF. Align NOAA, PRISM, sensor and irrigation day boundaries before combining them.

## Which data go where

| Source | Field use |
| --- | --- |
| SSURGO | Field capacity, wilting point and limiting depth drive storage. Retain texture, organic matter, drainage and hydrologic group as `farm.soil` metadata. Area-weight verified field overlaps and check map-unit components. [USDA SSURGO](https://www.nrcs.usda.gov/resources/data-and-reports/ssurgo-portal) |
| PRISM and gridMET | Optional `history` array contains daily `date`, `available_date`, `precip_mm` and optional `eto_mm`. Use PRISM precipitation for climatology and gridMET grass-reference ET for climatic water balance. The model returns totals, anomalies, percentages, dry-day streaks and event counts at a 1 mm threshold. It also returns empirical standardized 30/90/180-day precipitation and water-balance indices. Those indices use calendar-matched historical ranks and are distinct from fitted SPI and SPEI. Normals need at least 20 complete prior years from a 30-year trailing window. [gridMET](https://www.climatologylab.org/gridmet.html) |
| NOAA | Issued ensemble weather drives 14-day atmospheric demand and rain. The bundled NBM adapter reads archived direct QPF. Each scenario still requires ET or the weather fields used to compute ET and explicit forcing for every day. |
| Cropland Data Layer and FAO-56 | CDL supplies candidate crop class and cultivated fraction, recorded on `farm`. Confirm the actual crop and planting date with field records. The model uses crop-stage coefficients and rooting depth and depletion parameters provided in `farm.crop`. [CDL](https://data.nass.usda.gov/Research_and_Science/Cropland/sarsfaqs2.php) · [FAO-56](https://www.fao.org/4/x0490e/x0490e00.htm) |
| 3DEP | Field elevation drives reference ET. Optional slope, aspect, flow direction, flow accumulation and wetness index describe the field and can support a locally estimated infiltration cap. [USGS 3DEP](https://apps.nationalmap.gov/downloader/) |
| NLDAS-2 and SMAP L4 | Optional regional soil moisture context and paired root-zone comparison during validation. A gridded estimate used to initialize the bucket needs spatial and depth matching and uncertainty scenarios. [NSIDC SMAP L4](https://nsidc.org/data/spl4smgp/versions/8) |
| SNODAS | Supply scenario melt reaching the field and retain snow depth and snow water equivalent as context. [NSIDC SNODAS](https://nsidc.org/data/g02158) |
| OpenET | Use available Connecticut field estimates as retrospective ET checks, matched to the actual dataset time interval. Confirm usable coverage at the chosen field and date. [OpenET contiguous U.S. expansion](https://etdata.org/openet-expands-satellite-based-water-use-data-48-states-farmers-water-managers-across-nation/) |
| Sentinel-2 and VegDRI | Attach cloud-screened NDVI, NDMI, vegetation anomaly, canopy fraction and regional VegDRI as context. These require local evaluation before they can adjust scenario weights. [Copernicus Data Space](https://dataspace.copernicus.eu/) |
| USGS groundwater and streamflow, reservoirs | Attach seasonal percentiles, groundwater trend and recharge, connected gauge ID, public reservoir capacity and verified irrigation source as context. Use verified access and measured or planned volumes to build irrigation scenarios. Public reservoir capacity alone is insufficient to assign farm irrigation. |
| USDM and PDSI | Attach regional drought status as context. The existing regional forecast continues to run independently. |
| USDA RMA and NASS | Use cause-of-loss records and historical yields for county/crop/season validation after aggregating field forecasts to the reporting unit. [RMA](https://www.rma.usda.gov/tools-reports/summary-of-business) · [NASS Quick Stats](https://quickstats.nass.usda.gov/) |

The optional `context` object uses a shared `available_date` and accepts the names listed in `FACTORS` in the script. Use the last publication date of the values supplied and record observation periods, source versions, units and aggregation in `sources`. Missing context stays null. The workflow currently expects extracted, normalized inputs. It does not include statewide overlays, scheduled PRISM ingestion or a NOAA ensemble weather downloader.

## Output and validation

The model computes total and readily available water, daily water balance and modeled crop deficit, root-zone moisture, and weighted stress, onset, recovery and worsening scenario fractions. Worsening means that end-of-day depletion exceeds the issue-date depletion on at least one day among initially stressed scenarios. Recovery means the first day below or at the stress threshold among initially stressed scenarios. The onset-date distribution is conditional on onset. Scenario fractions and quantiles describe the supplied ensemble. A single deterministic scenario provides no forecast uncertainty.

Pass `--observations path/to/held-out.json` to score paired daily observations. The file contains `field_id` and a `daily` array indexed by `date`, optionally with `root_zone_vwc`, `actual_et_mm`, `smap_root_zone_vwc`, `nldas_root_zone_vwc` and independently observed boolean `stressed`. Scores include sample counts, bias, MAE and the daily stress Brier score. Match measurement depths and ET accumulation intervals before scoring. County-level yields and insurance losses need a separate aggregation and evaluation. A real validation run requires archived weather issues and field observations across held-out years and farms. The effects of additional predictors need to be tested on those same cases before any probability is presented as calibrated.

## Kingston station fit and held-out benchmark

The committed Kingston fit is in `models/kingston-soil-dryness-2014-2020.json`. It predicts whether the upper 20 cm of soil at the NOAA station is below the 20th percentile of its May–October training observations. Its fitted storage and ET settings describe that station benchmark. Use the field input format above for a real crop and field.

The benchmark uses daily NOAA Climate Reference Network observations for Kingston 1 NW, Rhode Island. The 2014–2020 data determine the dryness threshold, effective bucket and ET settings, and historical weather trajectories. The 2021–2022 evaluation starts each forecast with the issue-day soil observation, saves the forecasts, and then reads the target observations. The benchmark approximates 0–20 cm moisture from sensors at 5, 10 and 20 cm and uses historical weather scenarios and fixed 2 m wind. It assumes zero irrigation and snowmelt for these growing-season dates.

To reproduce the benchmark, save the station-year files named `CRND0103-YYYY-RI_Kingston_1_NW.txt` for 2014 through 2022 from NOAA's [daily station archive](https://www.ncei.noaa.gov/pub/data/uscrn/products/daily01/), then run:

```sh
python scripts/validate_farm_water_stress.py path/to/noaa-files outputs/kingston-benchmark
```

The benchmark writes the fitted settings, every forecast before scoring, and the final scores. The committed scores are in `models/kingston-soil-dryness-2021-2022-scores.json`. The fit classified 318 of 335 scored days correctly and caught 33 of 44 dry days. Persistence classified 315 correctly. Exactly 14 days out, the fitted model missed both observed dry days.

To run the committed settings with an issue-day soil reading, only the 2014–2020 station files are required. Use a date between May 1 and October 13 and supply a measured initial soil-water fraction. This command uses an illustrative value:

```sh
python scripts/validate_farm_water_stress.py path/to/noaa-files outputs/kingston-example --issue-date 2025-06-01 --initial-vwc 0.20
```
