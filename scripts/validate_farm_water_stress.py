"""Reproduce the held-out Kingston shallow soil dryness benchmark."""
import argparse
import json
from datetime import date, timedelta
from itertools import product
from pathlib import Path
from statistics import fmean, quantiles

from farm_water_stress import atmospheric_demand, simulate

DAY = timedelta(days=1)
TRAIN = range(2014, 2021)
TEST = (2021, 2022)
DEPTH = 0.2
LATITUDE = 41.49
ELEVATION = 30  # Approximate elevation for the station; same in all folds.


def load(source_dir, year, wanted=None, weather=False):
    rows = {}
    with (source_dir / f'CRND0103-{year}-RI_Kingston_1_NW.txt').open() as source:
        for line in source:
            day_string = line.split(maxsplit=2)[1]
            day = date(int(day_string[:4]), int(day_string[4:6]), int(day_string[6:]))
            if wanted is not None and day not in wanted:
                continue
            row = line.split()
            samples = list(map(float, row[18:21]))
            vwc = (sum(v*w for v, w in zip(samples, (.375, .375, .25)))
                   if all(0 <= v <= 1 for v in samples) else None)
            forcing = None
            if weather:
                maximum, minimum, rain, solar, rhmax, rhmin = (
                    float(row[i]) for i in (5, 6, 9, 10, 15, 16))
                if min(maximum, minimum, rain, solar, rhmax, rhmin) > -100:
                    eto, _ = atmospheric_demand(dict(tmin_c=minimum,tmax_c=maximum,
                        solar_mj_m2=solar, rh_min_pct=rhmin, rh_max_pct=rhmax,
                        wind_2m_m_s=2), day, LATITUDE, ELEVATION)
                    forcing = dict(rain_mm=rain, eto_mm=eto, snowmelt_mm=0, effective_irrigation_mm=0)
            rows[day] = (vwc, forcing)
    return rows


def issues(year):
    # Forecast periods do not overlap and issue-day measurements are excluded from scoring.
    return [date(year, 5, 1) + i * 15 * DAY for i in range(12)]


def targets(seed):
    return [seed + DAY * n for n in range(1,15)]


def forecasts(seed, initial, params, train):
    fc, wp, kc = params
    days = targets(seed)
    farm = dict(latitude=LATITUDE,elevation_m=ELEVATION,
                soil=dict(depth_m=DEPTH,field_capacity_vwc=fc,wilting_point_vwc=wp),
                crop=dict(root_depth_m=DEPTH,allowable_depletion_fraction=.5,
                          planting_date=str(date(seed.year,4,1)), **{
                    stage:dict(days=250,kc=kc) for stage in ('initial','development','midseason','late')}))
    trajectories = []
    for analog_year, archive in train.items():
        if analog_year == seed.year:
            continue
        weather = [archive[d.replace(year=analog_year)][1] for d in days]
        if None in weather:
            continue
        trajectory = simulate(days, dict(id=str(analog_year), weight=1, initial_vwc=initial,
                              weather=[dict(row,date=str(d)) for d,row in zip(days,weather)]), farm)
        trajectories.append([row['root_zone_vwc'] for row in trajectory['daily']])
    if not trajectories:
        raise ValueError(f'No training weather analogs for {seed}')
    return list(map(fmean, zip(*trajectories)))


def objective(params, training_cases, train):
    return fmean(abs(prediction - observed) for seed, initial, targets in training_cases
                 for prediction, observed in zip(forecasts(seed, initial, params, train), targets)
                 if observed is not None)


def score(rows, key, threshold):
    pairs = [(row[key],row['observed']) for row in rows]
    flags = [(estimate<=threshold,actual<=threshold) for estimate,actual in pairs]
    tp = sum(est and actual for est,actual in flags)
    tn = sum(not est and not actual for est,actual in flags)
    fp = sum(est and not actual for est,actual in flags)
    fn = sum(not est and actual for est,actual in flags)
    return dict(n=len(rows),correct=tp+tn,accuracy=(tp+tn)/len(rows),
                dry_hits=tp,dry_misses=fn,false_dry_alarms=fp,correct_normal=tn,
                mae=fmean(abs(estimate-actual) for estimate,actual in pairs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_dir", type=Path, help="Directory containing NOAA station-year files")
    parser.add_argument("output_dir", type=Path, help="Directory for frozen fit, forecasts, and scores")
    parser.add_argument("--issue-date", type=date.fromisoformat, help="Run the committed fit for one issue date")
    parser.add_argument("--initial-vwc", type=float, help="Issue-day volumetric soil water as a fraction")
    args = parser.parse_args()
    if (args.issue_date is None) != (args.initial_vwc is None):
        parser.error("--issue-date and --initial-vwc must be supplied together")
    if args.issue_date is not None:
        if (args.issue_date.year <= max(TRAIN)
                or not date(args.issue_date.year, 5, 1) <= args.issue_date <= date(args.issue_date.year, 10, 13)):
            parser.error("Use a date from May 1 through October 13 in a year after 2020")
        if not 0 <= args.initial_vwc <= 1:
            parser.error("--initial-vwc must be between 0 and 1")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    train = {year: load(args.input_dir, year, weather=True) for year in TRAIN}
    if args.issue_date is not None:
        config = Path(__file__).resolve().parents[1] / "models/kingston-soil-dryness-2014-2020.json"
        fitted = json.loads(config.read_text(encoding="utf-8"))
        params = tuple(fitted[key] for key in ("field_capacity", "wilting_point", "et_multiplier"))
        values = forecasts(args.issue_date, args.initial_vwc, params, train)
        daily = [dict(date=str(day), estimated_soil_vwc=value, dry=value <= fitted["dry_threshold"])
                 for day, value in zip(targets(args.issue_date), values)]
        (args.output_dir / "forecast.json").write_text(json.dumps(daily, indent=2) + "\n", encoding="utf-8")
        return
    train_vwc = [v for rows in train.values() for d, (v, _) in rows.items()
                 if 5 <= d.month <= 10 and v is not None]
    pct = quantiles(train_vwc, n=100, method='inclusive')
    threshold = pct[19]
    training_cases = [(seed, train[year][seed][0], [train[year][d][0] for d in targets(seed)])
                      for year in TRAIN for seed in issues(year) if train[year][seed][0] is not None]

    candidates = list(product((pct[84],pct[94],pct[98]), (pct[0]*.7,pct[4]), (.45,.7,1,1.25)))
    params = min(candidates, key=lambda values: objective(values, training_cases, train))
    (args.output_dir / 'frozen-fit.json').write_text(json.dumps(dict(train_years=list(TRAIN),field_capacity=params[0],
        wilting_point=params[1],et_multiplier=params[2],dry_threshold=threshold,
        training_cases=len(training_cases),training_mae=objective(params, training_cases, train)),indent=2))
    print('Fit frozen', (args.output_dir / 'frozen-fit.json').read_text(), flush=True)

    predictions = []
    for year in TEST:
        for seed, (initial, _) in load(args.input_dir, year, wanted=set(issues(year))).items():
            if initial is None:
                continue
            for lead, (day, prediction) in enumerate(zip(targets(seed),forecasts(seed, initial, params, train)),1):
                predictions.append(dict(issue=str(seed),date=str(day),lead=lead,forecast=prediction,persistence=initial))
    (args.output_dir / 'frozen-predictions.json').write_text(json.dumps(predictions,indent=2))
    print(f'Wrote {len(predictions)} predictions before opening the verification observations', flush=True)

    wanted = {date.fromisoformat(row['date']) for row in predictions}
    observations = {str(d): r[0] for year in TEST
                    for d, r in load(args.input_dir, year, wanted=wanted).items() if r[0] is not None}
    scored = [dict(row,observed=observations[row['date']]) for row in predictions if row['date'] in observations]

    report = {selection:{k:score(rows, k, threshold) for k in ('forecast','persistence')} for selection, rows in
              [('all_leads',scored),('day_14',[r for r in scored if r['lead']==14])]}
    (args.output_dir / 'scores.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))


if __name__ == "__main__":
    main()
