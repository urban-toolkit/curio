# Data Catalog

The Data Catalog is where Curio's **datasets** live: files shipped with your deployment, files you import from your machine, and the outputs your own dataflows compute.

Curio has seven catalogs: the [Node Catalog](NODE-CATALOG.md) holds the nodes you drop on the canvas, the Data Catalog the datasets they read, the [Model Catalog](MODEL-CATALOG.md) the models they run, the [Agent Catalog](AGENT-CATALOG.md) the assistants you attach to them, the [Skill Catalog](SKILL-CATALOG.md) the skills those assistants read, the [Discovery Catalog](DISCOVERY-CATALOG.md) the portals, storage, services and models you take datasets and models from, and the [Scenario Catalog](SCENARIO-CATALOG.md) the scenarios saved in your projects.

This guide is in seven parts, plus operator notes:

- [1. What is the Data Catalog?](#1-what-is-the-data-catalog): datasets, what ships, origins, ids, and the four storage layers.
- [2. Surfaces and workflows](#2-surfaces-and-workflows): the three places you manage datasets, the action matrix, and walkthroughs.
- [3. Using a dataset in a dataflow](#3-using-a-dataset-in-a-dataflow): drag and drop, generated loader code, collections, aerial photos as map tiles, and linkage badges.
- [4. Computed datasets (node outputs)](#4-computed-datasets-node-outputs): Save output, lineage, and bundles.
- [5. Previews, schema, and export](#5-previews-schema-and-export): what each format supports.
- [6. Importing, publishing, and sharing](#6-importing-publishing-and-sharing): supported formats, OSM PBF and GeoPackage, NetCDF groups, publish, unpublish, and delete.
- [7. The manifest](#7-the-manifest): the fields a dataset declares.
- [Operator notes](#operator-notes): relocating the catalog, and what needs no care.

---

## 1. What is the Data Catalog?

### Concept

A **dataset** in Curio is a small self-contained folder, shaped like a node package, identified by a reverse-domain id and a major version:

```
<datasetId>@<major>     e.g.   data.utk.chicago-boundary@1
                               computed.a1b2c3.node-7@1
                               imported.xf3c91a08b2d4@1
```

The folder holds a `manifest.json` (the contract) and the data itself under `data/`:

```
data.utk.chicago-boundary@1/
  manifest.json
  data/chicago.geojson
```

### What ships with Curio

Seventy-three datasets ship in the shared catalog at `<repo_root>/datasets/`: six under `data.utk.*` (the Chicago boundary and community areas, an ACS profile, and the three Milan heat-exposure inputs), five under `data.cityofchicago.*` (green roofs, neighborhoods, 2010 energy usage, and the speed-camera and red-light violation tables), one under `data.projectsidewalk.*` (Chicago accessibility labels), one under `data.cookcounty.*` (Cook County's aerial photo of 2025, added from the Discovery Catalog's **Cook County Aerial Imagery 2025** source: one row that names the photo and holds none of its map tiles, which the Tile2Net examples of Chicago's South Loop and West Loop read), the Mapillary sample example 10 reads (`data.curio.mapillary-sample`), the downtown Chicago layers the chicago-loop-layers test dataflow edits (`data.curio.chicago-loop-layers`), what is seen from 22,701 places of Lower Manhattan, class by class (`data.curio.lower-manhattan-views`, which the views-of-a-city test dataflow made from OpenStreetMap, under ODbL, and the view field example learns from), six under `data.nyc.*` (NYC's buildings, Block 1259, the site and the streets around 1550 Bedford Avenue in Crown Heights, from NYC Open Data and MapPLUTO, which the crown-heights-1550-bedford-shadow test dataflow reads; the lots of Downtown Brooklyn and Brooklyn Heights and the land use of the city's 195 neighborhoods, both from MapPLUTO year by year, 2011 to 2025, which the Downtown Brooklyn lots example reads; and 144,897 trips of the city's yellow taxis in January 2013, a random 1% of them, which the TaxiVis example reads; and Manhattan's neighborhoods with what is in them, from NYC Open Data and the MTA, and its streets with the sky over them, measured on OpenStreetMap under ODbL, which the Manhattan towers example reads), one under `data.taxivis.*` (the 132 neighborhoods of New York that came with TaxiVis, which the same example reads), eight under `data.curio.storage-*` (the tables and collections the storage examples read, added from the Discovery Catalog's **Example storage** source), nine under `data.curio.example-*` (the example tables the scenario comparison charts test dataflow charts, each a different way, published by Curio under MIT), one under `data.cdc.*` and one under `data.usgs.*` (CDC/ATSDR's Social Vulnerability Index for the census tracts under SCOUT's Quad Cities flood grid, added from the Discovery Catalog's ArcGIS Hub Open Data source, and USGS's rivers, lakes and reservoirs on that grid, both in the public domain, which the quad-cities-flood-vulnerability test dataflow reads with SCOUT's flood rasters), three under `data.sideseeing.*` (one walk along the sidewalks of Chicago's West Loop, added from the Discovery Catalog's **SideSeeing street captures** source and published by SideSeeing: its video and its GPS track, its `gps.csv`, each a collection of one file that stays in the SideSeeing bucket on data.urbantk.org; and the West Loop's street corners, where two named streets meet, from the OpenStreetMap extract the SideSeeing examples map, under ODbL, where the SideSeeing frames example cuts its walk), six under `data.sage.*` (three IDOT rail crossing cameras, each with a month of YOLO records and a day of snapshots, collections that stay in a SAGE bucket, which the SAGE-IDOT example reads), two under `data.cities-in-motion.*` (the Cities in Motion workshop team's camera control points and zones, and its YOLO26n boxes on the snapshots, which the SAGE-IDOT example reads too), two under `data.urban-pulse.*` (the places and times of the photos on Flickr that the paper Urban Pulse studies in New York and in San Francisco, each a bundle of the photos, the area they cover and its known places, which the Urban Pulse example reads), four under `data.x-weather.*` (the 160 runs of a weather model that x-weather published for the storm of January 2011 in the mountains of Rio de Janeiro: their rain and their K-index, each a raster with a band for each run and time that holds scaled whole numbers, with the table of the runs and the table of the two variables, which the example of the Ensembles package's [README](../packages/curio.ensembles@1/README.md#an-example) reads), one under `data.ibge.*` (the 92 municipalities of the state of Rio de Janeiro, from IBGE), and thirteen under `data.scout.*`. Seven are `data.scout.flood-*`: SCOUT's Quad Cities flood rasters, whole, the nature-based solution classes and each period's flood depth with and without them, which the quad-cities-flood-vulnerability test dataflow reads. One is SCOUT's Loop buildings (`data.scout.loop-buildings`), which the chicago-loop-shadow-towers test dataflow and example 24 read. Five are the weather the `model.scout.weather-gnn@1` package reads: SCOUT's WRF forecast over Chicago, a NetCDF group of five variables (`data.scout.wrf-*`); the package and its weather graph network are in the [Model Catalog](MODEL-CATALOG.md). SCOUT (urban-toolkit/scout) publishes them, and they are used with the permission of SCOUT's authors.

### Origins

Every dataset carries an `origin`, which the browse filters and provenance chips key on:

| Origin | Meaning |
|---|---|
| `hub` | Published into the shared catalog and browsable by every user on this install. |
| `imported` | A file you uploaded from your machine, or a dataset downloaded or added from the [Discovery Catalog](DISCOVERY-CATALOG.md). |
| `computed` | The output of a node in one of your dataflows, saved when it ran. |

A shared catalog dataset you add to a dataflow is copied into your store under its own id, and the copy reads as `imported`. The copy belongs to the shared catalog, whatever its id: your own datasets are kept in folders that start with `imported.` (uploads and downloads) or `computed.` (node outputs), any other folder in your store holds a copy from the shared catalog, and **Delete** is never offered on one.

The UI groups `hub` and `imported` under one **Imported** label, leaving **Computed** as the distinction to filter on.

### Dataset ids

Ids are 2 to 6 dot-separated lowercase segments (`[a-z][a-z0-9-]*`, at most 63 characters each), with a major version between `0` and `9999`. Curio mints the id for everything except the shipped datasets:

| Kind | Id form | Note |
|---|---|---|
| Shipped | `data.utk.chicago-boundary` | Written by hand in the manifest. |
| Imported | `imported.x<uuid12>` | New for every import: uploading the same bytes twice creates **two** datasets. |
| Computed | `computed.<dataflowId>.<nodeId>` | One per node per dataflow, so the same node id in two dataflows never collides. |
| OSM group | `osm.x<uuid8>` | The parent of the layers of one `.pbf` import or one OpenStreetMap download. |
| NetCDF group | `netcdf.<name>` | The parent of NetCDF variables stored a file each, named by their manifests' `groupId`. |

### Storage layers

Dataset state lives in four places. Knowing which one an action writes is the key to predicting what happens after **Add to project**, **Add to all projects**, **Remove from project**, or **Delete**:

| Layer | On disk | Written by |
|---|---|---|
| **Shared catalog**, what every user browses | `<repo_root>/datasets/<datasetId>@<major>/`, or `$CURIO_CATALOG_ROOT` when set | **Publish** adds a dataset; **Unpublish** removes it. Read-only otherwise. |
| **Per-user dataset store**, the bytes you can read | `<CURIO_LAUNCH_CWD>/.curio/users/<user-key>/datasets/<datasetId>@<major>/` | **Import**, a Discovery Catalog download, **Add to project** (which copies a shared dataset in), and saved node outputs. **Delete** removes a dataset permanently, and so does removing your own upload from the last dataflow that uses it. |
| **Per-user defaults**, what new projects start with | `.curio/users/<user-key>/default-datasets.json` | **Add to all projects** adds an entry; **Remove from all projects** drops it. |
| **Per-dataflow refs**, what one dataflow declares it needs | `dataflow.datasets` in the project's `spec.trill.json` | **Add to project** and **Remove from project** in the drawer. **Add to all projects** and **Remove from all projects** change every project. The shipped examples carry theirs already. |

> [!NOTE]
> The example projects declare the datasets they need, and Curio copies those into your store the first time you open one.

**Computed datasets belong to your account, not to a project.** Running a node saves its output into your store and writes *no* `dataflow.datasets` ref. It appears in the catalog at once, but it is only "in" a dataflow once you add it there.

---

## 2. Surfaces and workflows

There are three places you work with datasets, and they are **not** interchangeable:

- **The `/catalog/data` page** is the library view, for your whole account. Reach it from **Data Catalog** in the top bar of `/projects` and every catalog page. You can browse, filter by status, format and origin, preview, import, publish, open a dataset's details, and add a dataset to all your projects. You **cannot add a dataset to just one dataflow from here**: that is the drawer's job.
- **The Data Catalog drawer**, inside the canvas, is the working surface. Open it from the **Data Catalog** button in the top bar, or from the left Tools panel's **Data Catalog** dropdown and **Browse Data Catalog +**. Everything scoped to the open dataflow happens here: adding, removing, importing, and deleting. Its tabs are **Browse all** (the default), **In project**, and **Computed**.
- **The Data palette**, the **Data Catalog** dropdown in the left Tools panel, holds the datasets already added to this dataflow, ready to drag onto the canvas, and under **Saved outputs** the outputs this dataflow's nodes saved. It lists them in the drawer's **Sort: Recent activity** order. It sits below the built-in nodes and the **Node Catalog** dropdown.

The search of the page and of the drawer finds a dataset by the words you type, in any order, with or without accents: each word is in its title, its description, its source, its tags, its file's name or the name of the dataflow that saved it. A plural also finds the singular. A dataset's id, typed whole, finds it. `chicago neighborhood boundaries` finds *Chicago Neighborhoods*, whose description begins *Boundary polygons for Chicago's 98 neighborhoods*.

### Action matrix

| Action | Where | What it changes | What you see |
|---|---|---|---|
| **Add to project** | Drawer | This dataflow's refs, plus your store if the dataset came from the shared catalog | The dataset appears in this dataflow's **Data Catalog** palette, ready to drag. |
| **Add to all projects** | `/catalog/data`, in the right-hand drawer or the right-click menu | Your defaults and every project's refs, plus your store if needed | The dataset is in every dataflow's palette, and new projects start with it. |
| **Remove from all projects** | `/catalog/data`, in the right-hand drawer or the right-click menu | Your defaults and every project's refs | It leaves every dataflow. The dataset stays in your account. |
| **Remove from project** | Drawer | This dataflow's refs; your own upload is deleted too when no other dataflow uses it | It leaves this dataflow's palette. The confirmation says when an upload will be deleted, and its button then reads **Remove and delete**. The confirmation also names every dataflow whose nodes load the dataset in their code alone, this one included: that code stays as it is. |
| **Import dataset** | Drawer footer, or the `/catalog/data` header | Your store | The file is registered in your catalog. It is **not** added to the open dataflow; add it afterwards. |
| **Publish** | `/catalog/data`, in the right-hand drawer | The shared catalog | Every user on this install can browse the dataset. |
| **Unpublish** | `/catalog/data`, in the right-hand drawer | The shared catalog | The listing goes away. Copies already added to dataflows are untouched. |
| **Delete** | Drawer, on computed datasets and your own imports | Your store, refs in every project, and a computed dataset's node result | The dataset is **permanently** removed from your account, and every dataflow's reference to it is stripped. The node that saved it opens with no result until it runs again. |

### Workflows

**I want to use a catalog dataset in my dataflow.** Open the dataflow, then click **Data Catalog** in the top bar. Find the dataset and click **Add to project**. It now appears in the left Tools panel's **Data Catalog** dropdown. Drag it onto the canvas to get a Data Loading node that loads it ([part 3](#3-using-a-dataset-in-a-dataflow)).

**I want to use a file from my computer.** Drop the file on the canvas or on a Data Loading node, or click a Data Loading node's **Choose file** and pick it (`.csv`, `.geojson`, `.json`, `.parquet`, `.tif`, `.tiff`, `.onnx`, `.nc`, `.pbf`, `.gpkg`, or a `.zip` holding one shapefile or a bundle Curio exported). Curio imports it into your account, adds it to the open dataflow and loads it. **Import dataset** in the drawer's footer only registers a file in your account: click **Add to project** on it to add it to the open dataflow.

**I want a dataset from an open data portal.** Download it from the [Discovery Catalog](DISCOVERY-CATALOG.md). It lands here as an imported dataset.

**I want a dataset in all my projects, present and future.** On `/catalog/data`, click the dataset's card and then **Add to all projects** in the drawer. It is added to every dataflow you have, and every project you create from then on starts with it. **Remove from all projects** undoes it and keeps the dataset.

**I want to reuse a node's output somewhere else.** Turn on **Save output** in the node's menu (the **...** in its header) and run it: the output is saved as a computed dataset. It is listed under **Saved outputs** in the left Tools panel's **Data Catalog** dropdown, ready to drag. To add it to this dataflow or another one, open the drawer's **Computed** tab and click **Add to project** on it.

**I want to remove a dataset from one dataflow but keep it.** Use **Remove from project** in the drawer. Only the dataflow's ref goes, with one exception: your own upload is deleted when no other dataflow uses it, and the confirmation says so before anything is deleted.

**I edit someone else's dataflow and want to add data of mine.** On a dataflow whose owner invited you to edit it ([Collaboration](COLLABORATION.md#who-edits-owner-editors-and-watchers)), your data reaches the dataflow through the owner's review. A file you drop on the canvas or on a node goes into your own Data Catalog, and that drop, **Add to project**, and a card of your Data Catalog dragged onto the canvas or a node each ask the owner to add the dataset. The node it made reads **WAITING** on its dataset pill until the owner reviews it. The owner's drawer lists your request under **Waiting for review**, with your name: **Apply** copies the dataset into the owner's Data Catalog and adds it to the dataflow, and **Dismiss** leaves nothing behind. Only the owner applies or dismisses it. A dataset of the shared catalog dragged onto the canvas asks nothing, since every account reads it. A collection of yours asks as a dataset does, and the owner's **Apply** copies with it the files of a bucket or a service your Data Catalog holds. Your **Remove from project** takes a dataset out of the dataflow and deletes nothing from the owner's Data Catalog or yours.

**An agent builds a loader on a dataset the dataflow does not hold.** A loader an agent writes, with **Build & validate plan**, a row's **Solve**, the plan line's **Solve**, **Solve this node** or in the chat of its Node Builder, adds each dataset Curio ships that its code reads to the dataflow, as **Add to project** does. A dataset of your own Data Catalog joins only when you add it yourself. While the dataflow has editors, an agent's run of any node reads only the datasets you added to the dataflow yourself and those Curio ships: a node whose code, or the code of a node it reads from, reads another dataset of yours is not run, and you are asked to add it, from the requests in the Data Catalog's drawer, as an editor's request asks you; once you apply it, the plan's **Resume**, the row's **Solve** or **Solve this node** builds the node. With no editors, nothing is asked: your runs read your own Data Catalog, and once you take off the last editor, what your builds asked you for leaves your review. On a dataflow you edit for its owner, a node whose code reads a dataset of your own Data Catalog is not run and asks the owner for it instead, as your **Add to project** does, and a loader that reads one Curio ships asks her once its code passes; neither is written: the chat you asked from says so, the plan's pause and **Solve this node** say whose review the node waits for, and once the owner applies your request, the node is built the same way. When the owner adds the dataset herself, with **Add to project**, **Add to all projects** or **Apply** on an install card an agent showed her, or a build of hers adds a dataset Curio ships, your request leaves her review and the loader's wait ends; when she dismisses it, the loader stops waiting and says she declined, until you pick another source or change its goal.

**I want a dataset gone for good.** Use **Delete** in the drawer. It removes your stored copy and strips the references from every dataflow that used it, and its confirmation says how many nodes are affected.

**I want other users on this deployment to see my dataset.** On `/catalog/data`, click the dataset's card, then **Publish** in the drawer. It is copied into the shared catalog, and only you, as its publisher, can unpublish it later. Publishing is per deployment: there is no hosted dataset registry.

---

## 3. Using a dataset in a dataflow

Adding a dataset to a dataflow creates nothing on the canvas. You use it by **dragging** it from the **Data Catalog** palette, or from a card in the drawer. A file from your computer, dropped or picked with **Choose file**, is imported and added to the dataflow first, then used the same way:

- **Drop on empty canvas**: Curio creates a **Data Loading** node whose **Data** widget holds the dataset, and says *"Created a Data Loading node for `<title>`."* Its code loads what the widget holds:

  ```python
  data = curio_load_data([!! data !!])
  return data
  ```

  For a GeoTIFF, the call names the window it reads: `curio_load_data([!! data !!], bounds=None)`.
- **Drop onto a Data Loading node**: its **Data** widget takes the dataset, and Curio says *"Applied `<title>` to this node."* So does any node whose code reads a **Dataset** widget ([Widgets](USAGE.md#widgets)). Until you edit the code, it follows the dataset: a GeoTIFF's names its bounds, and a NetCDF file or an ONNX model, which load as a value a node cannot pass on, get `ds = curio_load_data([!! data !!])` (`session` for a model), with no return, for you to finish.
- **Drop onto another node**: the loader code is merged into that node's code under a `# Curio dataset loader: <title>` marker, and Curio says *"Applied `<title>` to this node."* If the node's code ends in a `return`, the loader goes before it and the return is rewritten.

The merged Python is one line, `curio_load_data("<datasetId>")` (`curio_load_data("<datasetId>", bounds=None)` for a GeoTIFF), which reads the dataset the way its format is read:

| Format | What `curio_load_data` returns |
|---|---|
| `csv` | A pandas DataFrame → `df` |
| `geojson`, `shp` | A GeoDataFrame → `gdf`. A Discovery download whose layer is an Autark layer (`buildings`, say) carries it as the frame's `metadata`, so an Autark node draws it as that layer. |
| `parquet` | A GeoDataFrame when the file has geometry, otherwise a DataFrame, with JSON-encoded object columns restored → `df` |
| `json` | The parsed document, compressed or plain → `data` |
| `geotiff` | An open rasterio dataset → `src` |
| `onnx` | An onnxruntime `InferenceSession` on the CPU, on as many threads as `OMP_NUM_THREADS` names, else on one per core → `session`. onnxruntime comes with a model that runs on ONNX, such as DDRNet23-Slim, when it is added. |
| `netcdf` | An xarray `Dataset`, read with netCDF4 → `ds` |
| `bundle` | Every part, in the tuple, list or dict the producing node returned → `bundle`. `part="<file>"` reads one part. |
| OSM, GeoPackage or GTFS group | A `layers` dict, one `curio_load_data` per layer. `curio_load_data("<groupId>")` loads the same dict. |
| NetCDF group | A `layers` dict, one `curio_load_data` per variable. `curio_load_data("<groupId>")` loads the same dict. |
| `collection` | `curio_load_collection("<datasetId>")`: the collection's index, one row per file with a readable `path` → `collection`. For a [photo of tiles](#aerial-photos-as-map-tiles), its one row, for `curio_load_tiles` |

A node's output cannot be a model session or an xarray Dataset, so the loader for an `onnx` or `netcdf` dataset, or a NetCDF group, returns nothing: the node's own code uses `session` or `ds` and returns a table, a raster or a value.

For a GeoTIFF, `bounds=(west, south, east, north)`, in the raster's CRS, reads only a window: the cells whose centres lie inside the bounds, at the raster's own cell size, with every band, its nodata and its number type. The window is a raster of its own, so a raster too large for an Autark map can be read a region at a time:

```python
src = curio_load_data("data.utk.elevation", bounds=(-87.64, 41.87, -87.62, 41.89))
```

Bounds that reach past the raster, or hold no cell's centre, stop the node with a message giving the area the raster covers.

For a dataset of several files, a [bundle](#bundles), `part="<file>"` reads one of them: the file its `bundle.json` lists under that file name or label, read as the whole bundle holds it. With a GeoTIFF part, `bounds` then reads a window of it:

```python
depth = curio_load_data("<datasetId>", part="depth_2050.tif", bounds=(-90.687, 41.416, -90.488, 41.624))
```

A name the bundle does not list stops the node with a message naming the dataset and the files it has.

To read the file another way, for example a CSV with another separator, use `curio_data_path("<datasetId>")`, which gives the file's path: `pd.read_csv(curio_data_path("<datasetId>"), sep=";")`, or `netCDF4.Dataset(curio_data_path("<datasetId>"))` for a NetCDF file.

These calls name the dataset by id instead of a file path, so the code keeps working when the dataflow is shared or moved. [Functions node code calls](../skills/node-functions/SKILL.md) lists each with its arguments. The details' **Use in a node** box shows the `curio_load_data` call, or for a group the lines that load each of its layers, with a copy button.

`curio_data_path` also takes the whole path of a folder or a file outside the Data Catalog, as in `curio_data_path("/data/wrf/records")`, for files that something else writes. The node is out of date once one of them changed: see [A folder that something else writes](USAGE.md#a-folder-that-something-else-writes).

**Clicking** a palette row, rather than dragging it, highlights every node on the canvas that uses that dataset. If none does, a message says so.

A node tied to a dataset shows a pill on its title bar: **DATASET** when it reads one dropped on the canvas or onto the node, **OUTPUT** when it produced one. Clicking a pill marks the dataset's row in the palette and selects every node tied to it, and the canvas stays where it is. Palette rows and drawer cards carry a **connection badge** such as `1↑ 2↓`: one upstream producer and two downstream consumers.

### What a loader loads

A node that loads data has a small badge on its icon for the type of its data, such as GeoJSON, CSV, Raster or Collection. [Zoomed out](USAGE.md#zoomed-out), it says the type in words, then what it reads and where that is:

| Source | Shown as |
|---|---|
| **Data Catalog** | The title of the dataset in its **Data** box, or the one its code loads. |
| **File** | The file's name. |
| **API** | The host alone, such as `data.cityofchicago.org`: the path, the query and any key are never shown. |
| **Defined in code** | A table written out in the code, such as `pd.DataFrame({...})`. |
| **Custom loader** | Code Curio cannot read a source from. |

The type is the dataset's format in the catalog, else what the code reads, by a reader such as `read_csv` or a file's extension, else the type of the node's last result, else the one type its template gives. Curio never runs a node to find it, so a loader whose code says nothing shows its type once it has run.

### Collections

A **collection** is a dataset made of many files that stay where they are: a folder of orthoimagery, video frames, photos and videos, audio recordings, or files of any type, added from a storage source in the [Discovery Catalog](DISCOVERY-CATALOG.md). Its data file is an index with one row per file. `curio_load_collection("<datasetId>")` returns those rows with a way to reach each file:

| Column | Holds |
|---|---|
| `file_id`, `relpath`, `name`, `ext`, `bytes` | Which file the row is. |
| `kind` | `image`, `frame`, `video`, `audio`, `raster`, or `file` for a `files` resource's file of any type. |
| The path fields | One column per field of the source's path template, such as `year`, `sensor` or `sequence`. |
| `path` | Where this execution can open the file: in its folder, or in its bucket's mount where the deployment mounts buckets. For a bucket the deployment does not mount, it is empty until **Cache files** has run. |
| `thumbnail`, `image_url`, `audio_url` | Addresses **Simple View** draws and plays. |
| Images and frames | `width`, `height`, `taken_at`, and `gps_lat` and `gps_lon` when the file carries them. Frames also have `sequence`, `frame` and `t_s`: `frame` over the resource's `fps`, empty when it declares none. Frames come in sequence and frame order. |
| Videos | `duration_s`, `fps`, `codec`, `width`, `height`; from a bucket the deployment mounts, when it is added, and from another, once **Cache files** has copied the file. |
| Audio | `recorded_at`, `duration_s`, `sample_rate`, `channels`, `codec`; from a bucket the deployment mounts, when it is added, and from another, once **Cache files** has copied the file. |
| Rasters | `crs`, `transform`, `res`, `width`, `height`, `bands`, `dtype`, `nodata`, and the footprint as geometry. |
| Files | Nothing read from the file, and no `thumbnail`, `image_url` or `audio_url`: node code opens it from `path`, as `json.load(open(row["path"]))` for a JSON file. |
| `probe_error` | Why a file could not be read, on a row that is kept anyway. |

Rows with a position, and rasters, come back as a GeoDataFrame, so a map node draws them. **Simple View** shows the rows as cards, a page at a time; a video or a recording has a **Play** button in its card, and so has a video or a recording a node made from any of a collection's files ([`curio_derived_file`](../skills/node-functions/SKILL.md)). The `curio.media` package adds **Sample Video Frames**, **Split Audio**, **Split Video**, **Mosaic Rasters** and **Mosaic Map**, which take these rows: see its [README](../packages/curio.media@1/README.md).

A collection's details have a **Collection** section: its kind, **Indexed from** its source and resource, how many files of each kind it holds, their total size, what its **Path fields** cover, the **Coverage** of its footprints or positions, its rasters' **Raster CRS**, and, for frames and audio, its sequences or total duration. A bucket's collection says how many of its files are **On this machine**, and offers **Cache files**. One cache of a collection runs at a time: while it runs, its details show its progress, also after a reload, and offer no second one. On a deployment that mounts buckets, a bucket's collection says *Read in place from `<host>`* instead, with no **Cache files**, or, when its bucket cannot be read, why.

### Aerial photos as map tiles

A **photo of tiles** is an aerial photo added from the [Discovery Catalog](DISCOVERY-CATALOG.md#aerial-photos-as-map-tiles), a dataset of format **Endpoint**. It has one row, with the outline of the place it covers. An **Autark** node wired from its **Data Loading** node draws it, and streams the tiles in view straight from the photo's service ([Map tiles from an endpoint](USAGE.md#map-tiles-from-an-endpoint)). A node's code names the map tiles it reads of the photo with `curio_load_tiles`, and Curio downloads them before the node runs. A **Python Computation** node wired from the **Data Loading** node of Cook County's photo reads a block of downtown Chicago:

```python
from PIL import Image, ImageStat

tiles = curio_load_tiles(input_0, bounds=(-87.6269, 41.8758, -87.6243, 41.8777)).dropna(subset=["path"])
tiles["brightness"] = [ImageStat.Stat(Image.open(path).convert("L")).mean[0] for path in tiles["path"]]
return tiles
```

The photo is an input of the node, or `curio_load_collection("<datasetId>")`. `bounds` is a box: its west, south, east and north in degrees. In its place, `tiles` takes a list of tile ids, each a zoom, a column and a row, such as `tiles=["19/134528/194864"]`, or the tiles you [select on a map](USAGE.md#select-tiles-on-a-map), `tiles=[!! selection tiles !!]`. `zoom` names another zoom than the one the photo's details say nodes read: one lower covers the same box with about a quarter as many tiles, whose pixels are twice as wide. Write each argument in the call, or as a name given its value once on a line above, since Curio reads it before the node runs. [Functions node code calls](../skills/node-functions/SKILL.md) lists every argument.

The call returns a GeoDataFrame in longitude and latitude with one row per tile, from the north and, in each line of tiles, from the west:

| Column | Holds |
|---|---|
| `tile_id`, `tile_x`, `tile_y`, `zoom` | Which tile the row is: its id, column, row and zoom. |
| `geometry` | The tile's outline. |
| `path` | Where this node opens the tile's picture, a JPEG or a PNG. Empty where the service has no picture. |
| `thumbnail`, `image_url` | Addresses **Simple View** draws. |
| `dataset_id`, `file_id`, `kind`, `ext` | The photo's dataset, the tile's id as a file, `image`, and `jpg` or `png`. |

A tile's `path` is for the node that asked for it: a node wired after that one opens no picture from its rows, and calls `curio_load_tiles` itself on the photo. **Simple View** still shows the pictures.

A photo's details have an **Endpoint** section: the source it is **From**, how many of its tiles are on the Curio machine (**Tiles downloaded**), its **Zooms**, **Tile size** and **CRS**, and its **Coverage**. Under it, **Address for maps** is the address a map asks the photo's service at: **Copy** it to draw the photo on a map of your own.

---

## 4. Computed datasets (node outputs)

### Save output

A runnable node that produces a dataset has **Save output** in its menu, which the **...** in its header opens. It is **off by default**, so saving is chosen per node. When it is on, running the node saves its output into your store as `computed.<dataflowId>.<nodeId>@1`, titled with the name in the node's header: the name you gave the node, or else its kind, such as **Python Computation**.

Under its title the catalog says which of your dataflows the output comes from: **From** and the name that dataflow has now, or, once you delete it, the name it had, with **(deleted)**. Two outputs that would still read the same show the day and time each was saved. Other accounts read no such line on a dataset you publish, though its details' **Lineage** tab names the dataflow.

A copy of a dataflow comes with its data, in your own account: **Duplicate** on one of your dataflows, **Copy to my account** on one that ships with Curio, or **File → Save dataflow** on one someone shared with you. It brings each dataset the dataflow lists, a collection with the files already downloaded for it, every node's last result with the pictures and videos it names, and the saved outputs, as the copy's own. They stay when the original's are deleted. A dataset that a node names in its code and the dataflow does not list does not come. When some of the files do not fit, the copy is made and says which did not come.

A `GeoDataFrame` output is stored as **GeoParquet** and reloads as a `GeoDataFrame`. Its CRS survives, and so does *every* geometry column, not only the active one: a frame with both a `geometry` and a `centroid` column comes back with both still typed as geometry. So a node's map output is a reusable input. (A `GeoDataFrame` with no active geometry column is stored as a plain table; GeoParquet cannot represent one.)

In the catalog's preview of a saved output, a geometry column is shown as WKT (`POINT (0.67 0.33)`), and a duration column in days, hours, minutes and seconds (`25 min 30 s`), with the count it holds on hover. A long text wraps over about three lines, and hovering a cell that ends in `…` shows the rest, as far as the screen holds it.

Every output type a node can declare is saved, not only tables:

| Node output | Saved as |
|---|---|
| DataFrame, GeoDataFrame | `parquet` |
| Raster | `geotiff` |
| A plain Python value: dict, list, string, number, boolean, or `None` | `json` |
| A tuple | `bundle`, one part per item (see [Bundles](#bundles)) |
| A list or dict *containing* DataFrames | `bundle`, one part per element, which loads as that list or dict; a dict keeps its keys as part labels |

A `json` output is stored as plain, uncompressed JSON, readable with `json.load` and exported as is.

These nodes have no toggle, and nothing is saved for them:

- **Visualization sinks** (`curio.builtin/vis-vega`, `curio.builtin/vis-simple`), which pass their input straight through.
- **Dataset-palette nodes**, the loader nodes created by dragging a dataset in.

A node's output appears in the drawer's **Computed** tab as soon as the node runs, and with **Sort: Recent activity** the output computed last comes first. Running the node again rewrites the same dataset and brings it to the top.

### Lineage

Each computed dataset records where it came from: the producing node and its type, the dataflow and its name, and the nodes and datasets feeding the producer. That keeps an account-level dataset connected to its workflow even after you remove it from every dataflow.

The details' **Lineage** tab shows this as **Generated by**, **Inputs (N)**, and **Consumed by (N)**, with a status pill (**Stale**, **Missing**, **Unresolved**) on any reference that needs attention. An input node is named from the open canvas when it is there, and from its recorded type otherwise; a dataset input is labelled by its producing node, with the full id on hover. **Used in projects** lists every project of yours that uses the dataset.

Curio tells *carriers* from *consumers*: the producing node and any node that loads the dataset, Data Loading or a node whose template declares [`loadsDataset`](NODE-CATALOG.md#6-the-manifest), only carry it, so the count of consuming nodes covers the nodes genuinely downstream of them.

### Bundles

> [!NOTE]
> **"Bundle" here means a multi-part dataset. It has nothing to do with the webpack/JS bundles discussed in [EXTENDING.md](EXTENDING.md) and [DEPLOYMENT.md](DEPLOYMENT.md).**

When a node returns several values (a Python tuple, say), there is no single file to store, so Curio saves a dataset with `format: "bundle"`: one dataset folder holding one file per part.

```
computed.<dataflowId>.<nodeId>@1/
  manifest.json          # format: "bundle", dataFile: "data/bundle.json"
  data/bundle.json       # {version, parentArtifactId, container, parts: [...]}
  data/parts/<artifactId>/00_dataframe.parquet, 01_json.json, ...
```

Scalar parts (numbers, strings, booleans) are stored as `{"value": ...}`. `bundle.json` records the producing node's container as `container`: `tuple`, `list`, or `dict`, with each part of a dict under its `key`. The generated loader reads `bundle.json`, rebuilds each part, and returns the parts in that container, a dict with its keys in their order, so a downstream node sees exactly the shape the producing node returned. A `bundle.json` that records no `container` loads as a tuple. A table part keeps its `metadata`, the name and Autark layer type the producing node gave it (`gdf.metadata = {"name": "roads", "layerType": "roads"}`), and `bundle.json` lists them as each part's `layerName` and `layerType`. A single saved table keeps its `metadata` the same way.

A dataset you ship can be a bundle too, when several files are one input: its files side by side in `data/`, under their own names, and `data/bundle.json` listing each as `{"index", "label", "kind", "format", "file"}` (`"file": "data/depth_2050.tif"`). A node reads one file of it with `curio_load_data("<datasetId>", part="<file>")`, or all of them, as a tuple in `index` order, with `curio_load_data("<datasetId>")`. Only a file inside the dataset's folder is a part. Read whole, each table carries its part's `label` in its `metadata` as `partLabel` (`{"partLabel": "Trees (OpenStreetMap)"}`), beside the name and layer type it keeps, and keeps it through the nodes after it; it names no layer.

Previewing a bundle gives you a **tab per part**; a part with no rows is labelled *"Scalar or metadata part"*. The preview shows the rows of a bundle's first 1,000 parts; the tab of a part past them, which a node's output of more parts holds, says *"The preview shows the rows of a bundle's first 1,000 parts."* A bundle exports as one zip (see [Export](#5-previews-schema-and-export)).

---

## 5. Previews, schema, and export

A dataset's details have four tabs: **Overview**, **Schema**, **Table Preview**, and **Lineage**. The preview pages six rows at a time.
A CSV dataset's preview reads the file's first 64 MiB; a page past them says *"This page lies past the first 64 MiB of the file, as far as a preview reads."*, with the pages still under it to go back. A larger file whose row count was not recorded at import, such as a bundle's CSV part, shows its total as *at least* the rows of those 64 MiB.

| Format | Preview |
|---|---|
| `csv`, `json`, `geojson`, `parquet` | Full table preview with inferred schema; GeoJSON also reports geometry type and CRS. |
| `bundle`, OSM group, NetCDF group | One tab per part, layer or variable. |
| `geotiff` | Not previewable: *"Raster preview is not available in the catalog yet. Use the map canvas."* |
| `onnx`, `netcdf` | No row preview: *"An ONNX model has no rows to preview. A node reads it with curio_load_data."*, and the same for *"A NetCDF file"*. Cards and details show the format and the file's size. |
| `shp` | Not previewable. |
| `collection` | The index, one row per file, below a strip of its first files. For a photo of tiles, its one row, below one of its tiles. |

**Export**, in the details, downloads the dataset as a file. A Parquet dataset is exported as **GeoJSON** for geo data or **CSV** for a plain table, matching what the preview showed. Collections, photos of tiles and groups of NetCDF variables cannot be exported.

A bundle, a node's output of several parts and a multi-layer group (OSM, GeoPackage or GTFS) download as one **zip**, named after the dataset (`Chicago Loop Layers.zip`). It holds a file per part, named after the part's label, and a `bundle.json`:

| Part | In the zip |
|---|---|
| Table | CSV |
| Geo table | GeoJSON |
| Raster | GeoTIFF |
| Single value, list or dict | Kept in `bundle.json` as its `value` |

`bundle.json` records `version` (1), the `container` the parts were in (`tuple`, `list` or `dict`; a group is a `dict` of its layers by name), and each part's `index`, its `key` in a dict, its `label`, its `kind`, and its `file` or its `value`. File names are made plain: `Trees (OpenStreetMap)` becomes `Trees_OpenStreetMap.geojson`, two labels that make one name take `_2`, and a label with no letters left takes `part_<n>`. A [Data Export](USAGE.md#inside-a-node) node fed the same parts writes the same zip.

---

## 6. Importing, publishing, and sharing

### Supported formats

| Extension | Stored as |
|---|---|
| `.csv` | `csv` |
| `.geojson` | `geojson` |
| `.json` | `json` |
| `.parquet` | `parquet` |
| `.tif`, `.tiff` | `geotiff` |
| `.onnx` | `onnx` |
| `.nc` | `netcdf` (classic, 64-bit offset, 64-bit data or NetCDF-4) |
| `.pbf`, `.osm.pbf` | **converted** (see below) |
| `.gpkg` | **converted** (see below) |
| `.zip` holding one shapefile | **converted** (see below) |
| `.zip` with `bundle.json` at its top | `bundle` (see below) |

Anything else is rejected with *"Unsupported dataset format"*.

A `.tif` or `.tiff` file that is not a TIFF is refused: *"roads.tif is not a TIFF file, so it cannot be imported as a GeoTIFF."* A GeoTIFF downloaded from the [Discovery Catalog](DISCOVERY-CATALOG.md) is checked the same way.

A `.nc` file that is not a NetCDF file is refused the same way (*"rain.nc is not a NetCDF file, so it cannot be imported as NetCDF."*), and so is an `.onnx` file that is not an ONNX model (*"model.onnx is not an ONNX model, so it cannot be imported as ONNX."*).

### Text imports are stored as UTF-8

`csv`, `json` and `geojson` uploads are stored as UTF-8, and the encoding they came from is recorded in the manifest as `sourceEncoding`. Curio tries UTF-8 first and only guesses the encoding when that fails:

- A file that is UTF-8 up to a byte that is not is refused, and the message names that byte. Re-save it as UTF-8.
- A file whose accented letters each stand alone between plain ones, like `São Paulo`, is read one byte per character: as Windows-1252, unless its words point to another encoding.
- A byte order mark at the start of a file read in another encoding is dropped.

Downloads and files added from the [Discovery Catalog](DISCOVERY-CATALOG.md) are stored the same way.

### Multi-layer imports: OSM PBF and GeoPackage

A `.pbf` extract is not stored as is. On import, Curio reads every non-empty layer (`points`, `lines`, `multilinestrings`, `multipolygons`, `other_relations`), labels a layer with no CRS as EPSG:4326, and stores **each layer as its own GeoParquet dataset**, titled `<name> (<layer>)`. The layers of one import share a group, which the drawer and palette fold into one **OSM PBF** entry that adds or removes all its layers together. Its **Delete** in the drawer deletes each of its layers in turn, and stops at the first it cannot delete, with a message that says why. Importing the same extract twice gives you two independent groups.

The layers do not say which building a building's part belongs to. To load an extract's buildings one by one, each with its parts, read the file itself with the node of the [OpenStreetMap package](../packages/curio.openstreetmap@1/README.md).

This needs the geospatial extras (`geopandas`, `pyogrio`) and a GDAL build with the OSM driver; Curio says so if either is missing.

A `.gpkg` is handled the same way, since a GeoPackage can hold any number of layers: each layer becomes its own parquet dataset, folded into one **GeoPackage** entry in the drawer. Two things differ from the PBF path:

- **CRS.** A GeoPackage layer that is not in EPSG:4326 is **reprojected**. Only a layer with no CRS at all is labelled 4326.
- **Attribute-only tables.** A table with no geometry is kept, as plain parquet.

A GeoPackage holding exactly one layer is imported as an ordinary parquet dataset with no group. GeoPackage import needs the same geospatial extras, plus GDAL's GPKG driver.

When **Import**, or the import of a file dropped on the canvas or on a node or picked with **Choose file**, leaves out layers of either that it could not read, a warning when it finishes names them (the first ten, and how many others, when there are more). A file none of whose layers could be read is not imported, and the message names them.

A group whose layers all came from the Discovery Catalog, such as an OpenStreetMap download of several layers, reads as each of its layers does: their format, their tags, and the **Downloaded from** section naming the source.

### Zipped shapefiles

A shapefile is imported as a `.zip` holding its `.shp` with the `.dbf` and `.shx`, and its `.prj` and `.cpg` when there are. It becomes one GeoParquet dataset named after the zip, reprojected to EPSG:4326 when its `.prj` names another CRS. A zipped shapefile from the [Discovery Catalog](DISCOVERY-CATALOG.md) is read the same way.

A `.shp` on its own is refused: *"A shapefile cannot be read from roads.shp alone. Zip roads.shp with its .dbf and .shx (and its .prj, when there is one) and import the .zip."* A zip missing the `.dbf` or `.shx` is refused too (*"'roads.shp' needs its .shx beside it in the archive"*), and so is a zip that holds no shapefile.

### Bundle zips

A zip with `bundle.json` at its top, one a bundle's [Export](#5-previews-schema-and-export) or a Data Export node wrote, imports as a `bundle` dataset named after the zip: the same parts, labels, keys and container, read back as the bundle was. `bundle.json` must describe exactly what the zip holds. A zip is refused, saying why (*"layers.zip cannot be imported as a bundle: it holds 'extra.csv', which bundle.json does not list."*), when a member's name leaves the zip or is a link, a part's file is in a folder, is missing or does not end in its kind's extension (`.csv`, `.geojson`, `.tif`), a file is not listed, or `bundle.json` is not one.
A zip is refused too when its `bundle.json` is larger than 16 MiB or lists more than 1,000 parts, and so is a zip whose list of files takes more than 1 MiB (*"the zip archive lists its files in more than 1 MiB, more than Curio reads"*).

### NetCDF variables as one group

NetCDF variables stored a file each, as a WRF run writes `RAIN.nc` and `T2.nc`, form one **NetCDF** entry when their manifests share a `groupId` that starts with `netcdf.` and each names its variable as `layerName`. The drawer folds them into that entry, which adds or removes every variable together, and its preview has a tab per variable. Each variable is still its own dataset, read by its own id. A group whose variables all ship in the shared catalog reads as its variables do: their source label and their tags.

### Publish, unpublish, delete

For a bundle, **Publish** copies the whole `data/` tree, not just the index.

A dataset whose rows show a collection's files, such as a node's frames and overlays, brings them to an account that adds it: the files the node derived, and the collection itself, listing only the files the rows name. Its Simple View, player and dashboards show them, and its nodes read them. The collection's files stay in their source and are read with that account's own access, so a source that needs a key shows them only to an account that holds one.

**Unpublish** removes the shared listing only. Copies already added to dataflows keep working, and the confirmation says so.

**Delete** removes a dataset from your account: it deletes the stored copy and strips its references from every one of your dataflows. It is offered on computed datasets and on your own imports, never on a dataset from the shared catalog. Deleting a node's saved output deletes that node's result in its dataflow too: the node opens with no result until it runs again. Deleting a collection deletes its index, thumbnails and cached files, never the files in its source. Deleting a photo of tiles deletes its row, and none of the tiles nodes downloaded: each is kept for every account until 7 days after its download.

Neither a collection nor a photo of tiles can be published: its files are in its source, not in the Data Catalog.

Only the dataset's publisher may unpublish or delete it.

---

## 7. The manifest

[`docs/schemas/dataset.v1.json`](schemas/dataset.v1.json) is the full reference for a dataset's `manifest.json`, and this table sums it up. The shipped datasets in `<repo_root>/datasets/` are the canonical examples.

| Field | Required | What it declares |
|---|---|---|
| `id` | Yes | Dataset id (see [Dataset ids](#dataset-ids)). |
| `name` | Yes | Display title. |
| `version` | Yes | Free-form version string (e.g. `"1.0.0"`), independent of `compatibility.major`. |
| `format` | Yes | One of `csv`, `geojson`, `json`, `parquet`, `geotiff`, `shp`, `onnx`, `netcdf`, `bundle`, `collection`. (`osm` and `gpkg` are group cards, never written to a manifest.) |
| `dataFile` | Yes | Path to the data within the dataset folder, e.g. `data/chicago.geojson`. |
| `downloadOnFirstUse` | | For a dataset that ships with Curio, `["<dataFile>"]` leaves the data file out of the pip package, and a pip install downloads it from GitHub the first time Curio reads the dataset, or at a start with `--with-examples`. It names no other file. |
| `sourceEncoding` | | For text formats, the encoding the upload was decoded from before it was stored as UTF-8. `"utf-8"` when nothing had to change. |
| `compatibility.major` | | Integer major version; defaults to `1`. Together with `id` it forms the folder name. |
| `description` | | Defaults to `""`. |
| `publisher` | | Defaults to `"Data Catalog"`. It decides who may unpublish or delete (see [part 6](#publish-unpublish-delete)). |
| `license` | | Free text, e.g. `"Open Data"`. |
| `tags` | | Array of strings; feeds search and the Tags panel. |
| `dataflowCategories` | | `{"tags": [...], "dataTypes": [...]}`: the tags and data types a dataflow that reads the dataset is filed under on the **Projects** page, such as `SCOUT` for SCOUT's datasets. Unlike `tags`, the catalog's search keywords, these are a dataflow's categories. Some formats give a data type by themselves, such as Rasters for `geotiff`. A list holds up to 20 names, each up to 40 characters. |
| `sourceLabel` | | Short provenance label; falls back to `publisher`. |
| `createdAt` / `updatedAt` | | ISO timestamps for the Curio *record*. |
| `sourceUpdatedAt` | | Last-modified date of the *original file* at import time. |
| `discoverySource` | | Where a Discovery Catalog download came from: the source (`sourceId`, `sourceName`), `resourceId`, `resourceUrl`, `finalUrl`, `fetchedAt`, and the bytes' `contentSha256`. A download narrowed by its answers, such as an area, records them as `parameters`, with their `parametersHash`. From a storage source: `sourcePath` for one file, `fileCount` and `fields` for several, and `narrowed` when only some of a row's files were added. A file downloaded by hand from a Dataset Finder row records its link as `resourceUrl`, `fetchedAt`, `contentSha256` and `manual: true`. See [DISCOVERY-CATALOG.md](DISCOVERY-CATALOG.md). |
| `collection` | For `collection` | The source and resource its files belong to (`sourceId`, `resource`, `resourceId`, `path`), its `kind` (`rasters`, `frames`, `images`, `videos`, `media`, `audio` or `files`), the path `fields`, `counts` per kind, `fileCount`, `totalBytes`, `hasGps`, when it was indexed, and what an add narrowed it to. That of a photo of tiles has `tiles` (`size`, `zoom`, `minZoom`, `maxZoom`), by which the pages show it as an **Endpoint**. |
| `featureCount` / `rowCount` | | Counts for geo and tabular data. |
| `schema` | | Object describing the fields; inferred from a preview when absent. |
| `groupId` / `layerName` | | Multi-layer imports: every layer of one import shares a `groupId`. NetCDF variables stored a file each share one that starts with `netcdf.`, and each names its variable as `layerName`. |
| `producerNodeId`, `producerNodeType`, `producerDataflowId`, `producerDataflowName`, `upstreamInputs` | | Lineage for computed datasets (see [Lineage](#lineage)). |

---

## Operator notes

| Variable | Flag | Effect |
|---|---|---|
| `CURIO_CATALOG_ROOT` | `--catalog-root` | The shared catalog's location. Defaults to `<repo_root>/datasets/`. |
| `CURIO_LAUNCH_CWD` | none | Where per-user stores live (`.curio/users/<key>/datasets/` under it). Defaults to the process's working directory. |
| `CURIO_ALLOW_FACTORY_CATALOG_PUBLISH` | `--allow-publish` (default), `--no-allow-publish` | Allows or forbids **Publish** and **Unpublish** of datasets, as it does for node packages, agents and skills. When forbidden, both are refused and their buttons are hidden on `/catalog/data`. |

**Relocating the catalog.** The default root resolves relative to the installed package. That suits a checkout, but on a `pip` install it lands inside `site-packages`, where it is read-only and publishing fails. Set `CURIO_CATALOG_ROOT` (or `--catalog-root`) to a writable, persistent path there.

**Only a dataset's publisher can unpublish or delete it.**

**The dataset index needs no care.** Listings are served from a database table that mirrors each user's store, checked against disk on every listing. Dropping every row is safe, since the next listing rebuilds it, and there is no cleanup job to schedule.

---

## See also

- [`docs/NODE-CATALOG.md`](NODE-CATALOG.md): the node package catalog, whose storage and publish model this one mirrors.
- [`docs/AGENT-CATALOG.md`](AGENT-CATALOG.md): the agents, including the Dataset Finder.
- [`docs/DISCOVERY-CATALOG.md`](DISCOVERY-CATALOG.md): the data portals you download datasets from.
- [`docs/schemas/dataset.v1.json`](schemas/dataset.v1.json): the manifest JSON Schema.
- [`docs/ARCHITECTURE.md`](ARCHITECTURE.md#dataset-routes): the dataset routes and backend layout.
- [`docs/USAGE.md`](USAGE.md): installation, launcher flags, and the environment variables.
- [`utk_curio/backend/app/datasets/`](../utk_curio/backend/app/datasets/): the implementation, where [`domain/manifest.py`](../utk_curio/backend/app/datasets/domain/manifest.py) is the manifest contract.
