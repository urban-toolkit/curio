# `curio.weather-simulations@1`: Weather Simulations

Runs of the weather model [WRF](https://github.com/wrf-model/WRF), set up in
Curio. One document holds a whole ensemble: what all its runs share, and a line
for each run with only what it changes.

It has two nodes:

- **WRF Settings**, `curio.weather-simulations/wrf-settings`, gives every run in
  full, the model's domains on a map, and the files that WRF reads. It starts
  nothing.
- **WRF Runs**, `curio.weather-simulations/wrf-runs`, goes below it when a
  [server](#the-runs-on-a-server) runs the model. It sends the runs there, and
  brings back how far each one is and its finished hours, for maps and charts.

Without a server, a person [takes the files to a cluster](#taking-the-runs-to-a-cluster)
and releases each run there.

Paper: Carolina Veiga Ferreira de Souza, Suzanna Maria Bonnet, Daniel de Oliveira, Marcio Cataldi, Fabio Miranda, Marcos Lage. [ProWis: A Visual Approach for Building, Managing, and Analyzing Weather Simulation Ensembles at Runtime](https://doi.org/10.1109/TVCG.2023.3326514). IEEE Transactions on Visualization and Computer Graphics 30(1), 738-747, 2024.

The settings, the domains and the steps of a run are ProWis's, in the words of
WRF 4.8.1. [`sources/wrf_settings/SOURCE.json`](sources/wrf_settings/SOURCE.json)
names its files and commit, and what is different here.

## The document

```json
{
  "period": "[!! input_0:event !!]",
  "domains": { "boxes": "[!! input_0:boxes !!]" },
  "boundaryData": "GFS",
  "physics": {
    "microphysics": "Kessler",
    "cumulus": "Kain-Fritsch",
    "boundaryLayer": "MYNN3",
    "surfaceLayer": "MM5",
    "landSurface": "Noah-MP"
  },
  "runs": [
    { "name": "root" },
    { "name": "wsm6", "from": "root", "physics": { "microphysics": "WSM6" } },
    { "name": "mrf", "from": "root", "physics": { "boundaryLayer": "MRF" } },
    { "name": "mrf-bmj", "from": "mrf", "physics": { "cumulus": "BMJ" } },
    { "name": "damped", "from": "root", "namelist": { "dynamics": { "w_damping": 1 } } }
  ]
}
```

The first part is what all the runs share. Then each run is a line: its name, the
run it comes from, and only what it changes. `mrf-bmj` comes from `mrf`, so it has
MRF and changes the cumulus scheme too. A run follows the one it comes from: when
`mrf` changes, so does `mrf-bmj`.

| Word | What it says | In a line too |
|---|---|---|
| `server` | The name of a [server](#the-runs-on-a-server) that runs the model, such as `wrf.example.org`. In a new node the widget **Server** holds it. Empty or left out, there is none | No |
| `period` | `start`, with its clock's distance from GMT, such as `2030-01-31T00:00Z`, and `hours` or `end`. A run begins at 00, 03, 06 ... GMT and lasts a multiple of 3 hours, as the boundary data comes every 3 hours | Yes. A later `start` keeps the end when the dates give one, and the length when they give `hours` |
| `domains` | `boxes`, one to three, each inside the one before and three times finer: west, south, east, north, in degrees. `cellSize`, the cell of the first, in m. `levels`, 45 without it, and 44 or more | `levels` alone. The runs of a document share their boxes, so that they can be compared cell by cell |
| `boundaryData` | `GFS` or `ECMWF`, the global forecast that a run begins from and that holds it at the edges of the first box | Yes |
| `physics` | One scheme of each kind, by its name | Yes, each kind apart |
| `output` | `everyHours`, the hours from one file of output to the next: 1 without it | Yes |
| `namelist` | Any other of WRF's 2,246 settings, by its own section and name: a value, or a list with one for each domain | Yes, setting by setting |
| `description` | A few words for people | Yes |

The node's editor suggests what can follow, with each scheme's full name, and
underlines a wrong word. Any value can be a widget: `"cumulus": "[!! cumulus !!]"`
gives a run a menu, on a dashboard too.

### The schemes

| Kind | Name | What it is | In `namelist.input` |
|---|---|---|---|
| `microphysics` | `Kessler` | Warm rain alone, with no ice | `mp_physics = 1` |
| | `WSM3` | WRF Single-Moment, three classes | `3` |
| | `Eta (Ferrier)` | Ferrier, of the Eta model | `5` |
| | `WSM6` | WRF Single-Moment, six classes, with graupel | `6` |
| | `Goddard` | With ice, snow, graupel and hail | `7` |
| | `Thompson` | With ice, snow and graupel | `8` |
| `cumulus` | `Kain-Fritsch` | Deep and shallow storms, by a flux of mass | `cu_physics = 1` |
| | `BMJ` | Betts-Miller-Janjic, toward a well-mixed column | `2` |
| | `Grell-Freitas` | An ensemble that fades out in finer cells | `3` |
| | `Grell-3D` | An ensemble, for fine cells too | `5` |
| | `Grell-Devenyi` | An ensemble of many closures | `93` |
| `boundaryLayer` | `MYNN3` | Mellor-Yamada-Nakanishi-Niino, level 3 | `bl_pbl_physics = 5`, `bl_mynn_closure = 3.0` |
| | `YSU` | Yonsei University | `1` |
| | `MYJ` | Mellor-Yamada-Janjic | `2` |
| | `MRF` | Medium Range Forecast | `99` |
| | `BouLac` | Bougeault-Lacarrère | `8` |
| `surfaceLayer` | `MM5` | Of the MM5 model, as revised in 2012 | `sf_sfclay_physics = 1` |
| | `MM5 Old` | Of the MM5 model, before that | `91` |
| | `Janjic` | Of the Eta model | `2` |
| `landSurface` | `Noah-MP` | Soil water, snow and plants, in many options | `sf_surface_physics = 4`, `fractional_seaice = 1` |
| | `5-layer` | The soil's heat alone, in five layers | `1`, `fractional_seaice = 0` |

WRF runs `MYJ` with the surface layer `Janjic` alone, `YSU` and `MRF` with `MM5`
or `MM5 Old`, and `MYNN3` and `BouLac` with any of the three.

**`MYNN3` with `Kessler`, `WSM3` or `Eta (Ferrier)` needs one more line in WRF
4.8.1.** These three have no snow of their own. The code of MYNN reads it all the
same, from memory that nothing has set, and a run crashes at random, after minutes
or after hours. Before WRF is compiled, add the second of these lines below the
first, in `phys/MYNN-EDMF/WRF/module_bl_mynnedmf_driver.F90`:

```fortran
    sqi(k) = zero
    sqs(k) = zero
```

The [scheme's own repository](https://github.com/NCAR/MYNN-EDMF) has that line. The
node names the runs that it concerns, unless the document names a server, which
brings its own WRF.

### The other settings

`namelist` reaches every setting that WRF has a name for, those of its further
streams of output among them. This run takes shorter steps, and writes the air at
three pressures too, every 3 hours:

```json
{
  "name": "pressures",
  "from": "root",
  "namelist": {
    "domains": { "time_step": 90 },
    "diags": { "p_lev_diags": 1, "num_press_levels": 3, "press_levels": [85000, 50000, 20000] },
    "time_control": {
      "io_form_auxhist23": 2,
      "auxhist23_interval": 180,
      "frames_per_auxhist23": 1,
      "auxhist23_outname": "pressures_d<domain>_<date>"
    }
  }
}
```

- **The step of the model** is the longest that WRF takes, 6 seconds for each km of
  the first box's cell, in whole seconds. A run that becomes unstable takes a
  shorter `time_step`.
- **The levels** are laid by WRF from the ground to 5,000 Pa: thin ones first, each a
  tenth thicker than the one below, then even ones. Fewer than 44 need settings of
  their own in `domains`: `eta_levels`, with a number for each level from 1 down to
  0, or a larger `dzstretch_s`. WRF's older way of laying them, `auto_levels_opt` 1,
  is not checked.
- **What goes together** is for a person to know, such as the pressures and the
  stream that writes them: the node checks the name of a setting and its kind of
  value, and no more.

## The dates and the boxes from other nodes

The document names no place. A node before it can give the dates and the boxes:

```python
import geopandas as gpd
import pandas as pd
from shapely.geometry import box

event = pd.DataFrame([{
    "title": "Heavy rain in Angra dos Reis",
    "start": "2022-03-30T21:00-03:00",
    "end": "2022-04-01T21:00-03:00",
}])
boxes = gpd.GeoDataFrame(
    {"resolution": [18000, None, None]},
    geometry=[box(-50, -27.5, -38, -17), box(-47.2, -25, -40.6, -20.3), box(-44.6, -23.6, -41.6, -21.9)],
    crs=4326,
)
return {"event": event, "boxes": boxes}
```

- **The dates** are a table of one row with `start`, and `end` or `hours`. Its
  other columns are left alone.
- **The boxes** are a layer of one to three areas in any coordinate system, such as
  those drawn in a [Map Editor](../../docs/USAGE.md#the-map-editor-node). The node
  takes the box around each, the largest first. The cell of the first comes from a
  column `resolution`, unless the document has a `cellSize`. An area can be 180
  degrees wide at most. In degrees, one that crosses the line of 180 goes on past it,
  as from 174 to 186, or is cut there in two.

## What WRF Settings returns

Three things, each under its name:

- **`runs`**, a table with a row for each run and nothing left out: `run`, `from`,
  the five schemes, `start` and `end` on the clock of the document, `hours`,
  `boundaryData`, `levels`, `everyHours`, `namelist` and `description`. A Simple
  View shows it.
- **`domains`**, a layer with the outline of each domain where the model puts it:
  `domain`, `parent`, `resolution` in m, `cells_east`, `cells_north`,
  `i_parent_start`, `j_parent_start`, `west`, `south`, `east` and `north`. A domain
  is whole cells, so its sides lie up to half a cell from those of its box, a cell of
  the domain around it. An Autark map draws it over the boxes.
- **`files`**, for each run its texts by name: `namelist.wps` and `namelist.input`,
  WRF's two settings files, `run.json`, the run in a few words, and `run_wrf.py`, its
  script.

The next node reads the table as `[!! input_0:runs !!]` and the layer as
`[!! input_0:domains !!]`. The texts are for code alone: `input_0["files"]`.

When the document names a server, it returns two more, which WRF Runs takes:
**`server`**, that name, and **`ensemble`**, the document without it and with the
dates and the boxes of other nodes written in. As the document of another WRF
Settings node, it gives the same runs.

## What it refuses

The node stops at what no run can be made of, and at what would stop WRF on the
cluster, and says every reason at once:

- a run that comes from one that is not there, or from itself, and two runs of one
  name;
- schemes that WRF does not run together, such as `MYJ` with `MM5`;
- a box that leaves the one around it or comes within two of its cells, and one of
  fewer than 10 cells each way, or of more than 5,000, as of a cell given in km;
- levels that end below the top of the air, or are too thick, by the rule WRF lays
  them by;
- dates that are no time of the boundary data, and a run that is longer than its
  forecast, which ends after 384 hours;
- a setting that WRF does not have, or one of the wrong kind, and one that another
  word of the document writes, such as `cu_physics`.

These settings stay as they are: `frames_per_outfile`, `adjust_output_times`,
`history_outname`, `io_form_history`, `nocolons` and those that begin with
`history_begin` and `history_end`, by which each hour of output is one file named
after its run and the hour, `interval_seconds`, and `num_metgrid_levels`, which the
script reads from the data.

## The runs on a server

Name the server in WRF Settings, connect WRF Runs below it, and run both. WRF Runs
sends each run that the server does not have, and says in seconds how far every
run is. A new run waits on hold until somebody starts it on the server. Running the
node again restarts nothing: it brings the hours that were finished since, also of a
run that goes on. Change a line of the document, and that run and those that come
from it are new.

| Widget | What it is |
|---|---|
| Domain | The domain of the model to hand on: `finest`, or its number, which is 1 for the first box |
| Only the area of the innermost box | Cuts that domain to the innermost one, where the model puts it |

It returns two things, each under its name:

- **`runs`**, a table with a row for each run: `run`, `from`, `state`, `hours`, such
  as `31 of 48`, `says`, and then the run's own settings. A Simple View shows it.
- **`fields`**, a list with a dict for each run, as the nodes of
  [Ensembles](../curio.ensembles@1/README.md) read them: `about`, the run's row, with
  the first line of `says` alone, `variables`, a table with the `unit` and the
  `lowest` value of each variable, and a raster under each variable's name. A band
  is one finished hour, with the `run` and its `time` in its tags, on the clock of
  the document's dates. A run with no finished hour has no raster.

| `state` | What it means |
|---|---|
| `on hold` | It waits until somebody starts it on the server |
| `waits its turn` | It was started, and goes after the run that is running |
| `running` | `says` tells about how long it still takes |
| `done` | It is whole |
| `failed`, `stopped` | It ended before its last hour. The hours it finished stay, and `says` has the last lines of a model that failed |
| `unknown` | The server does not have it. `says` tells why, where there is a reason |

| Variable | What it is |
|---|---|
| `rain` | The rain of the hour that ends then, in mm |
| `temperature` | 2 m above the ground, in degC |
| `temperature_850`, `temperature_700`, `temperature_500` | At that pressure, in hPa, in degC |
| `humidity_850`, `humidity_700` | The relative humidity there, in % |
| `wind_east_850`, `wind_north_850`, `wind_east_300`, `wind_north_300` | The wind toward the east and toward the north there, in m/s |
| `upward_wind_500` | The upward wind there, in m/s |

A level that lies below the ground has no value. Values are kept in steps of 0.01,
and the upward wind in steps of 0.001.

An **Ensemble Map** or an **Ensemble Over Time** below it takes the runs as
`runs=input_0["fields"]`, in the first line of its call, and works on every variable
of them. A Python Computation node between the two hands on one alone, such as the
rain: `return [{part: run.get(part) for part in ("about", "variables", "rain")} for run in input_0["fields"]]`.

**The server** is a machine that runs WRF and answers Curio. Curio's administrator
names the servers that a Curio may use ([Deployment](../../docs/DEPLOYMENT.md)), and
another name stops WRF Runs. Curio sends the document and the user name of who asks,
and no code: the server writes the files of each run itself, with the code of WRF
Settings, and fetches the forecast. It knows a run by its settings, so lines,
dataflows and accounts with the same settings share one run, which is computed once.
It keeps the finished hours. The owner and the editors of a saved dataflow send runs.
Anybody else, such as a dashboard's visitor, sees what the server has of them.

## Taking the runs to a cluster

A Data Export node with this code gives one zip, a folder for each run:

```python
import zipfile

path = curio_output_file("runs.zip")
with zipfile.ZipFile(path, "w") as folders:
    for run, texts in input_0["files"].items():
        for name, text in texts.items():
            folders.writestr(f"{run}/{name}", text)
return path
```

On the cluster, each ensemble has a folder of its own:

```
<place>/
├── site.json                 # where the cluster has what it needs
├── gfs/20300131/             # a forecast of GFS, one folder for each day
├── land/WPS_GEOG/            # the land data of WPS
└── runs/<ensemble>/<run>/    # the run's four files
```

Hand a run over from its folder: `sbatch run_wrf.py`. It waits on hold, by a line
of the script itself, until a person releases it. The script then:

1. takes what the run it comes from has prepared already, when the dates and the
   source of the boundary data, or the domains, are the same. It waits for no other
   run: what is not there yet, it prepares itself. `prepared.json` in a run's folder
   says what lies ready there, and what for. A run that is handed over again keeps
   it: delete that file to have all of it prepared, or taken, anew;
2. prepares the rest with WPS: `geogrid.exe`, `ungrib.exe` and `metgrid.exe`;
3. runs `real.exe` and `wrf.exe`, and checks that every hour has its file, such as
   `root_d01_2030-01-31_00:00:00.nc`.

It stops with the last lines of a program that fails, of the process that broke off
when the model runs on several. What a run has taken stays in its folder when the
other run's is deleted.

- **Boundary data.** It prepares GFS alone, from the files a person brought,
  under NOAA's names: `gfs.t00z.pgrb2.0p25.f000` and one for every 3 hours after
  it. It stops for `ECMWF`.
- **The place** is three folders above the run. When a queue names it in the variable
  `WRF_PLACE`, the script stops unless the run's folder, with every link followed,
  lies two folders deep in its `runs`.
- **Where things are.** `site.json` says it, and each of its lines can be left
  out:

  | Line | Without it |
  |---|---|
  | `"wrf"`, the folder of WRF, with `main/` and `run/` | `/opt/WRF` |
  | `"wps"`, the folder of WPS | `/opt/WPS` |
  | `"land"`, the land data of WPS | `<place>/land/WPS_GEOG` |
  | `"boundaryData"`, the files of each source | `{"GFS": "<place>/gfs/%Y%m%d/gfs.t%Hz.pgrb2.0p25.f{hour:03d}"}` |
  | `"mpirun"`, the command that starts a program on several processes, as a list | `["mpirun", "-np", "{processes}"]` |

- **The processes.** WRF gives each process at least 10 points of every domain, both
  ways, and stops when there are too many. The script puts the most that fit, of
  those the job has, in the place of `{processes}`, and says so. A command with a
  number of its own, or a run that sets `nproc_x` or `nproc_y`, is left as it is.
- **The queue.** Its first lines ask Slurm for 8 processes and 24 hours. Options of
  the command go before them: `sbatch --ntasks=32 run_wrf.py`. Three more queues
  find the lines that hold the job there: PBS with `qsub run_wrf.py`, LSF with
  `bsub < run_wrf.py`, which may leave them unread without the `<`, and Grid Engine
  with `qsub -S /usr/bin/python3 run_wrf.py`, which starts a script in a shell
  otherwise.

It needs Python 3.6 or later on the cluster, and nothing beside it.

## Functions

Each node is a call of one function. That of WRF Settings takes its document, and
that of WRF Runs the folder that Curio's `curio_load_runs(input_0)` gives, with the
server's answer in it:

| Function | Module | What it does |
|---|---|---|
| `set_up(document)` | `wrf_settings` | Gives every run of an ensemble in full, its domains, and the files that WRF reads |
| `runs_of(folder, *, domain="finest", inner_box=False, output_file)` | `wrf_runs` | Says how far each run of an ensemble is on its server, and gives its finished hours as rasters |

A Python Computation node cannot call them: use the two nodes.

## Setup

Add the package from the Node Catalog. Curio installs its Python libraries with it:
`geopandas`, `numpy`, `pandas`, `rasterio` and `shapely`.
