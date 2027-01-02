# What ProWis's own code wrote for its runs

From ProWis, https://github.com/carolvfs/ProWis, at commit 9f6801a132f, run unchanged
on input made up for this test. Its database was SQLite in place of its own. No
weather model ran.

- `namelist.wps` and `namelist.input`: the two settings files of a first run, by
  `server/bin/NamelistsEditor.py` and `consts.py`. Its set-up is the one of Figure 1a
  of ProWis's paper: the domains of "three nested, 18 km" below, 48 hours from
  2022-03-31 00:00 GMT, boundary data of GFS, and the schemes Kessler, Kain-Fritsch,
  MYNN3, NoahMP and MM5.
- `options.json`: for each option of its menus in turn (`vis/src/consts/physics.jsx`),
  and for its two sources of boundary data, the one line that the option changes in
  these files, or null where nothing changes.
- `domains.json`: for boxes drawn in three places, as west, south, east and north in
  degrees, the domains that `vis/src/components/setupMap/SetupMap.jsx` makes of them,
  by its own names. Its functions ran with d3-geo 3 and d3-scale 4, outside a browser.
  The places and the boxes are made up.
- `steps.json`: for 13 cases of a run and the run it comes from, which of its six
  workflows `server/bin/Structure.py` picks, and which programs that workflow runs, as
  its file in `airflow/dags/` lists them. `domains` holds the domains that the cases
  name by their place in the list: the middle, the size and the beginning of each.

The tests of `curio.weather-simulations@1` hold the settings, the domains and the
steps of its node to these files.
