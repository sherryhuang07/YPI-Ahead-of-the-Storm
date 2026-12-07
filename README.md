# YPI-Ahead-of-the-Storm

A Connecticut farm water-stress and drought outlook built only from public data (NOAA, NASA, USGS, Cornell NEWA, Connecticut DEEP and DPH, U.S. Drought Monitor). Every day it issues 14-day forecasts for drought, rain, soil moisture, streams, groundwater, fire danger and coastal water temperature, locks (seals) them before the days they predict, and scores them against what actually happens. A plain-language browser app shows the results to farmers. It describes conditions; it does not recommend farm actions.

## Farmer app (browser)

Double-click **Open Farm App.cmd**. It rebuilds the pages from the newest sealed forecasts and opens them in your default browser; no internet connection or server is needed to view them. The pages are also rebuilt automatically after every daily run (`scripts/build_app.py`, output in `app/`, not committed).

- **Home page:** the 14-day drought outlook for Connecticut, each of its 9 planning regions, or Yale Farm: drought right now, the chance it gets worse by each of the next two U.S. Drought Monitor maps, a clickable region map, and a day-by-day strip of rain and fire danger.
- **One page per model:** drought, rain, soil moisture, streams and rivers, groundwater, fire danger, coastal water, reservoirs.
- **How accurate are we?** compares every sealed forecast with what happened, next to the simple guess "tomorrow will be like today".
- **Today's report:** the day's forecasts, new checks, and what the learning versions changed.

The app always shows the best tested version of each forecast. Streams and groundwater use the rain-aware **v3** models (below), because they passed their adoption test.

## Experimental field water stress

The separate 14-day field model estimates crop water stress from field soil and crop inputs, starting soil moisture, weather and irrigation scenarios. Generate an outlook with the [field model instructions](FARM-WATER-STRESS.md), then open it in the PowerShell Farmer View under option 18.

## How the forecasts are tested

- **Sealed daily forecasts.** `daily-forecasts.ps1` runs twice a day through Windows Task Scheduler (night part 12:05 AM, morning part 6:30 AM Eastern; a sleeping laptop runs them when it wakes). Each forecast is written to a sealed ledger and can never be changed or backdated. See `PROSPECTIVE-FORECASTS.md`.
- **Daily report.** Each run writes `outputs/daily-reports/<date>.md`: what ran, today's forecasts, NEWA station weather, and how earlier forecasts did once measurements arrived.
- **Learning versions.** Beside each original forecast, a "learning" copy corrects itself every day from the scored comparisons (`scripts/learning_daily.py`). Version 2 holds corrections back until evidence builds up; version 3 learns separately for wet and dry weather and gut-checks corrections during dry stretches. A learning version replaces the original only if it proves better over time.

## Rain-aware stream and well forecasts (v3)

The stream (52 Connecticut and 64 neighboring-state USGS gauges) and groundwater (8 wells) forecasts use each site's recent readings plus the rain that fell over its drainage area and NOAA's rain forecast for the next 10 days. Measured rain comes from, in order: nearby rain stations, PRISM, Cornell NEWA farm weather stations (rain days ending 7 AM, gut-checked and scaled to the official gauges; see `NEWA.md`), then NOAA's National Blend of Models forecast. See `RAIN-AWARE-MODELS.md`.

A test with NOAA's real past forecasts (2023–2026) showed that using NOAA's forecast rain recovers most of the benefit of knowing the rain in advance. Average miss for Connecticut streams: 143.5 cfs with perfect rain knowledge, 166.3 with NOAA's forecast, 193.2 with normal rain, 257.8 assuming no change.

## Results so far (sealed forecasts, next-day error)

| Forecast | Checks | Our error | "Same as today" |
|---|---|---|---|
| Rain (NOAA, shown in app) | 1,587,600 | 0.06 in | 0.12 in |
| Streams, Connecticut (v3 with rain) | 6,133 | 62.7 cfs | 84.3 cfs |
| Streams, neighboring states (v3 with rain) | 7,758 | 113.9 cfs | 135.7 cfs |
| Groundwater wells (v3 with rain) | 744 | 0.17 ft | 0.19 ft |
| Soil moisture | 15,180 | 1.09 % soil water | 1.29 % |
| Fire danger | 214 | 0.48 classes | 0.76 classes |
| Coastal water temperature | 876 | 0.7 °F | 0.7 °F |

As of December 6, 2026. The app's accuracy page has the current numbers.

## Terminal views

Double-click **Start Here.cmd** to open both windows.

- **Farmer View** shows the starting interface. Type a number and press Enter to explore it. Type Q to close it.
- **Behind the Scenes** shows actual activity from the farmer window, along with what still needs to be set up. Close this window separately when finished.

Official CT DEEP watershed boundaries are saved locally. Choose **4** in Farmer View to explore eight major drainage areas and their smaller watersheds. Open `watershed-map.svg` for the map.

Choose **5** to inspect the Yale Farm pilot. `yale-farm-boundary-review.svg` compares public property and farm outlines over actual aerial and satellite images. The farm outline is provisional; it is not a measurement of planted land. See `FARM-BOUNDARIES.md` for sources, methods, and review needs.

Choose **6** to browse statewide farm-boundary candidates by town. All 169 towns are included in the coverage audit. Maps and review lists are saved in `outputs/statewide`. Read `STATEWIDE-INVENTORY.md` for the results and known gaps. These candidates are not a verified count of farms.

Choose **7** for cumulative precipitation from PRISM's nominal 800-meter daily grids. The saved snapshot covers 90 days through November 1, 2026; it is not automatically refreshed. Totals are available for Yale Farm, statewide farm candidates, and Connecticut portions of watersheds. See `PRECIPITATION.md` for methods and limitations. NOAA's rain forecast is described in `NOAA-PRECIPITATION.md`.

Choose **1** for the original history-only 14-day forecast baselines for precipitation, groundwater, and streamflow. They are kept as the comparison point for the rain-aware versions. See `FORECASTS.md`.

Choose **8** for groundwater observations and monitoring gaps: 67 USGS wells with recent readings, nearby-well links for mapped farm candidates, and a town coverage audit. Nearby readings are not farm measurements. See `GROUNDWATER.md`.

Choose **9** for USGS streamflow, complete-window averages, and official seasonal percentile bands for 69 Connecticut gauges. See `STREAMFLOW.md` and `REGIONAL-STREAMFLOW.md` (neighboring-state gauges upstream of Connecticut).

Choose **13** for Connecticut DPH drinking-water reservoir levels. DPH publishes these reports only during droughts; the newest available is November 12, 2024 (34 public water systems). Eleven dated snapshots from 2022–2024 are too sparse for a reliable two-week model. See `RESERVOIRS.md` and `RESERVOIR-PUBLIC-HISTORY.md`.

Choose **14** for root-zone soil moisture: 1–14 day forecasts for 69 watersheds from USGS/NLDAS histories and recent NASA NLDAS-2 inputs (double-click `Refresh Soil Moisture.cmd` to refresh; needs the saved NASA Earthdata sign-in). See `ROOT-ZONE-SOIL-MOISTURE.md` and `ROOT-ZONE-RESULTS.md`.

Choose **15** for the forest fire danger forecast: 14 days of Connecticut's statewide class (LOW to EXTREME, DEEP's scale), recalculated with the national fire-danger method from airport weather and NOAA forecasts and checked against DEEP's published ratings. See `FIRE-DANGER.md`.

Choose **16** for the coastal water temperature forecast: 14 days of daily mean water temperature at Long Island Sound and Connecticut coastal stations from NOAA buoy readings. See `WATER-TEMPERATURE.md`.

Choose **17** for the combined drought forecast: the next two weekly U.S. Drought Monitor maps for Connecticut and its 9 planning regions, with the chance of the drought class worsening or improving, built from every model here plus the Palmer Drought Severity Index and NEWA station weather. Version 2 also uses USGS VegDRI satellite plant stress (`vegdri-update.ps1`, using the saved USGS sign-in); the app shows whichever version scored better on 2015–2018 checks. Tested on held-out 2019–2026. See `DROUGHT.md`.

## Running and setup

- **Run Daily Forecasts.cmd** runs both daily parts now (allowed 5 AM–10 PM Connecticut time); **Update Forecast Schedule.cmd** adds same-day retry times to the two scheduled runs.
- **Connect NASA Earthdata.cmd** and **Connect USGS EarthExplorer.cmd** save sign-ins on this computer only (encrypted with Windows, under the ignored `data/` folder, never committed).
- Activity is logged in `activity.log`; run logs are in `outputs/daily-run-logs/`.
- The geographic foundation is documented in `WATERSHEDS.md`. Run `node build-watersheds.cjs` to rebuild the watershed catalog and map from `data/watersheds.geojson`.

Farm sensors and farm-specific water use are not connected yet.
