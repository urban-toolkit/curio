# Autark's TaxiVis, asked about the trips Curio ships

From Autark, https://github.com/urban-toolkit/autark, commit
12fb678011d9ac8c99afa9388b521122c8b72f75: `usecases/src/taxivis`, with what it uses
of `autk-core`, `autk-db` and `autk-ui`. Its code is run unchanged and outside a
browser, by `make_taxivis_fixtures.py` and `run_taxivis.mjs` beside this file, with
Node 26.8.2 and with DuckDB 1.5.3 in place of the database that the page starts in
the browser. The input is the page's own sample, which `scripts/build_taxivis_datasets.py`
turns into the datasets `data.nyc.yellow-taxi-trips-2013-01` and
`data.taxivis.new-york-neighborhoods`.

- `cases.json`: what is asked, made up for this test: the clicks, the drawn regions
  and the arrows of seven cases, a point inside each place that an arrow joins, and
  five time windows, whose days count from 0, Sunday.
- `answers.json`, a line for each answer. Under `answers`, for each query and time
  window: how many `trips` the page takes, the first 16 digits of the SHA-256 of
  their ids in order, joined by commas (`digest`), and how many of them it finds to
  start and to end in each neighborhood, by its number. Under `hours`, for each
  query: its trips in each of the 744 hours of the month, or the mean fare a mile,
  null where the page gives none.
- `neighborhoods.parquet`: the numbers of the neighborhoods that Autark's file gives
  the two ends of each trip, `pu_nbhd` and `do_nbhd`, 0 for none, in the order of the
  trips. The dataset leaves these two columns out.

The tests of `curio.trips@1` hold the trips of each query, their hours and their
neighborhoods to these files.
