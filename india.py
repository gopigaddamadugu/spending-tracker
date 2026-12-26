#!/usr/bin/env python3
"""India investment data for the India tab. Standard library only, no API key.

  python india.py          # writes site/data/india.json and india_*.csv

Sources: MoSPI eSankhyiki API (GDP fixed investment, industrial production) and
the Controller General of Accounts monthly pages (central government capex).
A source that fails keeps its last good copy and is reported on the tab.
"""
import csv, html, json, re, ssl, sys, time, urllib.parse, urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

MOSPI = "https://api.mospi.gov.in/api/"
CGA = "https://cga.nic.in/writereaddata/MonthAccount/{m}{y}/DATA{a:02d}{b:02d}.htm"
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]

# MoSPI's server needs legacy TLS renegotiation. Certificate checks stay ON.
TLS = ssl.create_default_context()
TLS.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 investment-tracker"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=40, context=TLS) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError:
            raise                      # a missing page will not appear by retrying
        except OSError:
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))


def mospi(path, **params):
    rows, page = [], 1
    while True:
        query = urllib.parse.urlencode(dict(params, limit=200, page=page, Format="JSON"))
        data = json.loads(get(f"{MOSPI}{path}?{query}"))
        rows += data["data"]
        if page >= data["meta_data"]["totalPages"]:
            return rows
        page += 1


def pct(new, old):
    return None if new is None or not old else round((new / old - 1) * 100, 1)


def investment():
    """Quarterly gross fixed capital formation, rupees crore. Fiscal year starts in April."""
    rows = mospi("nas/getNASData", base_year="2022-23", series="Current",
                 frequency_code="Quarterly", indicator_code=9)
    q = {(int(r["year"][:4]), int(r["quarter"][1])): (float(r["constant_price"]), float(r["current_price"]))
         for r in rows if r.get("constant_price") and r.get("current_price")}
    if not q:
        raise ValueError("no quarterly rows")
    return [{"period": f"Q{n} FY{(y + 1) % 100:02d}", "real": v[0], "nominal": v[1],
             "real_yoy": pct(v[0], q.get((y - 1, n), [None])[0]),
             "nominal_yoy": pct(v[1], q.get((y - 1, n), [None, None])[1])}
            for (y, n), v in sorted(q.items())]


def production():
    """Industrial production by use. An output index, not money spent."""
    rows = mospi("iip/getIipData", base_year="2022-23", frequency="Monthly", type="Use-based category")
    out = {}
    for name, prefix in (("Capital goods", "Capital"), ("Infrastructure and construction goods", "Infrastructure")):
        series = {(int(r["year"]), MONTHS.index(r["month"])): r for r in rows
                  if r["category"].startswith(prefix) and r.get("index") is not None}
        if not series:
            raise ValueError(f"no rows for {name}")
        out[name] = [{"period": f"{MONTHS[m][:3]} {y}", "index": float(r["index"]),
                      "yoy": None if r.get("growth_rate") in (None, "") else float(r["growth_rate"])}
                     for (y, m), r in sorted(series.items())][-24:]
    return out


def parse_capex(page):
    """(budget, spent so far) in rupees crore from a CGA 'at a glance' page."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    m = re.search(r"Capital\s+Expenditure\D{0,20}?([\d,]{5,})\s+([\d,]{4,})", text)
    if not m:
        raise ValueError("Capital Expenditure row not found")
    return tuple(float(x.replace(",", "")) for x in m.groups())


def cga_month(fy, month):
    year = fy if month >= 4 else fy + 1
    try:
        return parse_capex(get(CGA.format(m=month, y=year, a=fy % 100, b=(fy + 1) % 100)))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None                # not published yet
        raise


def capex(today):
    """Central government capital spending, running total since April, vs a year earlier."""
    fy = today.year if today.month >= 4 else today.year - 1
    order = [4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3]
    for start in (fy, fy - 1):         # early in a new year, show the last one
        rows = []
        for month in order:
            now = cga_month(start, month)
            if now is None:
                break
            before = cga_month(start - 1, month)
            y = start if month >= 4 else start + 1
            rows.append({"period": f"{MONTHS[month - 1][:3]} {y}", "budget": now[0], "ytd": now[1],
                         "prior": before[1] if before else None,
                         "yoy": pct(now[1], before[1]) if before else None,
                         "budget_used": round(now[1] / now[0] * 100, 1)})
        if rows:
            return rows
    raise ValueError("no monthly pages found")


def main(out="site/data"):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "india.json"
    result = json.loads(path.read_text()) if path.exists() else {}
    notes = []
    for key, name, pull in (("investment", "GDP investment", investment),
                            ("production", "Industrial production", production),
                            ("capex", "Government capex", lambda: capex(date.today()))):
        try:
            result[key] = pull()
        except (OSError, ValueError, KeyError) as e:
            notes.append(f"{name} did not update ({type(e).__name__}: {e})"[:160])
            print(notes[-1])
    result.update(notes=notes, updated=datetime.now(timezone.utc).isoformat(timespec="minutes"))
    path.write_text(json.dumps(result, separators=(",", ":")))
    tables = {"india_investment": result.get("investment"), "india_capex": result.get("capex"),
              "india_production": [dict(category=k, **r) for k, v in result.get("production", {}).items() for r in v]}
    for name, rows in tables.items():
        if rows:
            with open(out / f"{name}.csv", "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
    print(f"India: {3 - len(notes)} of 3 sources updated")


if __name__ == "__main__":
    main(*sys.argv[1:])
