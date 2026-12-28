# Autark's Urban Chronicles, run on the lots Curio ships

From Autark, https://github.com/urban-toolkit/autark, commit
12fb678011d9ac8c99afa9388b521122c8b72f75: `usecases/src/chronicles` and
`usecases/scripts/urban_chronicles`. Its code is run unchanged and outside a
browser, once, by `make_parcel_history_fixtures.py` beside this file, with
DuckDB 1.5.3 and Node 26.4.0. The input is Autark's own files for the
neighborhoods BK09 and BK38, which `scripts/build_brooklyn_lots_datasets.py`
turns into the dataset `data.nyc.downtown-brooklyn-lots`.

- `links.parquet`: the 57,975 links of `queryParcelLinks`, each a lot of a year
  and the lot of the next year it is linked to.
- `lots.parquet`: for each of the 61,974 rows, the id of the shape
  `register_geometry` gave it, the parent `parentLots` gave it, and its lineage
  from `parcelLineages`.
- `periods.parquet`: the periods of `parcelHistory` for the 212 lineages, a row
  for each lot of a period.
- `blocks.parquet`: the 3,495 yearly totals of blocks in Autark's `index.json`
  files, in the city's square feet and dollars.
- `shapes.json`: 11 lots made up for this test, in EPSG:2263, and the year whose
  shape `register_geometry` kept for each.

The tests of `curio.parcel-history@1` and of example 52 compare what they
compute with these files.
