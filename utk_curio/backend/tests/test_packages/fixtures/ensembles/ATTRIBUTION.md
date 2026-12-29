# What two papers' own code returned

The method of `curio.ensembles@1` is that of x-weather, and ProWis builds on it. The
package's tests hold it to the numbers in these two files. The code of each original,
unchanged, returned them on the input named here. Each file is a small part of what
was recorded on 2026-12-26: enough to show each rule.

## `x-weather.json`

- **Code:** the server's functions of x-weather, https://github.com/carolvfs/x-weather,
  `wrf-server/bin/structure.js` on its branch `main` at commit 990d2f9c56f, run with
  Node 26, d3 6.2.0 and csv-parser 2.3.2.
- **Input:** the values of x-weather's 160 published runs, its branch `gh-pages` at
  commit 7da40d5bf44. The Data Catalog holds them as `data.x-weather.rain-2011` and
  `data.x-weather.k-index-2011`. x-weather holds 0 where the K-index is missing, and
  the tests put those zeros back before they compare.
- **Output,** rounded to six decimals, over the region of the paper's Figure 5, rows 15
  to 42 and columns 34 to 73 of the grid, and grouped by the Cloud Microphysics scheme:
  - `runs`: for the 40 runs of each scheme, by their number, at 1 am on January 12,
    2011, the 90% quantile of the rain, the spread around it, and the share of the
    cells with 10 mm or more;
  - `groups`: at each of the 25 times, for each scheme and for all the runs, the
    average and the 90% quantile of the rain, each with the ends of its band;
  - `intervals`: at each of the 25 times, for each scheme, the share of the cells in
    each of the seven intervals of rain, which x-weather writes with one decimal;
  - `maps`: at 1 am on January 12, over the 40 runs with the Kessler scheme, in rows 23
    to 28 and columns 81 to 88, the 90% quantile of the rain, the spread around it, the
    share of the runs with 10 mm or more, and that share among the runs whose K-index
    reaches 35, where x-weather gives 0 when there are none.

## `prowis.npz`

- **Code:** the server's functions and SQL of ProWis, https://github.com/carolvfs/ProWis,
  at commit 9f6801a132f, run with Python 3.10 and numpy, on SQLite in the place of its
  database.
- **Input,** made up with a seed of 8: five runs of 48 hours on a grid of 7 rows and 9
  columns. The file holds its K-index (`kidx`) and upward wind (`omg`) at the three
  hours that `hours` names, `[run, hour, row, column]`, and the total of its rain from
  hour 7 to hour 18 (`rain`, `[run, row, column]`).
- **Output,** at the same hours or of that rain: `by_run_avg` and `by_run_max`, each run's
  average and maximum K-index over the grid; `by_run_grid_pt`, its K-index in the cell in
  row 3 and column 4, counted from 0; `by_run_kidx_27` and `by_run_omg_5`, whether any
  cell of the run reaches that limit; `map_avg`, `map_max` and `map_kidx_27`, in each
  cell at hour 12, the average and the maximum K-index of the runs and the share of them
  that reaches 27; `map_run_1`, the first run's; and `map_rain_avg` and `map_rain_max`.
