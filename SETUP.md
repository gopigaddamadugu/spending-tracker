# Set up from your iPhone (Safari)

## 1. Get your key and create the repo
1. Get a free key at https://fredaccount.stlouisfed.org/apikeys
2. At github.com, create a **public** repository named `investment-tracker`, with "Add a README" turned on.
   (Free GitHub Pages needs a public repo. The data is public; your key stays hidden.)

## 2. Add the three files
1. **Add file > Upload files**: choose `tracker.py` and `index.html` from the Files app, then Commit.
2. **Add file > Create new file**: type the name `.github/workflows/update.yml`
   (the slashes create the folders), paste the contents of `update.yml`, then Commit.

If a button is missing, tap **aA** in Safari and choose **Request Desktop Website**.

## 3. Add the key and turn on the page
1. **Settings > Secrets and variables > Actions > New repository secret**
   Name: `FRED_API_KEY`. Value: your key.
   Add a second secret, `SEC_CONTACT`, with your email address. The SEC requires a contact with each request
   and needs no key. Without it, everything except the Companies tab still works.
2. **Settings > Pages > Source: GitHub Actions**.
3. **Actions > Update tracker > Run workflow**. It should finish with a green check.

## 4. Put it on your Home Screen
Open `https://YOURNAME.github.io/investment-tracker/` in Safari, tap **Share > Add to Home Screen**.

## 5. Alerts
- **Release calendar:** in the Calendar app, tap **Calendars > Add Calendar > Add Subscription Calendar** and paste
  `https://YOURNAME.github.io/investment-tracker/data/releases.ics`
- **New data:** the workflow opens a GitHub issue that mentions you. Turn on notifications in the GitHub app or email.
- GitHub can start scheduled runs late. If it emails that the schedule was disabled, re-enable it in Actions.

## Other ways to use it (no lock-in)
- **Google Sheets:** put this in cell A1 (use `quarterly_metrics.csv` or `release_dates.csv` in other tabs):
  `=IMPORTDATA("https://YOURNAME.github.io/investment-tracker/data/monthly_metrics.csv")`
- **Excel:** Data > From Web, with the same address.
- **Your own computer or server:** `FRED_API_KEY=yourkey python3 tracker.py` (Python 3.9+, nothing to install),
  then run it with cron or Task Scheduler. To view the page, copy `index.html` into `site/`
  and run `python3 -m http.server -d site`.

## Sector and company rankings
- **Sectors:** every Census construction category on FRED, private and public, latest month vs a year earlier.
  Single months can be noisy, so each sector has a 3-month flag: **Rising** or **Falling** means the
  year-over-year change pointed that way in each of the last 3 months, otherwise **Mixed**. Steady risers lists the first group.
- **Companies:** the 25 SEC filers with the most cash spent on property and equipment, latest full year vs the one before.
  Figures are worldwide, not US only. Private companies and most foreign filers are missing, leases paid without
  buying are not counted, and a parent and its subsidiary can both appear.
- For spreadsheets, use `data/sector_ranking.csv` and `data/company_capex.csv`.

## India tab
Add `india.py` to the repo root and replace `index.html` and `.github/workflows/update.yml`. No key is needed.

| Panel | Source | Notes |
|---|---|---|
| Fixed investment | MoSPI, quarterly GDP | Real terms, public and private combined |
| Central government capex | Controller General of Accounts, monthly | Running total since April, states excluded |
| Capital and construction goods | MoSPI industrial production | Output index, not spending |

Indian figures here are not seasonally adjusted, so only year-over-year changes are shown. There is no company
or construction-by-sector view, and no alerts for India. Spreadsheet files: `data/india_*.csv`.

## How the numbers work
| Measure | Monthly series | Quarterly series |
|---|---|---|
| MoM | month vs prior month | not applicable |
| QoQ | latest 3 months vs prior 3 | quarter vs prior quarter |
| SAAR | QoQ compounded 4 times | same |
| YoY | vs same month a year earlier | vs same quarter a year earlier |

- Every run re-pulls about 6 years, so revisions are picked up. Git history keeps the older versions.
- Monthly construction figures are already annual rates. Capital goods figures are monthly totals, so they aren't stacked with construction.
- Real (chained-dollar) series don't add up exactly, so stacked charts use current dollars.

## Choices that differ from your request
- `GCE` includes government consumption (such as salaries), so the public vs private investment chart uses
  government **gross investment** (`A782RC1Q027SBEA`, real: `A782RX1Q020SBEA`). `GCE` is still tracked.
- `ANDEVS` includes aircraft while `NEWORDER` excludes it. `ANXAVS` (shipments ex-aircraft) is added for a like-for-like comparison.
- Release dates use `fred/release/dates` (one call per report) instead of `fred/releases/dates` (all reports).

## To change it
Add a series by adding one line to `SERIES` in `tracker.py`. Add a report in `RELEASES`.
