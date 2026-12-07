"""Daily field-scale crop water-balance ensemble. See FARM-WATER-STRESS.md."""
import argparse
import json
import math
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import NormalDist, fmean
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

HORIZON = 14
DAY = timedelta(days=1)
FACTORS = {
    "soil": ("texture", "organic_matter_pct", "drainage_class", "hydrologic_soil_group"),
    "field": ("crop_class", "cultivated_fraction", "elevation_m", "slope_deg",
              "aspect_deg", "flow_direction", "flow_accumulation", "wetness_index"),
    "context": ("smap_surface_vwc", "smap_root_zone_vwc", "nldas_root_zone_vwc",
                "openet_actual_et_mm", "sentinel_ndvi", "sentinel_ndmi",
                "sentinel_ndvi_anomaly", "sentinel_canopy_fraction", "vegdri",
                "snow_water_equivalent_mm", "snow_depth_mm", "groundwater_percentile",
                "groundwater_trend", "groundwater_recharge_mm", "streamflow_percentile",
                "connected_gauge_id", "reservoir_capacity", "verified_irrigation_source",
                "regional_usdm_class", "pdsi"),
}


def number(value, label, minimum=0, maximum=math.inf):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or not minimum <= value <= maximum):
        raise ValueError(f"{label} must be a finite number in [{minimum}, {maximum}]")
    return value


def dated(rows, label):
    indexed = {}
    for row in rows:
        day = date.fromisoformat(row["date"])
        if day in indexed:
            raise ValueError(f"{label} has duplicate date {day}")
        indexed[day] = row
    return indexed


def saturation_pressure(temperature):
    return 0.6108 * math.exp(17.27 * temperature / (temperature + 237.3))


def atmospheric_demand(weather, day, latitude, elevation):
    """Use grass-reference ET supplied by the source, or compute daily FAO-56 ET0."""
    if "eto_mm" in weather:
        vpd = weather.get("vpd_kpa")
        return number(weather["eto_mm"], "eto_mm"), (
            number(vpd, "vpd_kpa") if vpd is not None else None)
    low = number(weather["tmin_c"], "tmin_c", -65, 65)
    high = number(weather["tmax_c"], "tmax_c", low, 65)
    rh_low = number(weather["rh_min_pct"], "rh_min_pct", 0, 100)
    rh_high = number(weather["rh_max_pct"], "rh_max_pct", rh_low, 100)
    wind = number(weather["wind_2m_m_s"], "wind_2m_m_s")
    solar = number(weather["solar_mj_m2"], "solar_mj_m2")
    mean = (low + high) / 2
    es = (saturation_pressure(high) + saturation_pressure(low)) / 2
    ea = (saturation_pressure(low) * rh_high + saturation_pressure(high) * rh_low) / 200
    vpd = es - ea
    delta = 4098 * saturation_pressure(mean) / (mean + 237.3) ** 2
    gamma = 0.000665 * 101.3 * ((293 - 0.0065 * elevation) / 293) ** 5.26
    angle = 2 * math.pi * day.timetuple().tm_yday / 365
    phi = math.radians(latitude)
    declination = 0.409 * math.sin(angle - 1.39)
    sunset = math.acos(max(-1, min(1, -math.tan(phi) * math.tan(declination))))
    extraterrestrial = (24 * 60 / math.pi * 0.0820 * (1 + 0.033 * math.cos(angle))
                         * (sunset * math.sin(phi) * math.sin(declination)
                            + math.cos(phi) * math.cos(declination) * math.sin(sunset)))
    clear_sky = (0.75 + 0.00002 * elevation) * extraterrestrial
    if clear_sky <= 0:
        raise ValueError("Daily FAO-56 ET0 requires positive clear-sky radiation")
    cloud = 1.35 * max(0.3, min(1, solar / clear_sky)) - 0.35
    longwave = (4.903e-9 * ((high + 273.16) ** 4 + (low + 273.16) ** 4) / 2
                * (0.34 - 0.14 * math.sqrt(ea)) * cloud)
    net = 0.77 * solar - longwave
    eto = (0.408 * delta * net + gamma * 900 / (mean + 273) * wind * vpd
           ) / (delta + gamma * (1 + 0.34 * wind))
    return max(0, eto), vpd


def crop_stages(crop):
    stages = []
    for name in ("initial", "development", "midseason", "late"):
        stage = crop[name]
        length = stage["days"]
        if type(length) is not int or length < 1:
            raise ValueError(f"{name} stage days must be a positive integer")
        stages.append((length, number(stage["kc"], f"{name} kc", 0, 2)))
    return stages


def crop_coefficient(stages, age):
    previous = stages[0][1]
    for index, (length, target) in enumerate(stages):
        if age < length:
            return previous + (target - previous) * (age + 1) / length if index in (1, 3) else target
        age -= length
        previous = target
    raise ValueError("Forecast extends beyond the configured crop season")


def soil_bucket(soil, crop):
    depth = min(number(crop["root_depth_m"], "root_depth_m", 0.001, 10),
                number(soil["depth_m"], "depth_m", 0.001, 10))
    field_capacity = number(soil["field_capacity_vwc"], "field_capacity_vwc", 0, 1)
    wilting_point = number(soil["wilting_point_vwc"], "wilting_point_vwc", 0, field_capacity)
    if field_capacity == wilting_point:
        raise ValueError("Field capacity must exceed wilting point")
    taw = 1000 * (field_capacity - wilting_point) * depth
    return depth, field_capacity, wilting_point, taw


def simulate(days, member, farm):
    soil, crop = farm["soil"], farm["crop"]
    depth, fc, wp, taw = soil_bucket(soil, crop)
    fraction = number(crop["allowable_depletion_fraction"], "allowable_depletion_fraction", 0.01, 0.99)
    raw = taw * fraction
    latitude = number(farm["latitude"], "latitude", -66, 66)
    elevation = number(farm["elevation_m"], "elevation_m", -500, 4000)
    initial = number(member["initial_vwc"], "initial_vwc", 0, 1)
    depletion = min(taw, max(0, 1000 * depth * (fc - initial)))
    start_depletion = depletion
    planted = date.fromisoformat(crop["planting_date"])
    stages = crop_stages(crop)
    if planted >= days[0]:
        raise ValueError("Crop must already be planted on the issue date")
    weather = dated(member["weather"], "scenario weather")
    if weather.keys() != set(days):
        raise ValueError("Each scenario needs exactly the 14 consecutive dates after issue_date")
    infiltration = soil.get("daily_infiltration_limit_mm")
    if infiltration is not None:
        infiltration = number(infiltration, "daily_infiltration_limit_mm")
    records = []
    for day in days:
        forcing = weather[day]
        rain = number(forcing["rain_mm"], "rain_mm")
        melt = number(forcing["snowmelt_mm"], "snowmelt_mm")
        irrigation = number(forcing["effective_irrigation_mm"], "effective_irrigation_mm")
        capillary_rise = number(forcing.get("capillary_rise_mm", 0), "capillary_rise_mm")
        surface_input = rain + melt
        infiltrated = surface_input if infiltration is None else min(surface_input, infiltration)
        total_input = infiltrated + irrigation + capillary_rise
        drainage = max(0, total_input - depletion)
        after_wetting = max(0, depletion - total_input)
        ks = min(1, (taw - after_wetting) / (taw - raw))
        eto, vpd = atmospheric_demand(forcing, day, latitude, elevation)
        kc = crop_coefficient(stages, (day - planted).days)
        demand = kc * eto
        actual = min(taw - after_wetting, ks * demand)
        depletion = after_wetting + actual
        records.append(dict(
            date=str(day), reference_et_mm=eto, vapor_pressure_deficit_kpa=vpd,
            crop_coefficient=kc, crop_demand_mm=demand, modeled_actual_et_mm=actual,
            crop_water_deficit_mm=demand - actual, climatic_water_balance_mm=rain - eto,
            rain_mm=rain, snowmelt_mm=melt, effective_irrigation_mm=irrigation,
            capillary_rise_mm=capillary_rise, runoff_mm=surface_input - infiltrated,
            deep_drainage_mm=drainage, depletion_mm=depletion, water_stress_coefficient=ks,
            plant_available_water_fraction=(taw - depletion) / taw,
            root_zone_vwc=max(wp, fc - depletion / (1000 * depth)), stressed=depletion > raw,
        ))
    initial_stress = start_depletion > raw
    onset = next((row["date"] for row in records if row["stressed"]), None) if not initial_stress else None
    recovery = next((row["date"] for row in records if not row["stressed"]), None) if initial_stress else None
    return dict(id=member["id"], weight=number(member["weight"], "scenario weight", 1e-12),
                initial_depletion_mm=start_depletion, initially_stressed=initial_stress,
                onset_date=onset, recovery_date=recovery,
                worsens=initial_stress and any(row["depletion_mm"] > start_depletion + 1e-9 for row in records),
                daily=records)


def rainfall_indicators(history, as_of):
    """Use only published observations and complete calendar windows."""
    rows = dated(history, "precipitation history")
    rows = {d: row for d, row in rows.items()
            if d <= as_of and date.fromisoformat(row["available_date"]) <= as_of}
    rain = {d: number(row["precip_mm"], "precip_mm") for d, row in rows.items()}

    def window(end, length):
        return [rain.get(end - DAY * i) for i in range(length)]

    def total(end, length, water_balance=False):
        days = [end - DAY * i for i in range(length)]
        if any(day not in rain for day in days):
            return None
        if water_balance:
            if any(rows[day].get("eto_mm") is None for day in days):
                return None
            return sum(rain[day] - number(rows[day]["eto_mm"], "historical eto_mm") for day in days)
        return sum(rain[day] for day in days)

    def baseline(end, length, water_balance=False):
        values = []
        for year in range(end.year - 30, end.year):
            try:
                past = end.replace(year=year)
            except ValueError:
                past = date(year, 2, 28)
            value = total(past, length, water_balance)
            if value is not None:
                values.append(value)
        return values

    def dry_spell(values):
        longest = current = 0
        for value in values:
            current = current + 1 if value < 1 else 0
            longest = max(longest, current)
        return longest

    if not rain:
        return None
    end = max(rain)
    result = dict(through_date=str(end), windows={}, dry_days={}, empirical_indices={})
    recent = window(end, (end - min(rain)).days + 1)
    consecutive = 0
    for value in recent:
        if value is None or value >= 1:
            break
        consecutive += 1
    result["dry_days"]["current_minimum"] = consecutive
    for length in (7, 14, 30, 60, 90):
        observed = total(end, length)
        samples = baseline(end, length)
        normal = fmean(samples) if len(samples) >= 20 else None
        result["windows"][length] = dict(
            precipitation_mm=observed, baseline_years=len(samples), normal_mm=normal,
            anomaly_mm=observed - normal if observed is not None and normal is not None else None,
            percent_of_normal=100 * observed / normal if observed is not None and normal else None,
        )
        if length in (30, 90):
            values = window(end, length)
            result["dry_days"][f"max_{length}"] = dry_spell(values) if None not in values else None
    days = window(end, 31)
    result["events_30d"] = (sum(a >= 1 and b < 1 for a, b in zip(days, days[1:]))
                            if None not in days else None)
    for length in (30, 90, 180):
        for label, water_balance in (("precipitation", False), ("water_balance", True)):
            observed = total(end, length, water_balance)
            samples = baseline(end, length, water_balance)
            standardized = None
            if observed is not None and len(samples) >= 20 and max(samples) > min(samples):
                rank = sum(v < observed for v in samples) + 0.5 * sum(v == observed for v in samples)
                standardized = NormalDist().inv_cdf((rank + 0.5) / (len(samples) + 1))
            result["empirical_indices"][f"{label}_{length}d"] = dict(
                standardized=standardized, baseline_years=len(samples))
    return result


def distribution(items):
    items = sorted(items)
    total = sum(weight for _, weight in items)

    def quantile(q):
        cumulative = 0
        for value, weight in items:
            cumulative += weight
            if cumulative >= q * total:
                return value
        return items[-1][0]

    return dict(mean=sum(value * weight for value, weight in items) / total,
                p10=quantile(0.1), p50=quantile(0.5), p90=quantile(0.9))


def outlook(packet):
    issue = date.fromisoformat(packet["issue_date"])
    farm = packet["farm"]
    days = [issue + DAY * lead for lead in range(1, HORIZON + 1)]
    members = packet["scenarios"]
    if not members or len({member["id"] for member in members}) != len(members):
        raise ValueError("Provide one or more scenarios with unique ids")
    for member in members:
        if date.fromisoformat(member["initial_vwc_date"]) != issue:
            raise ValueError("Initial soil moisture must describe the end of issue_date")
        if date.fromisoformat(member["weather_issue_date"]) > issue:
            raise ValueError("Scenario weather was issued after issue_date")
    scenarios = [simulate(days, member, farm) for member in members]
    weights = sum(s["weight"] for s in scenarios)

    def event_probability(event, initial_stress):
        eligible = [s for s in scenarios if s["initially_stressed"] == initial_stress]
        if not eligible:
            return None
        return sum(s["weight"] for s in eligible if s[event]) / sum(s["weight"] for s in eligible)

    daily = []
    for index, day in enumerate(days):
        summary = {key: distribution([(s["daily"][index][key], s["weight"]) for s in scenarios])
                   for key in ("reference_et_mm", "crop_demand_mm", "modeled_actual_et_mm",
                               "root_zone_vwc", "plant_available_water_fraction", "crop_water_deficit_mm")}
        daily.append(dict(date=str(day), **summary,
                          stress_scenario_fraction=sum(s["weight"] for s in scenarios
                                                      if s["daily"][index]["stressed"]) / weights))
    totals = {key: distribution([(sum(row[key] for row in s["daily"]), s["weight"]) for s in scenarios])
              for key in ("climatic_water_balance_mm", "crop_water_deficit_mm", "reference_et_mm")}
    onset_dates = sorted((s["onset_date"], s["weight"]) for s in scenarios if s["onset_date"])
    onset_by_day = {}
    for day in sorted({day for day, _ in onset_dates}):
        onset_by_day[day] = sum(weight for value, weight in onset_dates if value == day) / sum(
            weight for _, weight in onset_dates)
    context = packet.get("context", {})
    if context and date.fromisoformat(context["available_date"]) > issue:
        raise ValueError("Context was published after issue_date")
    depth, _, _, taw = soil_bucket(farm["soil"], farm["crop"])
    return dict(
        model="farm-water-stress-v1", issue_date=str(issue), field_id=farm["id"],
        crop=farm["crop"]["name"], scenario_count=len(scenarios),
        total_available_water_mm=taw, effective_root_depth_m=depth,
        readily_available_water_mm=taw * farm["crop"]["allowable_depletion_fraction"],
        scenario_fractions=dict(onset_if_initially_unstressed=event_probability("onset_date", False),
                                recovery_if_initially_stressed=event_probability("recovery_date", True),
                                worsening_if_initially_stressed=event_probability("worsens", True)),
        onset_date_distribution_given_onset=onset_by_day,
        daily=daily, totals=totals, scenarios=scenarios,
        precipitation_history=rainfall_indicators(packet.get("history", []), issue),
        factors={name: {key: values.get(key) for key in FACTORS[name]}
                 for name, values in (("soil", farm["soil"]), ("field", farm), ("context", context))},
        sources=packet.get("sources", {}),
    )


def apply_noaa_rain(packet, archive):
    """Optionally replace scenario rain with direct NBM QPF on specified dates."""
    issued = datetime.fromisoformat(archive["issued_at"].replace("Z", "+00:00"))
    if issued.tzinfo is None:
        raise ValueError("NOAA archive issue timestamp needs an explicit timezone")
    issue_day = issued.astimezone(ZoneInfo("America/New_York")).date()
    if issue_day > date.fromisoformat(packet["issue_date"]):
        raise ValueError("NOAA archive was issued after the farm forecast date")
    field_id = packet["farm"]["id"]
    matches = [row for row in archive["forecasts"] if row["id"] == field_id]
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one NOAA archive entry for {field_id}")
    field = matches[0]
    direct = {day: depth for day, depth, source in zip(
        archive["forecast_dates"], field["daily_precipitation_mm"], field["day_sources"]
    ) if depth is not None and source == "NOAA NBM QPF grid"}
    used = set()
    for scenario in packet["scenarios"]:
        for row in scenario["weather"]:
            if "nbm_rain_fraction" not in row:
                continue
            day = row["date"]
            if day not in direct:
                raise ValueError(f"Direct NBM QPF unavailable for {day}. Supply scenario rain instead.")
            fraction = number(row["nbm_rain_fraction"], "nbm_rain_fraction", 0, 1)
            row["rain_mm"] = number(direct[day], "NBM QPF") * fraction
            used.add(day)
    if not used:
        raise ValueError("Set nbm_rain_fraction on scenario days that should use the NBM archive")
    packet.setdefault("sources", {})["noaa_nbm_qpf"] = dict(
        issued_at=archive["issued_at"], dates=sorted(used), method="Direct QPF times scenario rain fraction")


def validate_outlook(result, observations):
    """Compare paired values from a held-out field or forecast issue."""
    if observations["field_id"] != result["field_id"]:
        raise ValueError("Validation observation field must match the forecast field")
    observed = dated(observations["daily"], "validation observations")
    pairs = {key: [] for key in ("root_zone_vwc", "actual_et_mm", "nldas_minus_smap")}
    stress_errors = []
    for row in result["daily"]:
        actual = observed.get(date.fromisoformat(row["date"]), {})
        for obs_key, forecast_key, maximum in (
            ("root_zone_vwc", "root_zone_vwc", 1), ("actual_et_mm", "modeled_actual_et_mm", math.inf)
        ):
            if actual.get(obs_key) is not None:
                error = row[forecast_key]["mean"] - number(actual[obs_key], obs_key, 0, maximum)
                pairs[obs_key].append(error)
        if actual.get("nldas_root_zone_vwc") is not None and actual.get("smap_root_zone_vwc") is not None:
            pairs["nldas_minus_smap"].append(
                number(actual["nldas_root_zone_vwc"], "nldas_root_zone_vwc", 0, 1)
                - number(actual["smap_root_zone_vwc"], "smap_root_zone_vwc", 0, 1))
        if "stressed" in actual:
            if type(actual["stressed"]) is not bool:
                raise ValueError("Observed crop stress must be a boolean")
            stress_errors.append((row["stress_scenario_fraction"] - actual["stressed"]) ** 2)
    return dict(paired_errors={key: dict(
        n=len(errors), bias=fmean(errors) if errors else None,
        mae=fmean(map(abs, errors)) if errors else None,
    ) for key, errors in pairs.items()}, daily_stress_brier=dict(
        n=len(stress_errors), score=fmean(stress_errors) if stress_errors else None))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path, help="Normalized, dated field inputs and weather scenarios")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--noaa-archive", type=Path, help="Existing project NOAA NBM issue JSON")
    parser.add_argument("--observations", type=Path, help="Optional held-out field observations for scoring")
    args = parser.parse_args()
    try:
        packet = json.loads(args.packet.read_text(encoding="utf-8"))
        if args.noaa_archive:
            apply_noaa_rain(packet, json.loads(args.noaa_archive.read_text(encoding="utf-8")))
        result = outlook(packet)
        if args.observations:
            observations = json.loads(args.observations.read_text(encoding="utf-8"))
            result["validation"] = validate_outlook(result, observations)
        content = json.dumps(result, indent=2, allow_nan=False) + "\n"
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.output.parent,
                                delete=False) as temporary:
            temporary_path = Path(temporary.name)
            try:
                temporary.write(content)
                temporary.close()
                os.replace(temporary_path, args.output)
            finally:
                temporary_path.unlink(missing_ok=True)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"Farm forecast failed: {exc}\n")


if __name__ == "__main__":
    main()
