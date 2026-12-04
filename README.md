# geotech-fraud-case

Intern case study: account takeover at GeoTech (Sep 2020).

## Layout

```
data/                     raw CSVs (never modified)
src/fraudcase/
  data_quality.py         field validity checks (ERROR vs WARNING)
  geo.py                  haversine distance, implied speed, solar local time
  analyze.py              Part 1 feature table  -> output/part1_features.csv
  run_sql.py              loads CSVs into in-memory SQLite, runs src/sql/*.sql
src/sql/
  shared_devices.sql      devices used by >1 customer (required query)
  shared_ips.sql          exact IPs used by >1 customer (supporting)
tests/                    pytest unit tests
docs/part1_analysis.md    Part 1 write-up (verdicts, connections, assumptions)
```

## Run

Python 3.10+.

```powershell
pip install -r requirements.txt
$env:PYTHONPATH = "src"
python -m fraudcase.analyze      # data-quality flags + distance/speed table
python -m fraudcase.run_sql      # SQL queries (SQLite, stdlib - no DuckDB needed)
python -m pytest                 # tests (pytest.ini already sets pythonpath=src)
```

bash: `PYTHONPATH=src python -m fraudcase.analyze`

To run on new data (e.g. an extra transaction added during the interview), append the row to a copy of `transactions.csv` and run `python -m fraudcase.analyze --data <dir>`.
