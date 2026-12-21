#!/usr/bin/env python3
"""FRED investment tracker. Standard library only; runs anywhere Python 3.9+ runs.

  FRED_API_KEY=... python tracker.py            # writes ./site/data/*

Outputs: data.json (dashboard), monthly_metrics.csv, quarterly_metrics.csv,
release_dates.csv (spreadsheets), releases.ics (calendar), and alert.md when
there is something new.
"""
import csv, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

API = "https://api.stlouisfed.org/fred/"
ET = ZoneInfo("America/New_York")
YEARS_OF_HISTORY = 6   # full re-pull every run, so revisions are captured

# id: (label, frequency, sector, group, measure, units per $1 billion)
SERIES = {
    "TLPRVCONS": ("Private construction", "M", "All", "construction", "nominal", 1000),
    "TLPBLCONS": ("Public construction", "M", "All", "construction", "nominal", 1000),
    "PRMFGCONS": ("Private manufacturing construction", "M", "Manufacturing", "construction", "nominal", 1000),
    "PRPWRCONS": ("Private power construction", "M", "Power", "construction", "nominal", 1000),
    "NEWORDER":  ("Core capital goods orders (ex-aircraft)", "M", "Equipment", "capex", "nominal", 1000),
    "ANDEVS":    ("Capital goods shipments (incl. aircraft)", "M", "Equipment", "capex", "nominal", 1000),
    "ANXAVS":    ("Core capital goods shipments (ex-aircraft)", "M", "Equipment", "capex", "nominal", 1000),
    "PNFI":      ("Private nonresidential investment", "Q", "Business", "gdp", "nominal", 1),
    "PRFI":      ("Private residential investment", "Q", "Residential", "gdp", "nominal", 1),
    "GCE":       ("Government consumption + investment", "Q", "Government", "gdp", "nominal", 1),
    "A782RC1Q027SBEA": ("Government gross investment", "Q", "Government", "gdp", "nominal", 1),
    "PNFIC1":    ("Real private nonresidential investment", "Q", "Business", "gdp", "real", 1),
    "PRFIC1":    ("Real private residential investment", "Q", "Residential", "gdp", "real", 1),
    "GCEC1":     ("Real government consumption + investment", "Q", "Government", "gdp", "real", 1),
    "A782RX1Q020SBEA": ("Real government gross investment", "Q", "Government", "gdp", "real", 1),
}
# FRED release id: (name, usual release time, Eastern)
RELEASES = {
    229: ("Census Construction Spending", "10:00"),
    95:  ("Census M3 (factory orders and shipments)", "10:00"),
    53:  ("BEA GDP", "08:30"),
}


def fred(endpoint, **params):
    params.update(api_key=os.environ["FRED_API_KEY"], file_type="json")
    url = API + endpoint + "?" + urllib.parse.urlencode(params)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500:
                # never print the URL: it contains the key
                raise SystemExit(f"FRED {endpoint} {params.get('series_id','')}: HTTP {e.code} {e.read()[:200]!r}")
        except (urllib.error.URLError, TimeoutError):
            pass
        time.sleep(2 ** attempt * 2)
    raise SystemExit(f"FRED {endpoint} failed after 4 tries")


def shift(d, months):
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    return date(y, m + 1, 1)


def pct(new, old):
    return None if new is None or not old else round((new / old - 1) * 100, 2)


def annualize(q):
    return None if q is None else round(((1 + q / 100) ** 4 - 1) * 100, 2)


def calculate(obs, freq):
    """obs: {date: value}. Looks periods up by date, so a gap never shifts a comparison."""
    rows = []
    for d in sorted(obs):
        v = obs[d]
        if freq == "M":
            mom = pct(v, obs.get(shift(d, 1)))
            yoy = pct(v, obs.get(shift(d, 12)))
            # QoQ for monthly data: latest 3-month average vs the 3 months before it
            cur = [obs.get(shift(d, i)) for i in range(3)]
            old = [obs.get(shift(d, i)) for i in range(3, 6)]
            qoq = pct(sum(cur), sum(old)) if None not in cur + old else None
        else:
            mom = None
            qoq = pct(v, obs.get(shift(d, 3)))
            yoy = pct(v, obs.get(shift(d, 12)))
        rows.append({"date": d.isoformat(), "value": v, "mom": mom, "qoq": qoq,
                     "saar": annualize(qoq), "yoy": yoy})
    return rows


def pull_series(today):
    start = date(today.year - YEARS_OF_HISTORY, 1, 1)
    out = {}
    for sid, (label, freq, sector, group, measure, per_billion) in SERIES.items():
        raw = fred("series/observations", series_id=sid, observation_start=start)
        obs = {date.fromisoformat(o["date"]): float(o["value"])
               for o in raw["observations"] if o["value"] != "."}
        if not obs:
            raise SystemExit(f"No data returned for {sid}")
        out[sid] = dict(label=label, freq=freq, sector=sector, group=group,
                        measure=measure, per_billion=per_billion, rows=calculate(obs, freq))
        time.sleep(0.6)   # stay well inside FRED's rate limit
    return out


def pull_releases(today):
    out = []
    for rid, (name, clock) in RELEASES.items():
        raw = fred("release/dates", release_id=rid, sort_order="desc", limit=100,
                   include_release_dates_with_no_data="true")
        upcoming = sorted(r["date"] for r in raw["release_dates"] if r["date"] >= today.isoformat())
        out += [{"release_id": rid, "name": name, "date": d, "time_et": clock} for d in upcoming[:4]]
    return sorted(out, key=lambda r: (r["date"], r["time_et"]))


SECTOR_TITLE = re.compile(r"^Total (Private|Public) Construction Spending: (.+) in the United States$")
CAPEX_TAGS = ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets")


def trend(obs, months=3):
    """Has year-over-year growth held one direction for the last few months?"""
    last = max(obs)
    ends = [shift(last, i) for i in range(months)]
    yoy = [pct(obs.get(d), obs.get(shift(d, 12))) for d in ends]
    if None in yoy:
        return "Not enough data"
    if all(v > 0 for v in yoy):
        return "Rising"
    return "Falling" if all(v < 0 for v in yoy) else "Mixed"


def pull_sectors(today):
    """Every Census construction category FRED publishes, ranked by latest annual rate."""
    found, offset = {}, 0
    while True:
        raw = fred("release/series", release_id=229, limit=1000, offset=offset)
        for x in raw["seriess"]:
            m = SECTOR_TITLE.match(x["title"])
            if (m and x["frequency_short"] == "M" and x["seasonal_adjustment_short"] == "SAAR"
                    and m[2] not in ("Total Construction", "Nonresidential")):
                found[x["id"]] = (m[1], m[2])
        offset += 1000
        if offset >= raw["count"]:
            break
    out = []
    for sid, (owner, name) in found.items():
        raw = fred("series/observations", series_id=sid, observation_start=date(today.year - 2, 1, 1))
        obs = {date.fromisoformat(o["date"]): float(o["value"]) for o in raw["observations"] if o["value"] != "."}
        time.sleep(0.6)
        if not obs:
            continue
        last = max(obs)
        prior = obs.get(shift(last, 12))
        out.append({"series_id": sid, "owner": owner, "sector": name, "date": last.isoformat(),
                    "value": round(obs[last] / 1000, 3),
                    "prior": None if prior is None else round(prior / 1000, 3),
                    "yoy": pct(obs[last], prior), "trend": trend(obs)})
    return sorted(out, key=lambda r: -r["value"])


def sec(url):
    req = urllib.request.Request(url, headers={"User-Agent": "investment-tracker " + os.environ["SEC_CONTACT"]})
    time.sleep(0.2)   # SEC allows at most 10 requests a second
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def frame(tag, year):
    try:
        data = sec(f"https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{year}.json")["data"]
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {}
        raise
    return {x["cik"]: x for x in data}


def pull_companies(today, top=25):
    """Largest capital spenders among SEC filers, latest full year vs the year before."""
    year = today.year - 1
    now = {t: frame(t, year) for t in CAPEX_TAGS}
    if sum(len(v) for v in now.values()) < 2000:   # most annual reports not filed yet
        year -= 1
        now = {t: frame(t, year) for t in CAPEX_TAGS}
    before = {t: frame(t, year - 1) for t in CAPEX_TAGS}
    best = {}
    for tag in CAPEX_TAGS:
        for cik, x in now[tag].items():
            if cik not in best or x["val"] > best[cik]["value"]:
                prior = before[tag].get(cik)   # same tag both years, so like for like
                best[cik] = {"cik": cik, "company": x["entityName"], "value": x["val"],
                             "prior": prior["val"] if prior else None, "period_end": x["end"]}
    ranked = sorted(best.values(), key=lambda r: -r["value"])[:top]
    for r in ranked:
        r["industry"] = sec(f"https://data.sec.gov/submissions/CIK{r['cik']:010d}.json").get("sicDescription") or "Unclassified"
        r["yoy"] = pct(r["value"], r["prior"]) if r["prior"] and r["prior"] > 0 else None
        r["value"] = round(r["value"] / 1e9, 3)
        r["prior"] = None if r["prior"] is None else round(r["prior"] / 1e9, 3)
    return {"year": year, "rows": ranked}


def write_csv(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def write_ics(path, releases):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//investment-tracker//EN",
             "X-WR-CALNAME:Investment data releases"]
    for r in releases:
        start = datetime.fromisoformat(f"{r['date']}T{r['time_et']}").replace(tzinfo=ET).astimezone(timezone.utc)
        lines += ["BEGIN:VEVENT", f"UID:{r['release_id']}-{r['date']}@investment-tracker",
                  f"DTSTAMP:{stamp}", f"DTSTART:{start:%Y%m%dT%H%M%SZ}", "DURATION:PT15M",
                  "SUMMARY:" + r["name"].replace(",", "\\,"),
                  "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Data release", "TRIGGER:PT0M",
                  "END:VALARM", "END:VEVENT"]
    path.write_text("\r\n".join(lines + ["END:VCALENDAR", ""]))


def alerts(old, series, releases, today):
    """Lines describing new periods, revisions and releases due today or tomorrow."""
    new_lines, revised = [], []
    for sid, s in series.items():
        if sid not in old:
            continue
        before = {r["date"]: r["value"] for r in old[sid]["rows"]}
        last = s["rows"][-1]
        if last["date"] > max(before):
            chg = last["mom"] if s["freq"] == "M" else last["qoq"]
            new_lines.append(f"- {s['label']}: new data for {last['date'][:7]}"
                             + (f" ({chg:+.1f}% {'MoM' if s['freq']=='M' else 'QoQ'})" if chg is not None else ""))
        n = sum(1 for r in s["rows"] if r["date"] in before and r["value"] != before[r["date"]])
        if n:
            revised.append(f"- {s['label']}: {n} past value(s) revised")
    soon = {today.isoformat(): "Today", (today + timedelta(1)).isoformat(): "Tomorrow"}
    due = [f"- {soon[r['date']]} {r['time_et']} ET: {r['name']}" for r in releases if r["date"] in soon]
    parts = [("New data", new_lines), ("Revisions", revised), ("Releases due", due)]
    return "\n\n".join(f"**{t}**\n" + "\n".join(x) for t, x in parts if x)


def main(out="site/data"):
    if not os.environ.get("FRED_API_KEY"):
        raise SystemExit("Set the FRED_API_KEY environment variable (or GitHub secret).")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    today = datetime.now(ET).date()
    old_path = out / "data.json"
    saved = json.loads(old_path.read_text()) if old_path.exists() else {}
    old = saved.get("series", {})

    series, releases = pull_series(today), pull_releases(today)

    sectors = pull_sectors(today)
    companies, note = saved.get("companies"), ""
    if not os.environ.get("SEC_CONTACT"):
        note = "Add the SEC_CONTACT secret (your email) to load company data."
    else:
        try:
            companies = pull_companies(today)
        except (OSError, ValueError, KeyError) as e:   # SEC trouble must not stop the FRED update
            note = f"SEC update failed ({type(e).__name__}); showing the last good copy, if any."
            print(note, e)

    write_csv(out / "sector_ranking.csv",
              ["owner", "sector", "date", "value_usd_billions_saar", "year_ago", "yoy_pct", "trend_3mo", "series_id"],
              [[r[k] for k in ("owner", "sector", "date", "value", "prior", "yoy", "trend", "series_id")] for r in sectors])
    if companies:
        write_csv(out / "company_capex.csv",
                  ["year", "company", "industry", "capex_usd_billions", "prior_year", "yoy_pct", "period_end"],
                  [[companies["year"]] + [r[k] for k in ("company", "industry", "value", "prior", "yoy", "period_end")]
                   for r in companies["rows"]])

    header = ["date", "series_id", "label", "sector", "measure", "value_usd_billions",
              "mom_pct", "qoq_pct", "saar_pct", "yoy_pct"]
    for freq, name in (("M", "monthly"), ("Q", "quarterly")):
        rows = [[r["date"], sid, s["label"], s["sector"], s["measure"],
                 round(r["value"] / s["per_billion"], 3), r["mom"], r["qoq"], r["saar"], r["yoy"]]
                for sid, s in series.items() if s["freq"] == freq for r in s["rows"]]
        write_csv(out / f"{name}_metrics.csv", header, sorted(rows))
    write_csv(out / "release_dates.csv", ["date", "time_et", "release", "release_id"],
              [[r["date"], r["time_et"], r["name"], r["release_id"]] for r in releases])
    write_ics(out / "releases.ics", releases)

    text = alerts(old, series, releases, today)
    Path("alert.md").unlink(missing_ok=True)
    if text:
        Path("alert.md").write_text(text + "\n")
    old_path.write_text(json.dumps({"updated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
                                    "series": series, "releases": releases, "sectors": sectors,
                                    "companies": companies, "company_note": note}, separators=(",", ":")))
    print(f"Wrote {len(series)} series and {len(releases)} release dates to {out}")


if __name__ == "__main__":
    main(*sys.argv[1:])
