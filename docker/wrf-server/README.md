# A WRF server for Curio

A run of the weather model [WRF](https://github.com/wrf-model/WRF) takes hours and a machine of its own. This folder turns
a machine of yours into a server for such runs:

1. Somebody sets runs up in Curio, in a **WRF Settings** node, and types the name of your machine into its field **Server**.
2. Curio sends your machine the settings of each new run. The run waits there, on hold.
3. You start it, with one command on the machine.
4. Each finished hour goes back to Curio as a small file, also while the model goes on.

Curio can only ask. It never starts, stops or changes a run.

## What you need

| | |
|---|---|
| A machine | Linux on x86-64, with 8 processors or more. The model takes up to 10 |
| Memory | 11 GB that nothing else needs: 9 for the model, and 2 for the part that answers Curio |
| Disk | 120 GB free to begin with. The land data is 29 GB. A run of 48 hours on three domains takes about 25 GB for as long as it is kept, and its forecast 10 GB |
| Docker | 28 or newer, with its compose plugin, and a user who may run `docker`. Nothing here needs an administrator |
| Network | Curio's server reaches one port of the machine, 8443 unless you choose another. The machine reaches GitHub, PyPI, UCAR and NOAA's public archive |

Everything happens on that machine, as yourself, from a checkout of Curio:

```bash
git clone https://github.com/urban-toolkit/curio.git
cd curio
```

## Set it up

**1. Start the server.** Give it the name that people will type, and the address of Curio's server, the only one that gets an
answer. Several addresses have a comma between them.

```bash
docker/wrf-server/up.sh --name weather.your-uni.edu --allow 192.0.2.10
```

When you do not know that address, give any for now. Once Curio has asked, `docker/wrf-server/wrf` shows the one that was
turned away, and `up.sh --allow` takes it.

The first start compiles WRF, which takes 15 to 30 minutes. It ends with "The server is up". Everything that the server keeps
is in `~/wrf` from then on. Another folder goes before the command, as `WRF_PLACE=/data/wrf docker/wrf-server/up.sh`, and
before each of those below.

**2. Get the land data,** which every run needs: a download of 2.8 GB. What is in `~/wrf/land` already is not downloaded again.

```bash
docker/wrf-server/get_data.sh
```

The server downloads the forecasts by itself, from [NOAA's public archive of GFS](https://registry.opendata.aws/noaa-gfs-bdp-pds/).

**3. Give Curio its key.** Each Curio gets a key of its own, under the name of its host:

```bash
docker/wrf-server/wrf key curio.your-uni.edu
```

This prints a section for the file of servers that Curio is started with (`--run-servers-file`, see
[Deployment](../../docs/DEPLOYMENT.md)):

```ini
[weather.your-uni.edu]
port=8443
key=<64 letters and digits>
certificate=<the certificate of your server>
```

Whoever has the key can ask your server, so send it as you would send a password. The same command prints it again.

**4. Try it.** In Curio, type `weather.your-uni.edu` into the field **Server** of a **WRF Settings** node, connect a
**WRF Runs** node below it, and press **Run All**. Its runs are then on the list that `wrf` prints.

## Day by day

The command is `docker/wrf-server/wrf`. A link to it in a folder of your path makes it `wrf` everywhere, such as
`ln -s "$PWD/docker/wrf-server/wrf" ~/.local/bin/wrf`.

```
$ wrf
 no   run    from   asked by                   hours      state
 12   root          ana, curio.your-uni.edu     0 of 48   on hold
 13   wsm6   root   ana, curio.your-uni.edu     0 of 48   on hold

435 GB are free.

$ wrf start 12 13
 12   root   starts now
 13   wsm6   starts after 12, and takes its weather data
```

| Command | What it does |
|---|---|
| `wrf` | Lists what waits, what goes and the last 20 that ended, with the free disk and the addresses that were turned away |
| `wrf start 12 13` | Starts runs, in this order. One goes at a time. It also starts a run again that failed, was stopped or was lost |
| `wrf stop 12` | Stops a run. Its finished hours stay |
| `wrf show 12` | Says what a run is, and what it needs on disk |
| `wrf log 12` | Shows the last lines of its log |
| `wrf drop 12` | Takes a run on hold away. One that has hours of an earlier start keeps them, and counts as stopped |
| `wrf drop --of ana` | Takes away all that one person has on hold |
| `wrf key curio.your-uni.edu` | Prints the section for a Curio, and makes its key the first time |

- **Same settings, same run.** A run is known by what it computes, whatever its name and whoever asks. Two Curios share it,
  and it is computed once.
- **A run on hold goes by itself** when nobody asks for it any more, as when somebody changes its line, and after 30 days.
- **A run's number** is never given to another run.

**To cut a Curio off,** delete its line in `~/wrf/secrets/keys`. The others keep their keys.

**To let another address ask,** run `up.sh --allow` with all the addresses. `wrf` lists those that were turned away.

## Update it

```bash
git pull
docker/wrf-server/up.sh
```

It remembers the name, the addresses and the port. Runs on hold stay on hold, and no finished run is lost. When an update has
to start the queue anew, `up.sh` refuses while a run goes, and says so.

## Take it down

```bash
docker stop wrf-queue wrf-service     # for a while. up.sh starts them again. A run that goes is lost
```

```bash
docker rm -f wrf-queue wrf-service    # for good, with everything that it computed
docker network rm wrf-server_inside wrf-server_default
docker image rm wrf-queue wrf-service
rm -rf ~/wrf
```

## What it takes, and what it refuses

- In one document 40 runs, and 2 GB of small files. Of one person 20 runs on hold, and 200 of all.
- 2.3 million points times levels over the domains of a run, which is what 9 GB of memory hold with any of the schemes.
- GFS as boundary data, for runs that begin from 2021-01-01 on. The newest forecast is there 8 hours after it begins.
- No setting of WRF's section `time_control`, and no setting whose value is a text. Those name files.
- No new run while less than 80 GB of the disk are free, and no start that would leave less than 30 GB.
- Two days for one run.

## What it keeps

| In `~/wrf` | What it is | How long |
|---|---|---|
| `results/` | The small files that go to Curio, one for each hour and domain | For good |
| `runs/shared/` | A folder for each run, with its settings, its log and the model's own files | The model's files go 7 days after the run ends, or sooner when less than 60 GB are free, and 30 GB when its hours could not be read |
| `gfs/` | Forecasts, in a folder for each day | 2 days after the last run that needed one. One that you put there yourself stays until a run has used it |
| `land/` | The land data | For good |
| `state/` | The list of the runs, and who asked for them | For good |
| `secrets/` | The key of each Curio, and the server's certificate with its private key. Nobody else may read them | For good |
| `settings` | The name, the addresses and the port | For good |

Every file is yours. Back up `results/`, `state/` and `secrets/`: without `secrets/`, each Curio needs its section anew. The
server touches nothing else that is in the folder. When less than 30 GB are free all the same, it stops the run that goes.

## When something is wrong

| What you see | What it is |
|---|---|
| In Curio the server does not answer, and `wrf` lists an address that was turned away | Curio comes from that address: give it to `up.sh --allow` |
| A run is `failed`, and says that the server lost it | The machine or the queue was started anew in the middle of it. `wrf start` starts it again |
| A run is `failed`, and says that it ran out of memory | The model asked for more than 9 GB. Nothing is wrong with its settings but their size |
| A run is `failed`, and its log speaks of `cfl` | The model became unstable. A shorter `time_step` in the run's settings helps |
| A run is `failed`, and says that an hour could not be read | The disk was full, or the server had too little memory. `wrf start` reads the hours again, and nothing is computed anew |
| `wrf` says that the queue does not answer | When Slurm ends it comes back within seconds, and a run goes on meanwhile. When it stays silent, `docker logs wrf-queue` has the reason, and `up.sh` starts the queue anew. A run that goes is then lost |

`docker logs wrf-service` tells what was asked, and what went wrong.

## How it is built

Two containers, which share folders and no network:

- **`wrf-queue`** holds WRF 4.8.1, WPS 4.7.0 and [Slurm](https://slurm.schedmd.com), a queue. It reaches nothing outside,
  nor the machine itself, and `up.sh` tries that at each start. Its door, `queue/door.py`, takes three requests from the other
  container: hand a run over on hold, tell the states, and stop a run. It always hands over the image's own `queue/job.sh`,
  and never a program from the folder of a run.
- **`wrf-service`** answers Curio. It takes the settings of runs as a document, checks it with its own copy of
  [Weather Simulations](../../packages/curio.weather-simulations@1/README.md), and writes the files of each run itself. It
  runs no model, and cannot start one.

| File | What it does |
|---|---|
| `service/server.py` | The port, the keys, the two requests of Curio, and the requests of the command `wrf` |
| `service/document.py` | The check of a document, in a process that is ended after 10 seconds, and the id of each run |
| `service/store.py` | The runs, who points at them, and their files, in SQLite |
| `service/work.py` | The queue, the finished hours, the forecasts and the disk, in rounds |
| `service/hour.py` | One hour of the model's output as a small GeoTIFF |

The tests are in `tests/`. The workflow **WRF server** runs them on GitHub. Started by hand, it also builds WRF and runs three
hours of weather, from the request to the small files.
