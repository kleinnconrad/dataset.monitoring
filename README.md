# Dataset Monitoring

A static site that sits on top of the dataset repositories. It shows the tables of each dataset, runs SQL queries on the records of the last two weeks in the browser, and reports whether each dataset is healthy and up to date. A GitHub Actions workflow builds the site once a week and deploys it to GitHub Pages.

Site: <https://kleinnconrad.github.io/dataset.monitoring/>

## Table of Contents
- [1. Pages](#1-pages)
- [2. Monitored Datasets](#2-monitored-datasets)
- [3. Build Process](#3-build-process)
- [4. Health Checks](#4-health-checks)
- [5. SQL Console](#5-sql-console)
- [6. Configuration](#6-configuration)
- [7. Local Usage](#7-local-usage)
- [8. Deployment](#8-deployment)
- [9. Development](#9-development)
- [10. Limitations](#10-limitations)

## 1. Pages

| Page | Content |
|---|---|
| Health (`index.html`) | One card per dataset with its status (healthy, needs attention, failing), the last successful pipeline run, the date of the newest data file, the records in the window and the results of the checks. |
| Tables (`tables.html`) | The tables of each dataset with record counts, loaded dates, file counts, sizes and columns with their types. Each table links to a query in the SQL console and to its Parquet file. |
| SQL (`sql.html`) | A SQL console that runs DuckDB in the browser on the Parquet files of the site. |

All pages read `data/status.json`, which the build writes.

## 2. Monitored Datasets

| Id (SQL schema) | Repository | Pipeline workflow | Schedule | Tables loaded in full |
|---|---|---|---|---|
| `economics` | [kleinnconrad/dataset.economics.germany](https://github.com/kleinnconrad/dataset.economics.germany) | `pipeline.yml` | Tuesdays and Fridays | `companies`, `series_catalog` |
| `fashion` | [kleinnconrad/dataset.fashion](https://github.com/kleinnconrad/dataset.fashion) | `daily_scraper.yml` | Tuesdays and Fridays | none |
| `politics` | [kleinnconrad/dataset.politics.germany](https://github.com/kleinnconrad/dataset.politics.germany) | `pipeline.yml` | Tuesdays and Fridays | `politicians` |
| `popculture` | [kleinnconrad/dataset.popculture.germany](https://github.com/kleinnconrad/dataset.popculture.germany) | `pipeline.yml` | Tuesdays and Fridays | `chart_catalog`, `entities` |
| `sociodemographics` | [kleinnconrad/dataset.sociodemographics.germany](https://github.com/kleinnconrad/dataset.sociodemographics.germany) | `pipeline.yml` | Wednesdays and Saturdays | `press_catalog`, `regions`, `series_catalog`, `snapshot_catalog` |
| `technology` | [kleinnconrad/dataset.technology](https://github.com/kleinnconrad/dataset.technology) | `pipeline.yml` | Tuesdays and Fridays | `technologies` |

The datasets are listed in `config/datasets.toml`. A table is a group of data files with the same name: `data/<table>/year=YYYY/month=MM/<table>_YYYY-MM-DD.json` in five repositories and `data/YYYY/MM/fashion_analytics_YYYY-MM-DD.json` in the fashion repository.

## 3. Build Process

The workflow `build.yml` runs on Sundays at 07:23 Berlin time, after the pipeline runs of Friday and Saturday. It also runs on pushes to `main` that change the code, the configuration or the pages, and can be started by hand. For each dataset, `src/main.py`:

1. Clones the newest commit of the repository without file contents (`git clone --depth=1 --filter=blob:none --no-checkout`) and lists the files of `data/`.
2. Selects the data files dated within the window (14 days including the day of the build), all files of the tables loaded in full, and the state files `data/state/run_log.jsonl`, `collectors.json` and `sources.json`.
3. Checks out only the selected files; git downloads their contents in one batch.
4. Converts each table into `data/<dataset>/<table>.parquet` with DuckDB. Columns are inferred from all records, and files with different columns are combined by name. The column `_file_date` holds the date of the file a record was read from. A table without files in the window is published with its columns and no records.
5. Reads the latest runs of the pipeline workflow from the GitHub API and evaluates the health checks.

The build writes the site to `build/site`. Nothing is committed: the repository holds only code and configuration.

The Parquet files are GitHub Actions artifacts, not files of the repository. The workflow packs `build/site` (the pages, the Parquet files and `data/status.json`) into the artifact `github-pages` of its run, which GitHub keeps for one day, and deploys it to GitHub Pages. The site serves each table at `https://kleinnconrad.github.io/dataset.monitoring/data/<dataset>/<table>.parquet`. Every deployment replaces the previous one, so the site holds only the files of the latest build; the complete history stays in the dataset repositories as JSON.

A dataset that cannot be cloned or read is reported as failing on the dashboard; the other datasets are still built.

## 4. Health Checks

| Check | Source | Result |
|---|---|---|
| Last pipeline run | GitHub API, runs of the pipeline workflow on `main` | Error if the latest completed run failed or timed out; warning if it was cancelled or skipped |
| Last successful run | GitHub API | Error if it is older than `max_age_days` (5 days) or missing |
| Newest data | Dates of the data files | Error if the newest file is older than `max_age_days` |
| Collectors | `run_log.jsonl`, `collectors.json` | Warning for each collector that failed, was skipped or blocked in the last run, or has consecutive failures; collectors that stopped at a deadline or quota, and collectors that no longer run (not in the last three runs), are noted |
| Last run (fashion) | `run_log.jsonl` | Error if the last normal run ended with a fatal error; failed feeds are noted |
| Sources | `sources.json` | Counts per source status, for information |
| Collection | The build | Error if the repository could not be read; warning if a table could not be converted |

The status of a dataset is the highest level of its checks: healthy, needs attention (warning) or failing (error). The dashboard shows a notice if the status is older than eight days, which means that the weekly build has stopped.

## 5. SQL Console

The console runs [DuckDB-WASM](https://github.com/duckdb/duckdb-wasm) 1.32.0, loaded from jsDelivr, in the browser. Tables are named `<dataset>.<table>`. When a query names a table for the first time, the console downloads its Parquet file from the site (see [Build Process](#3-build-process)) and registers it as a view; tables that are not used are not downloaded. DuckDB loads its Parquet reader from `extensions.duckdb.org` on first use.

Examples:

```sql
-- Records per day in the news items of the politics dataset
SELECT _file_date, count(*) AS records
FROM politics.news_items
GROUP BY _file_date
ORDER BY _file_date;

-- News items per source across three datasets
SELECT 'politics' AS dataset, source_id, count(*) AS records FROM politics.news_items GROUP BY ALL
UNION ALL
SELECT 'popculture', source_id, count(*) FROM popculture.news_items GROUP BY ALL
UNION ALL
SELECT 'sociodemographics', source_id, count(*) FROM sociodemographics.news_items GROUP BY ALL
ORDER BY records DESC;
```

A query is stored in the address of the page (`sql.html#sql=...`), so that it can be shared as a link. The result table shows up to 1,000 rows; the CSV download contains all rows. The Parquet files can also be downloaded from the Tables page and read with DuckDB, pandas or other tools.

## 6. Configuration

`config/datasets.toml` sets the window and the datasets:

| Field | Meaning |
|---|---|
| `build.window_days` | Days of data loaded per table, counted back from the day of the build (inclusive) |
| `id` | Permanent id; the SQL schema and the folder of the Parquet files |
| `title` | Name shown on the site |
| `repository` | Public GitHub repository as `owner/name` |
| `branch` | Branch that holds the data |
| `workflow` | File name of the pipeline workflow whose runs are checked |
| `schedule` | Schedule of the pipeline, shown on the dashboard |
| `max_age_days` | Maximum age of the last successful run and of the newest data file |
| `state_format` | `collectors` (run log, collector state, sources) or `fashion` (run log, sources) |
| `file_pattern` | Regular expression for the data files with the groups `table` and `date` |
| `full_tables` | Tables loaded with all files: small registries and catalogs |

Environment variables:

| Variable | Required | Meaning |
|---|---|---|
| `GITHUB_TOKEN` | No | Raises the rate limit of the GitHub API from 60 to 1,000 requests per hour. The workflow passes its own token; the build sends one request per dataset. |

## 7. Local Usage

Requirements: [uv](https://docs.astral.sh/uv/) and git.

```bash
uv sync
```

```bash
uv run python src/main.py
```

The site is written to `build/site`. Options: `--datasets politics,technology` builds selected datasets, `--skip-runs` skips the GitHub API, `--output` and `--work-dir` change the folders. To view the site, serve the folder over HTTP, since the pages load `data/status.json` with `fetch`:

```bash
python -m http.server --directory build/site 8000
```

## 8. Deployment

GitHub Pages must be enabled once with the source "GitHub Actions": Settings, Pages, Build and deployment, Source: GitHub Actions. The workflow `build.yml` then deploys the site on every run. The dataset repositories must stay public, since the build reads them without credentials.

After each scheduled or manually started run, the job `notify` posts a comment on the built commit that mentions the repository owner, as the dataset repositories do after their data commits. The comment states whether the build and the deployment succeeded and links the run and, after a deployment, the site. GitHub sends the owner an email for the mention if email is enabled for "Participating, @mentions and custom" in the notification settings of the account. The job also runs when a job failed or was cancelled; runs started by a push are not reported. It uses the token of the workflow and needs no secrets. A successful build does not mean that the datasets are healthy; their status is shown on the site.

## 9. Development

```bash
uv run pytest
```

```bash
uv run ruff check .
```

The tests run offline: they clone local git repositories and mock the GitHub API. The workflow `ci.yml` runs the tests on Python 3.11 and 3.14, `ruff`, `uv lock --check` and `actionlint`. Dependabot updates the Python dependencies (`pyproject.toml` and `uv.lock`) and the GitHub Actions once a week.

## 10. Limitations

- The status is updated once a week (and on pushes to `main`). A pipeline run that fails after the build appears on the dashboard with the next build; the workflow can be started by hand for an earlier check.
- No email is sent for a run that does not start. GitHub disables the schedule of a public repository after 60 days without activity in the repository.
- The window is based on the file dates, i.e. the day of the pipeline run that wrote a record, not on dates inside the records.
- Tables whose collectors run monthly or less often have no records in the window for most of the month; they are listed with their columns and zero records.
- The SQL console holds the downloaded tables in the memory of the browser. The current data of all tables is about 6.5 MB as Parquet.
- The published records keep the field `license` that the dataset repositories store with their sources' terms. The repository has no license file and grants no license for its code or the published data.
