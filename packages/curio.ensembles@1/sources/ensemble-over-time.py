"""Ensemble Over Time: for an area at each time, a measure over its cells, by run,
by group of runs and by interval of values. Its inputs, by circle:

  0. the runs: a raster whose bands are tagged `run` and `time`, a dict of such
     rasters by variable, or a list of runs, as a Simple View gathers them;
  1. the table of the runs: a row for each, its name in `run`, and a column for
     each thing they differ in. It is needed to group them;
  2. the area: a layer of polygons or points. Without it, the whole grid.

Only the first is needed. Where one input brings several of them, or another
node gives a setting, the call reads it from there, such as
`table=input_0["runs"]` or `limit=input_1["limit"]`.

It returns a dict of three tables: `runs`, `groups` and `intervals`.
"""
from ensembles import ensemble_over_time

return ensemble_over_time(
    runs=input_0, table=input_1, area=input_2,
    group_by=[!! group_by !!], measure=[!! measure !!], quantile=float([!! quantile !!]), limit=[!! limit !!],
    intervals=[!! intervals !!], lowest=[!! lowest !!], variable=[!! variable !!], unit=[!! unit !!],
)
