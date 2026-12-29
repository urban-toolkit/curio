"""Ensemble Map: for each cell of the grid at one time, a measure over a group of
runs. Its inputs, by circle:

  0. the runs: a raster whose bands are tagged `run` and `time`, a dict of such
     rasters by variable, or a list of runs, as a Simple View gathers them;
  1. the table of the runs: a row for each, its name in `run`, and a column for
     each thing they differ in. It is needed to choose a group;
  2. the area: a layer of polygons or points. Without it, the whole grid;
  3. the condition: the runs of another variable. Only the runs in which it
     reaches the condition's limit then count.

Only the first is needed. Where one input brings several of them, or another
node gives a setting, the call reads it from there, such as
`table=input_0["runs"]` or `time=input_1["time"]`.

It returns a raster of two bands: the measure, and how many runs it stands on.
"""
from ensembles import ensemble_map

return ensemble_map(
    runs=input_0, table=input_1, area=input_2, condition=input_3,
    output_file=curio_output_file,
    group_by=[!! group_by !!], group=[!! group !!], time=[!! time !!],
    measure=[!! measure !!], quantile=float([!! quantile !!]), limit=[!! limit !!], spread=[!! spread !!],
    condition_limit=[!! condition_limit !!], variable=[!! variable !!], unit=[!! unit !!],
)
