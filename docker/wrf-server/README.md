# A WRF server for Curio

Runs of the weather model [WRF](https://github.com/wrf-model/WRF) take hours and a machine of their own. This folder sets
such a machine up. Curio sends it the runs of a **WRF Settings** node, you start each of them, and the finished hours go
back to Curio while the model goes on.

Curio can only ask. It never starts, stops or changes a run: that is your command `wrf`, on the machine itself.

## What it needs

| | |
|---|---|
| Machine | Linux on x86-64, with 8 processors or more. The model takes up to 10 |
| Memory | 11 GB free: 9 for the model and 2 for the part that answers Curio |
| Disk | 29 GB for the land data, then about 25 GB for a run of 48 hours and 10 GB for its forecast. It takes new runs while 80 GB are free |
| Docker | 28 or newer with its compose plugin, as a user who may run `docker`. No administrator is needed |
| Network | Curio reaches one port of the machine, and the machine reaches GitHub, PyPI and NOAA's public archive |

## Setting it up

All of it happens on the machine, as yourself, from a checkout of Curio.

```bash
docker/wrf-server/up.sh --name weather.your-uni.edu --allow 192.0.2.10
```

`--name` is the name that people will type in WRF Settings. `--allow` is the address of Curio's own server, or several with
a comma between them: nobody else gets an answer. The first start builds the images in about half an hour.

```bash
docker/wrf-server/get_data.sh
```

This brings the land data that every run needs. The server downloads the forecasts itself.

```bash
docker/wrf-server/wrf key curio.your-uni.edu
```

This prints a section for that Curio's servers' file (`--run-servers-file`, in
[Deployment](../../docs/DEPLOYMENT.md)), with a key of its own and the server's certificate. Whoever has the key can ask, so
treat the section as a password. To cut a Curio off, delete its line in `~/wrf/secrets/keys`.

## The runs

Put the folder on your path, or call the command as `docker/wrf-server/wrf`.

```
$ wrf
 no   run    from   asked by                    hours      state
 12   root          ana, curio.your-uni.edu      0 of 48   on hold
 13   wsm6   root   ana, curio.your-uni.edu      0 of 48   on hold

435 GB are free.

$ wrf start 12 13
 12   root   starts now
 13   wsm6   starts after 12, and takes its weather data
```

| Command | What it does |
|---|---|
| `wrf` | Lists what waits, what goes and the last 20 that ended, with the free disk and the addresses that were turned away |
| `wrf start 12 13` | Starts runs, in this order. One goes at a time. The same command starts a run again that failed, was stopped or was lost |
| `wrf stop 12` | Stops a run. Its finished hours stay |
| `wrf show 12` | Says what a run is, and what it needs on disk |
| `wrf log 12` | Shows the last lines of its log |
| `wrf drop 12` | Takes a run on hold away |
| `wrf drop --of ana` | Takes away all that one person has on hold |
| `wrf key curio.your-uni.edu` | Prints the section for that Curio's servers' file |

- **Same settings, same run.** A run is known by what it computes, whatever its name and whoever asks. Two Curios share it.
- **A run on hold goes** when nobody asks for it any more, as when somebody changes its line, and after 30 days.
- **The number of a run** is never given to another.

## How much it takes

- 20 runs on hold of one person, and 200 in all. 40 runs in one document.
- 3 million points times levels over the domains of a run.
- Boundary data of GFS, from 2021-01-01 to the newest forecast, which is there 8 hours after it begins.
- No setting of WRF's section `time_control`, and none whose value is a text: these name files.
- Two days for one run.

## What it keeps

Everything is in `~/wrf`, or in the folder that `WRF_PLACE` names, and every file is yours.

| Folder | What is in it | How long |
|---|---|---|
| `results/` | The small files that go to Curio, one for each hour and domain | For good |
| `runs/shared/` | A folder for each run: its settings, its log and the model's own files | The model's files go 7 days after the run ends, or sooner when less than 60 GB are free |
| `gfs/` | Forecasts | 2 days after the last run that needs them |
| `land/` | The land data | For good |
| `state/` | The list of the runs, and who asked for them | For good |
| `secrets/` | The key of each Curio, and the server's certificate with its private key | For good. Nobody else may read it |

When less than 30 GB are free all the same, the run that goes is stopped.

Back up `results/`, `state/` and `secrets/`. Without `secrets/`, each Curio needs its section anew.

## An update

```bash
git pull
docker/wrf-server/up.sh
```

It keeps the settings of the first start. `up.sh --allow` or `--port` with another value changes one. When an update starts
the queue anew, `up.sh` refuses it while a run goes. Runs on hold stay on hold, and no finished run is lost.

## When something is wrong

| What you see | What it is |
|---|---|
| The node in Curio says that the server does not answer, and `wrf` lists an address that was turned away | Curio comes from that address: `up.sh --allow` with it |
| A run is `failed`, and says that the server lost it | The machine or the queue was started anew in the middle of it. `wrf start` starts it again |
| `wrf` says that the queue does not answer | `docker logs wrf-queue` has its reasons, and `up.sh` starts it again |
| A run ends with `failed with code 137` | The model asked for more than 9 GB of memory |

`docker logs wrf-service` tells what is asked, and what went wrong.

## Taking it away

```bash
docker rm -f wrf-queue wrf-service
docker network rm wrf-server_inside wrf-server_default
docker image rm wrf-queue wrf-service
rm -rf ~/wrf
```

## How it is built

Two containers, which share folders and no network:

- **`wrf-queue`** holds WRF 4.8.1, WPS 4.7.0 and [Slurm](https://slurm.schedmd.com), a queue. It reaches nothing outside,
  nor the machine itself. Its door, `queue/door.py`, takes three requests from the other container: hand a run over on hold,
  tell the states, stop a run. It always hands over its own `queue/job.sh`, and never a program from a run's folder.
- **`wrf-service`** answers Curio. It takes the settings of a run as a document, checks it with its own copy of
  [Weather Simulations](../../packages/curio.weather-simulations@1/README.md), and writes the files of the run itself. It runs
  no model, and cannot start one.

| File | What it does |
|---|---|
| `service/server.py` | The port, the keys, the two requests of Curio, and the socket of the command `wrf` |
| `service/document.py` | The check of a document, in a process that is ended after 10 seconds, and the id of each run |
| `service/store.py` | The runs, who points at them, and their files, in SQLite |
| `service/work.py` | The queue, the finished hours, the forecasts and the disk, in rounds |
| `service/hour.py` | One hour of the model's output as a small GeoTIFF |

The tests are in `tests/`, and the workflow **WRF server** runs them on GitHub. Started by hand, it also builds WRF and runs
three hours of weather from the request to the small files.
