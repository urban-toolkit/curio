# Discovery Catalog

The Discovery Catalog is where Curio lists the **open data portals**, the **storage**, the **services**, the **endpoints** and the **models** it can reach: folders on the Curio machine, public S3 buckets, Hugging Face dataset repositories, OpenStreetMap, street-level images from Mapillary and Google Street View, aerial photos of several places, and image segmentation models on Hugging Face. You search a portal and download a dataset, open a storage source and add one of the resources it declares, tell a service where and what and download its answer, add an endpoint for your maps to draw and your nodes to read, or add a model. A dataset or an endpoint lands in your Data Catalog, and a model in your Model Catalog.

Curio has seven catalogs: the [Node Catalog](NODE-CATALOG.md) holds the nodes you drop on the canvas, the [Data Catalog](DATA-CATALOG.md) the datasets they read, the [Model Catalog](MODEL-CATALOG.md) the models they run, the [Agent Catalog](AGENT-CATALOG.md) the assistants you attach to them, the [Skill Catalog](SKILL-CATALOG.md) the skills those assistants read, the Discovery Catalog the portals, storage, services and models you take datasets and models from, and the [Scenario Catalog](SCENARIO-CATALOG.md) the scenarios saved in your projects.

This guide is in eight parts, plus operator notes:

- [1. What is the Discovery Catalog?](#1-what-is-the-discovery-catalog): sources, what ships, and where things are stored.
- [2. Surfaces and workflows](#2-surfaces-and-workflows): the two pages, the action matrix, and walkthroughs.
- [3. Using a discovered dataset in a dataflow](#3-using-a-discovered-dataset-in-a-dataflow): tables and collections are Data Catalog datasets.
- [4. Downloading and adding](#4-downloading-and-adding): what a download asks, progress, formats, limits, what is copied and what is referenced, street-level images, aerial photos as map tiles, and models.
- [5. API tokens](#5-api-tokens): sources that take a key, how to set yours step by step, and what a card says.
- [6. The Dataset Finder](#6-the-dataset-finder): letting an agent search the portals for you.
- [7. Importing, publishing, and sharing](#7-importing-publishing-and-sharing): how sources are added.
- [8. The manifest](#8-the-manifest): the fields a source declares, what it asks before a download, and how a storage source declares its files.
- [Operator notes](#operator-notes): adding your own sources, mounting folders, and the cache limit.

---

## 1. What is the Discovery Catalog?

### Concept

The unit of this catalog is a **source**. A source is not a dataset. There are five kinds:

- **A portal**, such as a city's open data site. Its datasets are found live, when you search it, and you download the ones you want.
- **A storage source**: a folder on the Curio machine, a public S3 bucket, or a Hugging Face dataset repository. Its manifest declares its **resources**, and how the files of each are organized. Curio lists what the manifest declares and never guesses a layout.
- **A service**, such as OpenStreetMap, Mapillary or Google Street View. It has nothing to browse: you say where (an area) and what (one of the resources its manifest declares, such as Buildings or Street-level images), and it answers with one download.
- **An endpoint**: a photo of tiles, which is an aerial photo its service gives as map tiles, such as Cook County's. You add the whole photo in one click, which downloads nothing. An Autark map then streams it straight from its service, and a node downloads the tiles it reads ([Aerial photos as map tiles](#aerial-photos-as-map-tiles)).
- **A model source**, **Hugging Face models**. You search it as you search a portal, and **Add to Model Catalog** puts a model in your [Model Catalog](MODEL-CATALOG.md), for a node to run.

A storage resource is one of two things:

- **A table**: CSV, JSON, GeoJSON, Parquet, GeoPackage, shapefile or OSM PBF files. Adding it copies it into your Data Catalog, as a download does. Many files of one resource, such as one CSV per sensor and day, become one table.
- **A collection**: rasters, video frames, images, videos, or audio. Adding it indexes it: the Data Catalog gains one dataset with a row per file, and the files stay where they are.

A folder of images is therefore one row in the Discovery Catalog and one dataset in your Data Catalog, not one per image.

A source is a folder with a `manifest.json`, identified by `source.<publisher>.<source>` and a major version:

```
discovery/
  source.cityofchicago.data-portal@1/
    manifest.json
    icon.png          # optional
```

### What ships with Curio

| Source | Provider | Access |
|---|---|---|
| City of Chicago Data Portal | Socrata | Public; a token raises the rate limit |
| data.gov.uk | CKAN | Public |
| ArcGIS Hub Open Data | ArcGIS | Public |
| GeoSampa (São Paulo) | OGC WFS | Public |
| Direct URL | none | Public. Nothing to browse: it downloads one file from an https link, or the part of a GeoParquet file inside an area |
| OpenStreetMap | OpenStreetMap (Autark) | Public. Buildings, roads, parks, water, land surface, points of interest and features by tag for a box or for named areas, loaded by Autark |
| Example storage | Folder | Public. A small instance of each way storage is organized, which the storage examples read |
| Sentinel-2 over Chicago | S3 bucket | Public. True-color previews and thumbnails of one month's scenes |
| SideSeeing street captures | S3 bucket | Public. Sidewalk walks in Chicago's West Loop, each folder named by when the walk began: its video, with faces and license plates blurred; its GPS track, sensor readings and cell networks as tables, with the walk in a `began` column; and its `gps.csv`, `metadata.json` and `anonymization.json` as files for node code |
| SAGE-IDOT rail crossings | S3 bucket | Public. Three SAGE nodes at Illinois Department of Transportation rail crossings, from July 2025, a row per crossing and month: a snapshot every 5 minutes, and the YOLO detections as JSON Lines tables, one row per detection, or one per image and model. A month's file is up to 1.8 GB, so most need `--discovery-max-download-mb` above its 1024 default. **Detection records** offers each month's file as it is, read in place, for node code to open from its row's path |
| Hugging Face documentation images | Hugging Face | Public; a token raises the rate limit |
| Mapillary | Mapillary | Token needed. Street-level photos for a box, each credited to its photographer (CC BY-SA 4.0), and the signs and objects detected in them, as points |
| Google Street View | Google | Key needed; Google bills its requests to you. Street View images for a box, one per panorama and heading |
| Overture Maps | Overture Maps | Public. Buildings, building parts, places and road segments for a box, from Overture's latest release |
| Cook County Aerial Imagery 2025 | Endpoint (an ArcGIS image service) | Public. The 2025 aerial photo of Cook County, Illinois, at 0.15 m, as map tiles. It names no license; its details quote the county's terms |
| Rio de Janeiro Aerial Imagery 2024 | Endpoint (an ArcGIS image service) | Public. The city's aerial photo of 2024 at 0.15 m, as map tiles (CC BY 4.0) |
| New York State Aerial Imagery | Endpoint (an ArcGIS map service) | Public. The most recent aerial photo of each place in the state, at about 0.3 m, as map tiles. It names no license; its details quote the state's terms |
| Netherlands Aerial Imagery 2026 | Endpoint (a WMS) | Public. The country's aerial photo of 2026 at 0.08 m, as map tiles (CC BY 4.0) |
| France Aerial Imagery | Endpoint (a WMS) | Public. The most recent aerial photo of each place in mainland France and Corsica, at 0.2 m, as map tiles (Licence Ouverte) |
| United States Aerial Imagery (USGS) | Endpoint (ready tiles) | Public. Aerial photos of the contiguous United States, as map tiles whose finest have pixels of about 2 m (public domain) |
| Hugging Face models | Hugging Face | Public; a token opens the gated models your account can read. Image segmentation models a node can run |

### Storage layers

| Layer | On disk | Written by |
|---|---|---|
| **Sources**, the portals and storage this install can reach | `<repo_root>/discovery/<sourceId>@<major>/`, or the directory `--discovery-root` names, and `.curio/discovery/` for an operator's own | The operator. Nothing in the app writes here. |
| **Your token**, for sources that take one | Your account | You, on the **API keys** tab of **API Settings**. |
| **Downloaded and added datasets** | Your Data Catalog store, `.curio/users/<user-key>/datasets/` | **Download** and **Add to Data Catalog**. A table is an ordinary imported dataset; a collection is its index; a photo of tiles is one row. |
| **A collection's files** | Where the source keeps them | Nobody. Curio reads them in place: a folder's on the Curio machine, and a bucket's through the deployment's mount of it, on a deployment that mounts buckets. |
| **A service's images**, from Mapillary or Google Street View | Your Data Catalog store, with the collection | **Download**. |
| **The tiles of a photo of tiles** | `.curio/source-tiles/` on the Curio machine, one file a tile for everyone on this install, for 7 days after its download | A node's run, for the tiles it reads. A map leaves none here: the browser asks the photo's service for them. |
| **A bucket collection's cached files** | Your account's media folder | **Cache files**, up to a limit per file and one per account, for a bucket the deployment does not mount. |
| **Added models** | Your package store, each model as a model package with its weights and an **Image Segmentation** node | **Add to Model Catalog**. |

---

## 2. Surfaces and workflows

There are two pages and a drawer on the canvas, plus an agent that works on the canvas:

- **The `/catalog/discovery` page** lists the sources. Reach it from **Discovery Catalog** in the top bar of `/projects` and every catalog page. Filter by provider or access in the left rail. Type in **Search every portal…** and the cards give way to results from every source at once, each tagged with the source it came from. With a filter set in the rail, the search asks only the sources the filter shows. Click a card to describe it in the right-hand drawer, or right-click it for its actions.
- **A source's page**, `/catalog/discovery/<sourceId>@<major>`, is one source on its own. Reach it with **Browse datasets** (**Browse endpoints** for an endpoint) on a card, in the drawer, or in the right-click menu, or **Add by link** for Direct URL. A portal's page lists nothing until you search, then shows that portal's matches and how many there are. Direct URL's page has a **Link to a file** field. A service's page lists what it can be asked for, a row each. An endpoint's page has the photo as one row, marked **Map tiles**. A storage source's page lists its resources at once: a row for each, or for each value or file when its manifest splits it. A row has a kind (**Table**, **Rasters**, **Frames**, **Images**, **Videos**, **Photos and videos**, **Audio**, or **Files**) and its format, a line saying what it holds (files, images and videos, frames in sequences, or recordings), what its path fields cover, and its size. A collection's row also shows its first files as thumbnails, except a **Files** row, whose files have no preview.
- **The canvas drawer**: on the canvas, the **Discovery Catalog** button in the top bar opens the sources beside the dataflow. **Search every portal…** searches every source at once; **Browse datasets** or **Browse endpoints** on a card opens that source in the drawer, as its page shows it, and **All portals** goes back to the cards. What you download or add lands in the Data or Model Catalog, as it does from the pages, and a model's **View model** opens the Model Catalog drawer.
- **The Dataset Finder**, the agent a plan puts on each data-loading node, can search the portals for you and propose a download. See [part 6](#6-the-dataset-finder).

On both pages the search is kept in the page address, so a search can be linked and survives a reload. On the page of a storage source or a service the search filters its resources by name, description and field values, and by the source's own name, description and tags, which count where no resource says the words itself: `openstreetmap` lists all of OpenStreetMap's rows, and `parks` only its *Parks* and *All layers*. A search of every source finds those resources the same way, and lists the ones that only their source's words find after all the others.

GeoSampa, storage sources and services match a search the same way: each word you type on its own, in any order, with or without accents. A word of four letters or more that ends in *s* also finds the word without the *s*, and one of five or more that ends in *ies* the word that ends in *y*: `counties` finds *County*, and `county` finds *Counties*. A singular found this way begins a word: `trees` finds *tree* and *treetop*, not *street*. Punctuation at either end of a word you type does not count. `ponto onibus`, `pontos de ônibus` and `onibus ponto` all find GeoSampa's *Pontos de ônibus*, and `distritos` finds its *Distrito*. GeoSampa lists first the layers whose name or title holds the most of your words. Other portals search in their own way.

A storage source is read when it is first opened, and again when its listing is 15 minutes old. While that runs the page says **Scanning `<source>`…**, and keeps the rows of the last reading. **Rescan** reads it again at once, for files added since. A bucket whose folders name its rows, as SAGE-IDOT's crossings and months do, is read a folder at a time: its listing reads only the folders its rows are in, and adding a row only that row's. When the folders read hold files no resource declares, a file at the bucket's root among them, the page says how many.

### Action matrix

| Action | Where | What it changes | What you see |
|---|---|---|---|
| **Search every portal** | The `/catalog/discovery` search box | Nothing | Results from every portal that can be searched, and the matching resources of storage sources and services, tagged by source. |
| **Browse datasets**, or **Browse endpoints** for an endpoint | Card, drawer, or right-click menu | Nothing | The source's page, searching that portal only. |
| **Show more** | Below a portal's results, on its page | Nothing | The portal's next page of results, added below the ones shown. |
| **View details** | Card, drawer, or right-click menu | Nothing | The source's address, licence, formats, download limit, and token needs; a storage source's resource count. |
| **Add by link** | Direct URL's card, drawer, or right-click menu | Nothing | Direct URL's page, with its **Link to a file** field. |
| **Download** | A result row, with a format picker when the portal offers more than one | Your Data Catalog gains a dataset | A progress bar, then *"Downloaded `<title>` to your Data Catalog."* with **View details**. A row that needs an answer first, such as a service row's area, opens the **Download** dialog. |
| **Narrow…** | A portal row that can download part of itself, also once it is in your Data Catalog | Nothing until you download | The **Download** dialog, to download only the rows inside an area. |
| **Cancel** | The row's progress bar | Nothing is kept | The download stops. |
| **View dataset**, or **View endpoint** for an endpoint | A row marked **In your Data Catalog** | Nothing | The dataset's details, over the page. |
| **View on the portal ↗** | A result row | Nothing | The dataset's page on the portal's own site, in a new tab. |
| **Add to Data Catalog** | A storage source's row | Your Data Catalog gains a dataset | A dialog to keep only some values of each path field, when there are any to choose from, then a progress bar, then *"Added `<title>` to your Data Catalog."* with **View details**. |
| **Add to Data Catalog** | An endpoint's row | Your Data Catalog gains the photo. Nothing is downloaded | *"Added `<title>` to your Data Catalog."* with **View details**. |
| **Add again** | A storage source's row marked **In your Data Catalog** | Your Data Catalog gains a dataset, when the row's files changed | A progress bar, then *"Added `<title>` to your Data Catalog."*, or *"Nothing has changed in `<title>` since it was added."* |
| **Files** | A storage source's row | Nothing | The row's files, 50 at a time, with thumbnails for a collection's, except a `files` resource's. Pick some and **Add N picked files** adds only those. |
| **Rescan** | A storage source's page | Nothing | The source is read again, and its rows show what it holds. |
| **Cache files** | A bucket collection's details, in the Data Catalog, when the deployment does not mount the bucket | Your account's media folder | Its files are copied to the Curio machine, so nodes can read them. A bucket the deployment mounts offers none: its details say *Read in place from `<host>`*. |
| **Add to Model Catalog** | A Hugging Face models row | Your Model Catalog gains a model | A progress bar, then *"Added `<name>` to your Model Catalog."* with **View model**. A guest on a `--deploy` instance is refused before anything downloads. |
| **View model** | A row marked **In your Model Catalog** | Nothing | The `/catalog/models` page, with the model's details open; on the canvas, the Model Catalog drawer. |
| **Set a token** | **API Settings**, **API keys** tab | Your account | The source's card reads **Token set**. |

On a Curio started with `--deploy`, a dataset a guest downloads or adds from here shows in that guest's Data Catalog alone, and goes with what Curio made from its files when the server restarts; one that cannot go with them yet stays, still in that guest's Data Catalog alone, until a later restart.

### Workflows

**I want a dataset but do not know which portal has it.** Open `/catalog/discovery` and type in the search box. Every searchable portal, storage source and service is asked at once and the results are interleaved. If a portal is slow or down, a line names it and the other results still show. A storage source still being read for the first time is named in a line of its own, and its rows join the results when it is done.

**I want to download a dataset and use it.** Find it, pick a format if the row offers a choice, and click **Download**. When it finishes, the row offers **View dataset**. To use it in a dataflow, add it from the Data Catalog ([part 3](#3-using-a-discovered-dataset-in-a-dataflow)).

**I want to search one portal only.** Click **Browse datasets** on its card. The source's page searches that portal alone and lists 20 results at a time; **Show more** below them adds the next 20.

**I want one layer of an ArcGIS Hub dataset.** ArcGIS Hub lists a dataset as one row, and a download is one layer. The row of a dataset with several layers says so, or, where ArcGIS Hub does not tell, its **Download** does. Search the source's own page for the id either gives, or for a link that holds that id, and each layer is a row with its own **Download**.

**I want only the rows inside an area.** On a Chicago Data Portal or GeoSampa row, click **Narrow…**, set the **Area**, and click **Download**. A dataset with no location column offers no **Narrow…**.

**I want OpenStreetMap buildings for a neighbourhood.** Open the OpenStreetMap card's page and click **Download** on **Buildings**. Set the **Area**: a place, coordinates or a dataset's extent give a box; **Named areas** takes a place and the boundaries inside it, as OpenStreetMap names them. **Download** loads them through Autark, and the dataset is named after the area: one row per building or building part, with its tags and its `osm_id`. Footprints that touch share a `building_id`, as an Autark map draws them as one building. **All layers** adds buildings, roads, parks, water and surface as one group.

**I want the cafés in a neighbourhood.** Open the OpenStreetMap card's page and click **Download** on **Features by tag**. Set the **Area**, type `amenity=cafe` in **Tags** and press Enter, and click **Download**. The cafés land as one group named after the tags and the area: a points dataset for cafés mapped as a point, and a polygons dataset for those mapped as a building or an area. **Points of interest** does the same for amenities, shops, tourism, leisure, offices, crafts, healthcare and historic sites, with no tags to type.

**I want Overture's buildings, places or roads for an area.** Open the Overture Maps card's page and click **Download** on **Buildings**, **Building parts**, **Places** or **Road segments**. Set the **Area** to a box (a place, coordinates or a dataset's extent) and click **Download**. The rows land as one GeoParquet dataset named after the area, each with the columns Overture gives it, such as `height`, `num_floors`, `class`, `names` and `sources` for a building.

**I want street-level photos of an area.** Set your Mapillary access token ([part 5](#5-api-tokens)), open the Mapillary card's page, and click **Download** on **Street-level images**. Set the **Area**, and if you like **Taken between**, **Images** (all, panoramas only, or no panoramas), **Size** and **Most images**. The photos land as one collection of images, each row with its photographer (`creator`), `captured_at`, `compass_angle`, `is_pano`, `sequence` and position. **Map features** downloads the signs and objects Mapillary detected in a box, as a table of points. [Example 10](examples/10-street-vision-cv-analysis.md) segments a set of these photos.

**I want Google Street View images.** Set your Google Maps API key, with the Street View Static API enabled on it ([part 5](#5-api-tokens)). Open the Google Street View card's page and click **Download** on **Street View images**. Set the **Area**, the **Spacing** of the points Curio asks for a panorama, the **Headings**, **Field of view**, **Pitch** and **Size** of each image, and **Most images**. The images land as one collection, a row per panorama and heading, each with its `pano_id`, `heading`, the month it was `captured`, and its position. Google bills each request to your key.

**I want an aerial photo on my map.** Open the page of the source that covers the place, such as Cook County Aerial Imagery 2025, and click **Add to Data Catalog**. Add the photo to a dataflow and drag it onto the canvas ([part 3](#3-using-a-discovered-dataset-in-a-dataflow)), and wire its **Data Loading** node into an **Autark** node, which draws the photo and streams the tiles in view as you move. Your other layers go over it: see [Map tiles from an endpoint](USAGE.md#map-tiles-from-an-endpoint).

**I want an aerial photo of a block, for a node to read.** Add the photo as above, wire its **Data Loading** node into a **Python Computation** node, and give the block there as a box, its west, south, east and north in degrees: `return curio_load_tiles(input_0, bounds=(-87.6269, 41.8758, -87.6243, 41.8777))`. Running the node downloads the 16 map tiles of that box, and a **Simple View** wired after it shows them ([Aerial photos as map tiles](#aerial-photos-as-map-tiles)).

**I want the sidewalks of a block.** Draw the photo on a map, as above, and double-click the tiles of the block and those around it. Wire Tile2Net's **Extract Sidewalks** after the map and give it that selection ([Select tiles on a map](USAGE.md#select-tiles-on-a-map)). Or wire the photo's **Data Loading** node straight into it, and name a box in its code, about 0.003 degrees wider than the block on each side, as its [README](../packages/model.curio.tile2net@1/README.md#nodes) shows. Tile2Net reads tiles of zoom 19, which every shipped aerial photo has but the USGS's.

**I want a model a node can run.** Open the **Hugging Face models** card's page and search it, for example for `segformer`. Each row names the model's task, its weights (ONNX or safetensors), its downloads and its license. Click **Add to Model Catalog**; when it is done, the row offers **View model**. On the canvas, open the Model Catalog drawer and drag the model's card onto an **Image Segmentation** node: see [MODEL-CATALOG.md](MODEL-CATALOG.md).

**I have a link to a file.** Click **Add by link** on the Direct URL card, paste the link into **Link to a file**, and click **Download**. The link gets a row of its own, which offers **View dataset** once the file is in your Data Catalog. A link to a GeoParquet file (`.parquet`) shows an **Area**: set it, and only the rows inside it are read ([A GeoParquet file for an area](#a-geoparquet-file-for-an-area)).

**A source needs a token.** Get one from the source (its **View details** links to its instructions), add it with **Add configuration** on the **API keys** tab of **API Settings**, and save. [Part 5](#5-api-tokens) walks through it step by step.

**I want to know where a downloaded dataset came from.** Open the dataset's details in the Data Catalog. **Downloaded from** names the portal, links the resource on the portal's site, lists what the download was narrowed by (its **Area**, for one), and says when it was downloaded. A table added from a storage source says **Added from** instead, and how many files it was combined from. A collection has a **Collection** section: its kind, **Indexed from** the source and resource, how many files of each kind it holds, what its **Path fields** cover, the **Coverage** of its footprints or positions, and its rasters' **Raster CRS**. A photo of tiles has an **Endpoint** section instead: the source it is **From**, its **Zooms** and **Coverage**, and how many of its tiles are on the Curio machine (**Tiles downloaded**).

**I have a folder of orthorectified images, by year.** Its manifest declares one `rasters` resource, `orthos/{year:int}/{tile}.tif`. The catalog lists one row with the years it covers; **Add to Data Catalog**, keeping only the years you want, gives one collection with each tile's footprint. On the canvas, a Vega-Lite map draws the footprints, and the `curio.media` package's **Mosaic Map** draws one year's photos as one image on an Autark map: see [example 18](examples/18-storage-orthorectified-imagery.md). The package's **Mosaic Rasters** joins them into one raster, for a node that reads one.

**I have a folder of video frames.** Its manifest declares one `frames` resource, such as `dashcam/{date:date}/{sequence}_{frame:int}.jpg`, with the frame rate as `fps`. The collection orders the frames by sequence and number and gives each its time; a telemetry table declared as `metadata` gives each frame a position. **Simple View** shows the frames in order: see [example 19](examples/19-storage-video-frames.md).

**I have a folder of CSV files, by sensor or by date.** Its manifest declares one `table` resource, such as `air-quality/{sensor}/{day:date}.csv`. Adding it copies every file into one Parquet table with a `sensor` and a `day` column, the rows of every file under the columns of all of them: see [example 20](examples/20-storage-folder-of-csv-files.md). With `"datasets": "per:sensor"` the catalog lists one row per sensor instead, and each adds as its own table.

**I have photos and videos.** A `media` resource takes both. Each photo carries its EXIF time and position, and a video plays in **Simple View**; **Sample Video Frames** turns videos into frames: see [example 21](examples/21-storage-photos-and-videos.md).

**I have audio recordings.** An `audio` resource, whose file names can carry the recording time. **Simple View** shows each recording as a spectrogram with **Play**, and **Split Audio** measures the level of each window: see [example 22](examples/22-storage-audio-recordings.md).

**I want other files in node code, such as each capture's JSON records.** A `files` resource takes files of any type, such as `chicago/west-loop/{walk}/{record}.json`. Its collection lists them with their path fields, reads nothing from them and shows no preview; node code opens each from its row's `path`, as `json.load(open(row["path"]))`: a bucket's at once where the deployment mounts it, and otherwise once **Cache files** has copied them.

**I have a folder of unrelated data files.** Declare one resource per file, as a portal lists its datasets, and add each: see [example 23](examples/23-storage-folder-of-different-files.md). A folder of unrelated files of one format, such as `{name}.csv` with `"datasets": "per-file"`, lists one row per file.

---

## 3. Using a discovered dataset in a dataflow

A download, and a table added from a storage source, lands in your Data Catalog as an ordinary imported dataset, with a preview, a schema, and the same loader code as any other. Nothing downstream needs to know where it came from.

A collection lands as a dataset of format **Collection**. Its **Data Loading** node reads it with `curio_load_collection("<id>")`, which returns one row per file: the path fields, what Curio read from each file, and `path`, where the file can be opened. Rows with a position come back as a GeoDataFrame. **Simple View** shows the rows as cards; a video or a recording plays in its card. The `curio.media` package's nodes work on these rows: **Sample Video Frames**, **Split Audio**, **Split Video**, **Mosaic Rasters** and **Mosaic Map**. See [DATA-CATALOG.md](DATA-CATALOG.md#collections) for the columns.

A photo of tiles lands as a dataset of format **Endpoint**. Its **Data Loading** node gives the photo as one row, and a node after it reads the map tiles its code names, with `curio_load_tiles`: see [DATA-CATALOG.md](DATA-CATALOG.md#aerial-photos-as-map-tiles).

Downloading or adding does not add the dataset to a dataflow. Add it from the Data Catalog drawer on the canvas, then drag it onto the canvas: see [DATA-CATALOG.md part 3](DATA-CATALOG.md#3-using-a-dataset-in-a-dataflow).

---

## 4. Downloading and adding

### What a download asks

A source's manifest declares what it asks before a download, and the **Download** dialog asks it: an **Area**, dates, choices, numbers or a link. **Name in your Data Catalog** is the dataset's title. The dialog says what is missing or out of range, for example *"Area is needed."*, and downloads only once every answer is right.

The **Area** offers the ways the source takes:

| Way | What you do | What it sends |
|---|---|---|
| **Place** | Type a place, click **Search** or press Enter, and pick a match | The match's box, with its name |
| **Coordinates** | Type **West**, **South**, **East** and **North**, in degrees | That box |
| **A dataset's extent** | Pick a dataset with a location from your Data Catalog | The box around it, with its name |
| **Named areas** | Type a place in **Within**, a name in **Find areas**, click **Search**, and pick the boundaries found | The place and the boundaries, as OpenStreetMap names them |

A box is shown under the field with its size, and refused when it is larger than the source allows. Place search is OpenStreetMap's Nominatim. It searches when you click **Search** or press Enter, and when **Download** looks up the place in **Within**, never as you type; its results credit © OpenStreetMap contributors.

A portal row whose area is optional downloads all of itself from **Download**, and part of itself from **Narrow…**. Once all of it is in your Data Catalog, the row offers **View dataset** and **Narrow…**. After a download for an area, the row offers **View dataset** for it and keeps its **Download** and **Narrow…**, for another area or all of it. A service row's **Download** opens the dialog first, and its dataset is named after its area unless you type a name.

### Progress

While a download or an add runs, its row shows a progress bar and **Cancel**. The bar fills when the size is known, counts files when a resource has many, and shows what the work is doing otherwise.

- **Two at a time.** Each account runs at most two downloads, adds and **Cache files** at once.
- **Files made on request.** ArcGIS Hub makes a layer's file when it is asked for it. The download waits for it, saying *ArcGIS Hub Open Data is making the file…*, for up to 10 minutes, and then downloads it. Until the file is made, an ask that ArcGIS Hub answers with a server error, or not at all, is made again after a pause; three of them in a row end the download with what ArcGIS Hub said last. The file is on hub.arcgis.com, or on the layer's own map or feature service, where an ArcGIS Online service keeps the files it makes. Curio downloads it from those two places only, and says so when ArcGIS Hub names a file anywhere else, such as another service on the same server. An ArcGIS Hub item that is no layer of a map or feature service has no file to make, and a Dataset Finder's card offers no **Download** of it.
- **A restart loses it.** A download still running when the server restarts is lost, and its row shows it as failed. Start it again.
- **Downloading again.** A row marked **In your Data Catalog as CSV** has been downloaded in that format; picking CSV offers **View dataset**, and nothing is fetched again, while another format still downloads. A download narrowed by an area is held for that area: the same answers again fetch nothing and keep the dataset you have, and another area downloads again. A file you downloaded by hand and imported from a Dataset Finder row counts too: a download and a hand import of the same bytes are one dataset, whichever arrived first.
- **Formats.** CSV, GeoJSON, JSON, Parquet, and GeoTIFF, narrowed by what each portal offers. A GeoTIFF download that is not a TIFF file is refused.
- **Size.** 1 GiB at most, or what the operator sets with `curio.py --discovery-max-download-mb`. A source may set a lower limit, which its **View details** shows as **Max download**. For an archive, the limit is on the download, not on what it unpacks to.
- **Archives.** A `.zip` or a `.gz` is unpacked, and what it holds lands in your Data Catalog:

  | The archive holds | It lands as |
  |---|---|
  | One file, gzipped (`wac.csv.gz`) | That file (`wac.csv`) |
  | One data file (CSV, GeoJSON, JSON, Parquet or GeoTIFF), with documentation such as `.txt`, `.pdf`, `.xml` or `.html` files beside it | That file. The documentation is left out |
  | A shapefile: its `.shp`, `.dbf` and `.shx`, and its `.prj` and `.cpg` when there are | One GeoParquet dataset, in EPSG:4326 |
  | A GTFS feed: `stops.txt` and another GTFS table, such as `routes.txt`, at the archive's root or in one top folder | One group, named after the download, with a dataset for each table: `stops` as points, `shapes` as one line per `shape_id`, and every other table (`routes`, `trips`, `stop_times`, ...) as a table. Every column is text, so ids keep their leading zeros, except the coordinates, `stop_sequence` and `shape_pt_sequence`, which are numbers. A stop without coordinates keeps its row, with no point |

  Anything else is refused, and the message names what the archive holds: several data files, for example, or none. A `.tar`, `.tgz`, `.7z`, `.bz2` or `.rar` archive is refused, before it is downloaded when its link or the server says what it is. An archive may hold at most 1,000 files and unpack to at most 4 GiB. A file in it of more than 1 MiB that expands to more than 200 times its compressed size, a link, a file whose path leads outside the archive, and an archive inside the archive are refused.

When a download fails, the row says why in the server's own words, for example that an archive holds several data files or that the file is larger than the limit.

### Downloading from OpenStreetMap

- **Autark loads it,** with the same code an Autark map uses. **Buildings**, **Roads**, **Parks**, **Water** and **Surface** (the land inside the area) are Autark's layers. One layer lands as one GeoJSON dataset, in EPSG:4326. **All layers** lands as one group, a dataset for each layer the area has features in, as an uploaded `.osm.pbf` lands as a group. An uploaded `.pbf` gives GDAL's layers (points, lines, multipolygons); a download gives Autark's.
- **Points of interest and Features by tag.** They load the nodes, ways and multipolygon relations with any of their tags: for **Points of interest**, `amenity`, `shop`, `tourism`, `leisure`, `office`, `craft`, `healthcare` or `historic`, with any value; for **Features by tag**, the tags you enter in **Tags**, each `key=value`, or `key=*` for the key with any value. They land as one group of up to three datasets, **points**, **polylines** and **polygons**, a dataset for each that has features.
- **What a row is.** Each row but the surface's is one OpenStreetMap node, way or relation. Every tag it has is a column, named as OpenStreetMap names it (`name`, `building:levels`, `highway`), and `osm_type` (`node`, `way` or `relation`) and `osm_id` name it on openstreetmap.org. A points row is a node; a polylines or polygons row is a way or a multipolygon relation. A building of several parts is one row per part. `building_id` groups the parts of a building, as an Autark map draws them as one building: a part shares it with its building, the parts an OpenStreetMap building relation names share one, and separate buildings that share a wall, such as row houses, share one too. Each row's own building is its `osm_id`. **Surface** rows have no tags and no `osm_id`.
- **Numbers.** These tags are numbers, in metres for a length and kilometres per hour for a speed: `height`, `min_height`, `roof:height`, `building:height`, `width`, `est_width`, `maxheight`, `maxwidth`, `maxlength`, `ele` and `depth` (metres); `maxspeed`, `maxspeed:forward`, `maxspeed:backward` and `minspeed` (km/h); and the counts `building:levels`, `building:min_level`, `building:levels:underground`, `roof:levels`, `levels`, `min_level`, `lanes`, `lanes:forward`, `lanes:backward`, `lanes:both_ways`, `layer`, `capacity`, `seats`, `beds`, `rooms` and `building:flats`. A value in another unit is converted and rounded to two decimals (`km`, `mi`, `nmi`, `ft`, feet and inches, `mph` and `knots`): `40 ft` is 12.19, `12'6"` is 3.81 and `30 mph` is 48.28. A plain number, or one in metres or km/h, is kept as written: `12.346` is 12.346, `12 metres` is 12 and `1e3` is 1000. A value that is not one number, such as `maxspeed=none` or `building:levels=3;4`, is empty. Every other tag is text, as OpenStreetMap has it. An Autark node's OpenStreetMap layers hold the same numbers.
- **The area.** A box of at most 25 km², or named areas, held to the same 25 km² for the box around them. Named areas go by OpenStreetMap's names, which are in the local language: **Within** shows the place under its OpenStreetMap name (Cologne as Köln), **Find areas** searches inside it, and the download sends those names. A place in **Within** with no boundary in OpenStreetMap stops **Download** with a message naming it, and an area name with no boundary fails with a message naming it. Roads, parks and water are cut at the area's outline, and so are the lines and polygons of **Points of interest** and **Features by tag**, whose points outside it are left out. On a coast the area is its land: the sea is left out when OpenStreetMap's coastline around the area is complete, and lakes and rivers stay in **Water**. A building that crosses the edge is kept whole, every part of it, and a building outside the area is left out.
- **Time.** A download can take minutes: Autark waits for a free slot on OpenStreetMap's Overpass service before each request, pauses between requests, and fetches buildings in four parts. A download that takes more than 15 minutes, or comes to more than 512 MiB of GeoJSON, is stopped and says so.
- **On an Autark map.** The Data Loading node a layer makes on the canvas names the layer (`gdf.metadata = {"layerType": "buildings"}`), so an Autark map it feeds draws **Buildings** as buildings, raised to their height, and **Roads**, **Parks**, **Water** and **Surface** in their own colours.

What each layer holds:

| Layer | Rows | Shape |
|---|---|---|
| **Buildings** | Ways and relations tagged `building` or `building:part`, except sheds, garages, carports, huts, kiosks, toilets, service buildings, transformer towers, sties and containers, and parts tagged `location=underground` | Areas |
| **Roads** | Ways tagged `highway`, except footways, cycleways, steps, pedestrian streets, platforms, elevators, raceways, roads that are proposed, under construction or abandoned, and ways tagged `area=yes` | Lines |
| **Parks** | Ways and relations tagged `leisure` park, playground, dog park or recreation ground; `landuse` wood, grass, forest, orchard, village green, vineyard, cemetery or meadow; or `natural` wood, grass, grassland, forest, scrub, heath or meadow | Areas |
| **Water** | Ways and relations tagged `natural` water, wetland, strait or spring, or `water` pond, reservoir, lagoon, stream pool, lake, pool, canal or river | Areas |
| **Surface** | The land inside the box, or inside the named areas' outline | Areas |
| **Points of interest** | Nodes, ways and multipolygon relations tagged `amenity`, `shop`, `tourism`, `leisure`, `office`, `craft`, `healthcare` or `historic` | Points, lines and areas |
| **Features by tag** | Nodes, ways and multipolygon relations with any of the tags entered | Points, lines and areas |

A way that is tagged as an area but does not close is a line. In **Points of interest** and **Features by tag**, a way that closes is an area unless it is tagged `area=no`, or is a `highway`, `barrier`, `railway` or `waterway` without `area=yes`; then it is a line.

### Downloading from Overture Maps

- **The latest release.** Each download reads the release Overture's catalog names as its latest. The dataset's description names the release and its license.
- **Only what the area needs.** Overture publishes each feature type as GeoParquet files, each with the box it covers. Curio reads the footers of the files whose box meets the area, then only their row groups whose box meets it, one request each.
- **What a row is.** One Overture feature whose bounding box meets the area, with every column Overture gives it, named as Overture names it. Nested columns such as `names` and `sources` stay nested. **Road segments** keeps the segments whose `subtype` is `road`. A feature that crosses the edge is kept whole.
- **The area.** A box of at most 100 km². A download that would read more than 512 MB of Overture's files is refused before any row is read, and says so.
- **On an Autark map.** **Buildings** and **Road segments** name their layer (`df.metadata = {"layerType": "buildings"}`), so an Autark map draws them as buildings, raised to their height, and as roads.
- **Credit.** Buildings and road segments are ODbL 1.0; Overture says how to credit each theme at [docs.overturemaps.org/attribution](https://docs.overturemaps.org/attribution/).

### A GeoParquet file for an area

A Direct URL link to a `.parquet` file, and a bucket or Hugging Face row of `parquet` files whose manifest declares an `area`, take an **Area**. Leave it empty for the whole file.

- **Only what the area needs.** Curio reads the file's footer, then only its row groups whose box meets the area, one request each. The box of a row group comes from the file's box columns: the GeoParquet `covering` columns, or a `bbox` column like Overture's. A file without them has every row group read.
- **What a row is.** One row whose bounding box meets the area, with every column of the file. A feature that crosses the edge is kept whole. The dataset is GeoParquet, named after the file or row and the area unless you type a name.
- **Coordinates.** A file in another coordinate system is read with the area moved into it, and the dataset keeps the file's coordinate system.
- **Size.** What a download reads, footers and row groups together, may take up to the download limit, whatever the size of the file. A bucket row over the limit can be added for an area, and is refused whole.
- **Refused, with a message.** A `.parquet` file with no GeoParquet geometry, a server that does not send parts of a file, a link or row that does not take an area, and an area with no rows in it.

### Downloading street-level images

- **Mapillary.** A box of at most 25 km². Photos are taken from across the box, newest first, up to **Most images** (at most 1,000). Each one is CC BY-SA 4.0 and keeps its photographer in `creator`, so a figure made from them can credit each photo. Your token goes to Mapillary's API only, never to the hosts the photos come from.
- **Google Street View.** A box of at most 2 km². Curio asks Google for the panorama nearest each point of a grid with the **Spacing** you set, and keeps each panorama once, outdoor ones only unless you say otherwise. Then it downloads one image per panorama and heading. An image Google answers with its no-image placeholder is skipped. Your key is added to each request as Google's `key` parameter when the request is sent; the URLs a dataset records never hold it. The images are kept in your Data Catalog like any other download. Google's terms allow storing only panorama IDs, so check them before you keep the images.
- **Both** land as a collection of images whose files are copied to your Data Catalog store. Downloading again with the same answers fetches nothing and keeps the dataset you have. Such a collection does not offer **Cache files**, and a request to cache it is refused with *"`<title>` is already on this machine"*.
- **An image that cannot be fetched** is skipped, and the download keeps the rest. The message when the download finishes says how many could not be fetched, and so does the dataset's description on its Data Catalog card. When none can be fetched, the download fails.

### Aerial photos as map tiles

A **photo of tiles** is an aerial photo its service gives as map tiles: small square pictures on the grid web maps use, at zooms from coarse to fine.

- **Adding it** puts the whole photo in your Data Catalog as one row, and downloads nothing.
- **On a map.** An Autark map streams the tiles in view straight from the photo's service, in the browser of whoever opens the map. Curio downloads none of them and keeps none ([USAGE.md](USAGE.md#map-tiles-from-an-endpoint)). You can select tiles there for a node to read ([Select tiles on a map](USAGE.md#select-tiles-on-a-map)).
- **Address for maps**, on the photo's page in the Data Catalog, is the address a map asks the photo's service at, with a blank for each number of a tile, such as `{z}`, or for its edges, `{bbox-epsg-3857}`. **Copy** it to draw the photo on a map of your own.
- **Reading it.** A node's code names the tiles it reads, by a selection on a map, by a box or by their ids ([DATA-CATALOG.md](DATA-CATALOG.md#aerial-photos-as-map-tiles)). Before the node runs, Curio downloads the ones that are not here yet, and the node says how far that is: *Downloading Cook County Aerial Imagery 2025: 27 of 65 tiles (41%)*.
- **Once for everyone.** A downloaded tile is kept on the Curio machine for every account, for 7 days after its download. A node that names it in those days, yours or someone else's, downloads nothing. One that names it later downloads it again. The tiles that [example 41](examples/41-tile2net-south-loop-sidewalks.md) and [example 42](examples/42-west-loop-sidewalk-review.md) open with come with Curio, so a run of those downloads none.
- **Tiles downloaded**, on the photo's page in the Data Catalog, is how many of its tiles are on the Curio machine now, whoever's nodes read them, those that came with Curio among them. They do not count toward what your account may hold in cached files.
- **On a pip install**, the tiles that come with Curio are downloaded from GitHub, all of a photo's together, at a start with `--with-examples` or before the first run that needs a tile of that photo ([Installation from pip](USAGE.md#installation-from-pip)).
- **How many.** One run of a node reads at most 2,000 tiles, and you can download at most 20,000 new ones a day from one service. What a map shows counts toward neither. A node that needs more stops before it downloads any, and says how many it needs. Curio asks a service for at most 600 tiles a minute: a node that waits for the next minute says so after its count.
- **A service that is slow or down.** A map shows a gap where it gets no tile, and asks again after a timeout or a server error. A node stops and says how many tiles are missing: *Cook County Aerial Imagery 2025 did not give every tile: 42 of 65 are here, 23 are missing (503 Service Unavailable). Run this node again in 2 minutes to ask only for the missing ones.*
- **The terms.** The dataset's description ends with the source's license as its manifest gives it, and the credit to give. Cook County and New York State name no license: the description quotes what each says of its data.

### Adding a model

- **What Curio runs.** Semantic segmentation models, as ONNX graphs or as Transformers checkpoints with safetensors weights. A model with only `.bin` weights is refused, since loading those runs code from the model; so is a model of another task, one whose `config.json` names no labels, and one larger than 2 GB. The row says why.
- **The files.** Curio downloads the model's files as they are at the commit the Hub lists, with its `config.json` and `preprocessor_config.json`, which say how to read an image and what each class is called. As it adds the model, it reads each of the two it needs up to 16 MiB: an add whose file is larger fails, saying so.
- **What lands.** A model package in your store: the model's files, and an **Image Segmentation** node that runs it, whose code loads the model by its id. The Model Catalog lists it under **Browse all**, and **Add to project** there adds it to a dataflow, with its node.
- **Libraries.** An ONNX model needs `onnxruntime`, and a Transformers model `torch`, `transformers` and `safetensors`, which Curio installs when the model is added, the way a node package's libraries install. When they do not install, the model is kept and the message says why. An account that may not install libraries cannot add a model.
- **Gated models.** A model whose page asks you to accept its terms downloads once you have accepted them on Hugging Face and saved your Hugging Face token.
- **Adding again.** A row says **In your Model Catalog** while your account holds the model package downloaded from it, and offers **View model**, which opens the model's details on the `/catalog/models` page (on the canvas, the Model Catalog drawer). Adding it again keeps the model you have.

### Adding from a storage source

- **Tables are copied.** One file lands as itself. A shapefile brings its `.dbf`, `.shx`, `.prj` and `.cpg` with it, in whatever letter case they are named, and lands as GeoParquet; a GeoPackage or OSM PBF lands as one dataset per layer, as an upload does. When it lands without layers it could not read, the message when the add finishes names them (the first ten, and how many others, when there are more), and adding the file again reads it again; a file whose add named no layer left out is held whole, even when some of its layers are missing from your Data Catalog: adding it again unchanged finds it already there, and once each dataset it made is deleted (**Delete** on its card in the Data Catalog drawer), adding it reads it again. A CSV declared with `options` is read with them and lands as Parquet. Several files land as one Parquet table, with a column per path field and a `source_file` column; a file's own column of the same name keeps its name, and the added one ends in `_from_path`. Geographic files land as one GeoParquet, in EPSG:4326, when they share a coordinate system. GeoPackage and PBF files are added one at a time, with `"datasets": "per-file"`.
- **JSON Lines tables** are read a line at a time into the rows their manifest declares, and land as Parquet with a column per path field and a `source_file` column, from one file or several. When lines are skipped, the message when the add finishes and the dataset's description say how many and why ([JSON Lines tables](#json-lines-tables)).
- **Collections are referenced.** The Data Catalog keeps an index; the files stay where the source keeps them, and nothing is written to the source. Deleting the collection deletes its index and never the files.
- **Adding again.** A row marked **In your Data Catalog** offers **View dataset** and **Add again**. **Add again** reads the row's files: when they changed, it adds a new dataset of them, which the row then holds; when they did not, you keep the dataset you have, and a message says so.
- **Narrowing.** Keeping only some values in the **Add** dialog, or picking files under **Files**, adds a separate dataset of just those files. The row stays offered whole.
- **A bucket's files, read in place.** On a deployment that mounts buckets, a public S3 bucket's files are read where they are, through its mount, as a folder's are: an add reads each video's duration, frame rate, size and codec, and each recording's sample rate and channels, from the file; every thumbnail, a video's poster and the player work at once; and each row's `path` is its file in the mount, which nodes open. The collection's details say *Read in place from `<host>`* and offer no **Cache files**, and nothing is copied into your account. When the bucket cannot be read, an add from it fails and says why, its details say why, and so do its videos' players and a node that loads it; its images' thumbnails are still drawn. Copies cached before the deployment mounted the bucket are not read, and go when the collection is deleted. A Hugging Face repository, an `http://` bucket and a bucket that takes your token are never mounted.
- **A bucket's files, cached.** Elsewhere, in a collection from a bucket or a Hugging Face dataset repository, each image and raster is indexed from its first 64 KiB, and a detail stored past them stays empty. Its videos and recordings are indexed by their path and size; once **Cache files** has copied them, their duration, frame rate, size and codec, or their sample rate and channels, are read from them. Thumbnails of its images and rasters are drawn on request; a video's or recording's appears once it is cached. Nodes read its files once **Cache files** has copied them to the Curio machine; until then a row's `path` is empty.
- **Caching limits.** **Cache files** copies files of up to 4 GiB each, or what the operator sets with `--media-cache-max-file-gb`, and up to 20 GB for your account in all, or what `--media-cache-max-gb` sets. A collection with a larger file, or with more than your account has room for, is refused before any file is copied, and the message names the files over the limit. To cache the others, pick them under **Files** and add them as a dataset of their own.
- **Size.** 4 GiB per file from a folder, and the download limit per file from a bucket, or for what an add for an area reads ([A GeoParquet file for an area](#a-geoparquet-file-for-an-area)); 512 MiB for a GeoPackage or PBF. A combined table takes up to 10,000 files, and 16 GiB from a folder or 2 GiB from a bucket. A row lists up to 200,000 matched files, or fewer when its source's manifest sets a lower limit, and a whole listing up to 2,000,000, all its rows' together. A listing of a bucket reads the files of up to 10,000 folders, and a bucket or a Hugging Face repository lists one folder in up to 400 pages. A Hugging Face listing stops at a page whose next page is not at the source's address. A listing of a folder on the Curio machine reads 32 levels of folders below the folder its resources share. The page says when a source holds more than it lists, and which of these limits it met; of folders below those 32 levels, it says how many it skipped and names the first. Adding a row with more files than its limit is refused: pick files under **Files**, or narrow it in the **Add** dialog when its row offers **Add to Data Catalog**. Adding a row in more folders than a listing reads, with a folder past its pages, with a listing that stopped before its last page, or that may have files in a folder below those 32 levels, is refused too, and says which. So is adding a collection when the listing of its metadata table met one of these limits.
- **Rows that cannot be added.** A row over one of these limits, a shapefile without its `.dbf` or `.shx`, and GeoPackage or PBF files declared as one table say why under the row's name, and **Add to Data Catalog** is off. A row of several files still offers **Files**, to add some of them.
- **Publishing.** A collection cannot be published.

---

## 5. API tokens

Some sources take an API key. Mapillary and Google Street View need one. The City of Chicago portal and the Hugging Face sources answer without one, and a token raises your rate limit. A Hugging Face token also opens the gated and private repositories your account can read.

### Set a key, step by step

1. **Get the key** from the service. The key's form in API Settings links to where you get one (**Get a Mapillary access token**, for example), and so does the source's **View details**.
   - **Mapillary access token**: sign in at [mapillary.com/dashboard/developers](https://www.mapillary.com/dashboard/developers), register an application, and copy its **Client Token**. It starts with `MLY|`.
   - **Google Maps API key**: in the [Google Cloud console](https://developers.google.com/maps/documentation/streetview/get-api-key), create an API key and enable the **Street View Static API** for its project. Google bills its requests to you.
   - **Hugging Face token**: at [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens), create a token with read access.
   - **Socrata app token**: sign up at [evergreen.data.socrata.com](https://evergreen.data.socrata.com/signup) and create an app token.
2. **Open API Settings** from the top bar. On `/projects` and the catalog pages it opens the settings page; on the canvas it opens on the right side. A source's **Add yours in API Settings** (**Change it in API Settings** once a key is saved), in its details, opens API Settings on that key's form.
3. On the **API keys** tab, click **+** (**Add configuration**) at the end of the table's header.
4. In **Kind**, under **Data source**, choose the key's name. It lists the key of every source on this Curio that takes one: with the sources Curio ships, **Socrata app token**, **Hugging Face token**, **Google Maps API key** and **Mapillary access token**. The form says which sources use it.
5. **Paste the key** into the field and click **Save**. A line confirms it, for example *Saved the Mapillary access token.*
6. **Check the list and the card.** The key's row shows **Key saved** under its name. In the Discovery Catalog, the source's card reads **Token set** as soon as you save, also on a page that was already open, and its rows download.

### Your key and your account

A key belongs to your account, and is sent only to the sources that use it, each at its own address. A saved key's row ends with **x** (**Remove**) and a pencil (**Edit**), which replaces it. When whoever runs this Curio set one for everyone, the key is listed with **Set by this Curio** under its name, and adding the same key with **+** saves your own key, which takes its place for your account.

A guest on a Curio started with `--deploy` cannot save a token. Without `--deploy`, the shared guest saves one like any account, and everyone using that Curio shares it.

A source that takes a token shows its state on the card:

| Badge | Meaning |
|---|---|
| **Token set** | A token will be sent: yours, or the inherited one. |
| **Token optional** | The portal works without one; a token raises the rate limit. |
| **Token needed** | The portal will not answer without one. The card offers no **Browse datasets** until a token is set. |

Curio never shows a token's value, only whether one is set.

---

## 6. The Dataset Finder

The **Dataset Finder** agent can look beyond your Data Catalog: it searches these portals. In its own chat it searches them itself; when Solve or a build asks it for a node's candidates, Curio searches the portals for the node's goal and hands the Finder what they answered, with your Data Catalog and this catalog's endpoints. When the node names a dataset by an id your Data Catalog does not hold, the Finder is told that it holds no dataset by that id, and no more: when Solve or a build asks it, when another agent asks it in its chat, and in its own chat on the node. So is a node that names no dataset itself and loads one of the choices of a **Data** widget an input picks for, when your Data Catalog holds none of those choices: Solve or a build asks its Finder first, and the Finder is told so of the choices. When Curio could not read your Data Catalog, the Finder is told nothing of the kind.

Its candidate card, **Sources for** the node, lists your Data Catalog's datasets and external sources as one list, the row you can use most directly first: rows Curio downloads or adds, rows code can fetch, Data Catalog datasets the dataflow holds, other Data Catalog datasets, portal pages you download from by hand, then the rest, each kind by its fit. A row the Finder itself rates under a fit of 50 is not the data, only its context, and is not offered. Each row says where its data comes from and why it fits the node, and at most one warning: what keeps it from being used as it is. A portal page you download from by hand says **Manual download** and why, with **How to get it**, which opens the portal's own steps and **Import dataset**; a row whose download failed after you picked it, at once or once it outlasted the pick, says **Download failed** and why, such as *Download failed: hub.arcgis.com answered 404*, has no **Download** any more, and the node waits for another pick; a link that answered an error says what it answered, such as *Answered 406: not usable as offered*; a link nobody could check says **Unverified: never checked**. An external row links to its page (**Portal ↗**) when Curio downloads it or its link answered Curio's check, and a Data Catalog row to its details (**View details**).

An external row Curio can download has a **Download** button: a resource of one of these portals that offers downloads, which the portal describes when the card is made; a link on one of these portals that names one of its datasets and asks for nothing more, such as a Socrata `/resource/<id>.json` link, which downloads the whole dataset, in the link's format, through the portal's own export; or another https link to a file in a format Curio downloads, which goes through Direct URL as it is, a portal link with a query, such as a filter, among them. A link to a dataset's page whose portal confirms the dataset, but whose page answers no check, as a portal that turns robots away answers, is no link the agents fetch; its **Download** stays when its portal confirms the dataset. **Download** is this catalog's own download: the same job, which keeps going after you close the chat, and the resource shows one download on the card and on this catalog's page. The dataset it lands becomes the node's source.

On a data-loading node, the card is named for the node, and **Use this source** records the rows you select as its source; the same card is in the chat whose Solve or build asked for the candidates, such as the Dataflow Builder's, where **None fits? Ask its Dataset Finder** opens the Finder's chat (see [Solve](AGENT-CATALOG.md#solve)). The pick also sets the node's **Data** widget, and the id in its goal that sent it to the card, to the Data Catalog dataset you picked, so the node names what it loads; another dataset of your Data Catalog that it names stays, and so do the choices of a **Data** widget an input picks for. The node's code loads every dataset you pick for it that your Data Catalog holds: when code an agent writes for it in a Solve, a build, a row's **Solve** or **Solve this node** leaves one out, the agent writes it again, told which, and **Solve this node** does so with code the node held before it too. A pick made while a Solve that builds the node runs, or **Solve this node** runs on it, gets into the node's code once that Solve ends, when the node's Node Builder writes it, or, when Solves and tries in the background are at their limit then (see [Solve](AGENT-CATALOG.md#solve)), once one of them ends, the card saying which it waits for; when that build cannot start, the card says why. Datasets picked for several **Data** widgets go one to each, in the order you ticked them, a row whose download outlasts the pick among them: its widget, and its id in the goal, keep what they held until the download lands. A widget takes, while one is left, a dataset you picked that no other **Data** widget of the node holds, a widget an input picks for aside, so a dataset you pick that another widget holds already is named in the goal with the datasets you pick beyond the widgets; once none is left, each of several widgets that held what sent the node to the card takes the first dataset you picked that a **Data** widget beside them holds, else keeps its id, and a node's one **Data** widget, or the one widget of several that held what sent it to the card, takes the first, at the pick as when a download fails. A widget no pick is left for keeps its id, and the goal names what each widget holds, so two widgets that held one id are both named where the goal wrote it, and where the goal writes that id once for each of them, each place names its own widget's. Datasets you pick beyond the widgets are named in the goal after the last widget's, where the goal writes that widget's id, once no download of the pick runs, as a node's one **Data** widget's id in the goal names every dataset you pick. An id reads the same with its version (`@1`) or without. When a download fails, its widget takes a pick left that no other **Data** widget holds or waits for, else, as at the pick, the first pick left that a **Data** widget beside the widgets the picks went to holds, else keeps its id, and every other widget keeps its own; a node's one **Data** widget, or the one widget of several that held what sent it to the card, takes the first pick left that no other **Data** widget holds, else the first pick left, and its id in the goal names every pick left. When Curio could not read your Data Catalog at the pick, it sets only a node's one **Data** widget, and leaves its goal as it was. A download that lands after the pick is named so on its own widget once it lands, unless you changed the node's code or **Data** widget meanwhile. **Use this source** on a row Curio downloads downloads it as **Download** does and adds it to the dataflow: a resource of one of these portals is named as the portal names the dataset, and a link that goes through Direct URL keeps its file's name; the card's *Recorded* line then names the portal it came from, such as *(City of Chicago Data Portal)*. When that download fails, the row is no source of the node: picked alone, it leaves the card open, saying why under **Use this source**, and the node waits for another pick. A download that lands after the pick has waited for it joins the dataflow when the account that holds the download next starts a Solve, **Solve this node**, a build or a row's **Solve**, or applies an editor's request, and the chat says so when the dataflow would not take it. An applied download proposal downloads it too. **Use this source** on a Data Catalog row the dataflow does not hold adds that dataset to the dataflow, as **Add to project** does. An editor the owner invited asks the owner instead, for a dataset of the owner's own Data Catalog or one the editor imported too, and the pick waits for the owner to add it from the requests in the Data Catalog's drawer, where her card names the loader. Her Apply builds nothing: the pick names the button that builds the loader once she adds it, the plan's **Resume**, or **Build & validate plan** (a **Step** after a Step) when the plan's line holds no **Resume**, the row's **Solve** or **Solve this node**, and it is there then. Elsewhere, selecting rows writes a confirmation into the chat for you to send, naming them in the order you ticked them. A download the agent proposes appears as a review card, and nothing is downloaded until you apply it. The card shows the portal's own name, format and size for the resource, and an applied download lands in your Data Catalog like any other.

An external source Curio has no connector for goes to **Node Builder**, which writes code to fetch it.

An endpoint, such as an aerial photo, is a row of the card too, when the area it covers holds your place. It has **Add to Data Catalog** where another row has **Download**: it, **Use this source** and an applied proposal add the endpoint, which downloads nothing.

The Dataset Finder does not list, search or propose storage sources, nor what a service gives only for an answer of yours, such as an area: you add or download these from this catalog's pages.

To add the Dataset Finder to a dataflow, see the [Agent Catalog](AGENT-CATALOG.md).

---

## 7. Importing, publishing, and sharing

Sources are not imported, published, or shared from the app. They ship with the deployment, or the operator adds one by adding its folder (see [part 8](#8-the-manifest) and the [operator notes](#operator-notes)), and every user on the install sees the same sources. On your own machine you are the operator: to list a folder of your own, write a manifest for it in `.curio/discovery/`.

What you download is yours, like any imported dataset. To offer it to everyone on the install, publish it from the Data Catalog ([DATA-CATALOG.md part 6](DATA-CATALOG.md#6-importing-publishing-and-sharing)).

---

## 8. The manifest

[`docs/schemas/discovery-source.v1.json`](schemas/discovery-source.v1.json) is the full reference for a source's `manifest.json`. The shipped sources in [`discovery/`](../discovery/) are the canonical examples.

| Field | Required | What it declares |
|---|---|---|
| `id` | Yes | `source.<publisher>.<source>`: three to six dot-separated lowercase segments, naming who publishes it. |
| `name` | Yes | What the card says. |
| `version` | Yes | The manifest's own version string. |
| `compatibility.major` | | Defaults to 1. Together with `id` it forms the folder name. |
| `description`, `publisher`, `homepage`, `license`, `tags` | | Shown on the card and in the details. |
| `credit` | | How the publisher asks to be credited, in its own words: one line of at most 300 characters, such as `Cook County GIS 2025 Imagery`. |
| `icon` | | A `.png` file in the source's folder, at most 256 KiB. Without one, the card shows the catalog's source glyph. |
| `downloadOnFirstUse` | | For a source that ships with Curio, `["tiles"]` leaves the zips of its photos' tiles ([Request sources](#request-sources)) out of the pip package, and a pip install downloads a photo's zip from GitHub at a start with `--with-examples` or before the first run that needs a tile of that photo. It names nothing outside `tiles`. |
| `provider.type` | Yes | A portal: `socrata`, `ckan`, `arcgis`, `wfs`, or `direct`. Storage: `folder`, `s3`, or `huggingface`. A service: `autark-osm`, `mapillary`, `google-streetview`, `overture`, or `request`, a photo its service gives as map tiles, which the pages show as an **Endpoint** ([Request sources](#request-sources)). A model source: `huggingface-models`. |
| `provider.baseUrl` | Yes, except for `direct` and `folder` | The portal's https address, the bucket's endpoint, or `https://huggingface.co`, with no trailing slash. `https://overpass-api.de` for `autark-osm`, where Autark sends its requests; `https://graph.mapillary.com` for `mapillary`; `https://maps.googleapis.com` for `google-streetview`; `https://stac.overturemaps.org`, Overture's catalog, for `overture`; for `request`, the service's address, which every request goes to or under. |
| `provider.root` | For `folder` | The folder, as an absolute path. A source shipped in `discovery/` may give one relative to the repository. |
| `provider.options` | | Settings for that software: the API path, `landingBase` for a CKAN portal whose pages live on another host, `prefix` for a bucket, `repo` and `revision` for a Hugging Face dataset repository, `imageHosts` for `mapillary` (the hosts its images come from; a domain covers its subdomains), `dataHosts` for `overture` (the hosts its GeoParquet files are read from), and `pipelineTag` and `node` for `huggingface-models`: the Hub task searched, `image-segmentation` by default, and the node a model it adds gets, a template of the Node or Model Catalog as `<packageId>/<templateId>`. That template's code, which must ship as its `source`, becomes the model's node with its `curio_load_model` call naming the model, and the model's package names the packages that template's package names in `dependencies.packages`, so adding the model adds them too. `source.huggingface.models` names DDRNet23-Slim's Image Segmentation, which calls the Segmentation package's `segment_images`. |
| `auth.mode` | | `public`, `optional-token`, or `required-token`. |
| `auth.secretId`, `auth.scheme` | With a token | Which key to send, and how. Sources that send the same key name the same `secretId` (both Hugging Face sources send `huggingface.token`), and API Settings shows one row for it, which a source with a new `secretId` adds. `scheme` is `header` (the default) or `query`, for an API that documents no other way. |
| `auth.headerName`, `auth.valuePrefix` | With `header` | The header, and what comes before the credential in it (`Bearer ` for Hugging Face, `OAuth ` for Mapillary). |
| `auth.paramName` | With `query` | The query parameter, `key` for Google. It is added when a request is sent, and no URL Curio records holds it. |
| `auth.label` | | What API Settings calls the key, such as `Mapillary access token`. The `secretId` when absent. |
| `auth.helpUrl` | | Where a user gets a key. Shown in the details and in the key's form in API Settings. |
| `auth.placeholder`, `auth.note` | | What the key's empty field in API Settings shows, and a sentence under it. |
| `auth.operatorDefault` | | `true` lets whoever runs this Curio set one key every account inherits until it saves its own (see the [operator notes](#operator-notes)). |

Sources that send the same key declare its `label`, `helpUrl`, `placeholder`, `note` and `operatorDefault` the same way.
| `capabilities.search`, `describe`, `download` | | What the portal supports. All default to true. |
| `capabilities.formats` | | A portal only: the formats it may deliver, from the five Curio downloads. A storage or service source's formats follow from its resources, and a manifest of either that declares them is refused. |
| `capabilities.maxDownloadBytes` | | A download limit for this source, below the server's (1 GiB unless `--discovery-max-download-mb` sets another). A larger value is read as the server's. |
| `capabilities.allowOffBaseDistributions` | | Lets a download come from a host other than `baseUrl`, for a CKAN portal whose files live on each publisher's own site. Off by default. |
| `limits.requestsPerMinute` | | Requests per minute to a portal, per user. Default 30. A storage source's requests are not counted. |
| `limits.maxFiles` | | A storage source: how many matched files one of its rows lists and adds at once. Default and most 200,000. A whole listing holds at most 2,000,000 files, all its rows' together. |
| `limits.tilesAtOnce`, `limits.tilesPerMinute`, `limits.tilesPerRun`, `limits.tilesPerDay` | | A `request` source: how many tiles its service is asked for ([Request sources](#request-sources)). |
| `resources` | For storage and services | What a storage or service source offers, below. |
| `parameters` | | What a download asks, below. A resource's own `parameters` replace the source's entries with the same `id`. |

### Parameters

Each entry of `parameters` is one question the **Download** dialog asks, and the server checks every answer against it.

| Field | What it declares |
|---|---|
| `id` | What the answer is called. A source may declare only the ids its provider reads: `area` for `socrata`, `wfs` and `autark-osm`, and `tags` for one `autark-osm` resource at a time, declared on that resource and required; `area`, `captured`, `imageType`, `size` and `maxImages` for `mapillary`; `area`, `spacing`, `headings`, `fov`, `pitch`, `size`, `outdoorOnly` and `maxImages` for `google-streetview`; `area` for `overture`, `direct`, `s3` and `huggingface`, where only a GeoParquet link or a `parquet` table row asks it; none for the others. |
| `type` | `area`, `dateRange`, `choice` (one, or several with `multiple`), `number`, `integer`, `boolean`, `text` (with a `pattern`), `url` (https), or `tags` (1 to 16 OpenStreetMap tags, each `key=value` or `key=*`, in any order). |
| `label`, `description` | What the dialog says. |
| `required` | Whether the download needs an answer. |
| `default`, `min`, `max`, `step`, `unit`, `options` | A number's range and a choice's options. |
| `accepts` | For an `area`: `box`, `names`, or both. `socrata`, `wfs`, `mapillary`, `google-streetview`, `overture`, `direct`, `s3` and `huggingface` take a box; `autark-osm` takes both. |
| `maxAreaKm2` | For an `area`: the largest box, in km². |
| `suggestions` | For `tags`: OpenStreetMap keys the field offers as you type, such as `amenity` or `shop`. |

A Socrata dataset takes an area when it has a point, location, line or polygon column, and keeps the rows inside the box. A WFS layer takes it as its `bbox`.

### Resources

A service's `resources` say what it can be asked for: each has an `id`, a `name` and `description`, and a `kind`. A `table` resource has `format` `geojson`, or `parquet` for `overture`; an `images` resource lands as a collection. For `autark-osm`, each has one of: `options.layers`, the Autark layers it loads (`buildings`, `roads`, `parks`, `water`, `surface`); `options.tags`, the tags whose features it loads, each `key=value` or `key=*`; or a required `tags` parameter, the tags a person enters. For `mapillary`, `options.endpoint` is `images` for an `images` resource and `map_features` for a table. For `overture`, `options.theme` and `options.type` name the feature type as Overture's catalog does (`buildings` and `building`, `transportation` and `segment`), `options.subtype` keeps one subtype of it, and `options.layer` is the Autark layer an Autark map draws it as. For `request`, each is a `rasters` resource with a `request` and no `options` ([Request sources](#request-sources)). A service resource has no `path`. A model source declares no resources: its models are found by searching it.

A storage source's `resources` say how its files are organized. `provider` says where they are.

| Field | Required | What it declares |
|---|---|---|
| `id` | Yes | Unique in the source. |
| `name`, `description` | `name` | What the row says. |
| `kind` | Yes | `table`, or a collection: `rasters`, `frames`, `images`, `videos`, `media` (images and videos together), `audio`, or `files` (files of any type, which Curio does not read or preview, for node code to open from each row's `path`). |
| `path` | Yes | Which files belong to it, as a path template relative to the folder, bucket prefix or repository. |
| `format` | For `table` | `csv`, `json`, `jsonl`, `geojson`, `parquet`, `gpkg`, `shp`, or `pbf`. A `jsonl` file holds one JSON object per line ([JSON Lines tables](#json-lines-tables)). |
| `datasets` | | How it adds: `one` dataset of every matched file (the default), `per:<field>` for one per value of a path field, listed as one row each, or `per-file`, for tables and rasters only. A row of a time field is named by its time down to the finest unit the field's format writes: `2025-07` for `{month:%Y_%m}`. |
| `extensions` | | The file extensions it takes. A collection's follow its kind: images and frames take jpg, jpeg, png, webp, gif, bmp, tif and tiff; videos mp4, mov, m4v, webm, mkv and avi; media both; audio wav, flac, mp3, ogg, opus, m4a, aiff and aif; rasters tif, tiff and jp2; files every file its path matches. A table's follow its format: geojson and json for `geojson`, jsonl and ndjson for `jsonl`, the format's own for the others. |
| `options` | | For a CSV table: `delimiter` and `header`; a table read with them lands as Parquet. For a JSON Lines table: `parse`, `columns` and `unpack` ([JSON Lines tables](#json-lines-tables)). |
| `fps` | | For `frames`: frames per second. A frame's `t_s` is its number over it. |
| `time` | | For a collection: the path field that is each file's time, as `recorded_at` for audio and `taken_at` for the other kinds. A date or time field is read as written, or with `{"capture": "<field>", "timezone": "America/Chicago"}` as a local time in that IANA time zone, converted to UTC. A whole number is a time as `{"capture": "<field>", "unit": "ns"}`: seconds (`s`), milliseconds (`ms`) or nanoseconds (`ns`) since 1970, in UTC. The field's own column keeps what the path says. |
| `metadata` | | For a collection: a CSV, Parquet or JSON table of up to 256 MiB, in the same source, joined onto its rows, as `{"path": ..., "on": ...}`, where `on` is `file_name`, `frame`, or a path field. Its `lat` and `lon` (or `latitude` and `longitude`) columns give a file its position. |

**Path templates.** A template matches each file's path:

| Part | Matches |
|---|---|
| `{name}` | Part of one folder or file name, as text. |
| `{name:int}` | A whole number. |
| `{name:date}` | A date written `2024-05-01`. |
| `{name:%Y%m%d_%H%M%S}` | A time, in the format it is written in, with `%Y`, `%y`, `%m`, `%d`, `%j`, `%b`, `%H`, `%M`, `%S`, and `%f` for a fraction of a second of 1 to 6 digits (`016` is 16 milliseconds). |
| `*` | Anything within one folder or file name. |
| `**` | Any number of folders. |

Each named part becomes a column of the dataset and a field the **Add** dialog can narrow by. For `frames`, `{sequence}` and `{frame:int}` name the sequence and the frame number; without `{sequence}`, a frame's folder is its sequence. Some names are taken by a collection's own columns (`path`, `name`, `kind`, `bytes`, and the like). A manifest that uses one is not listed, and the source's page gives the reason.

**A time in a path.** Snapshots named by when they were taken, in nanoseconds since 1970, and walks in folders named by their start in Chicago:

```jsonc
{ "id": "snapshots", "name": "Crossing snapshots", "kind": "images",
  "path": "{crossing}/images/{month:%Y_%m}/{ns:int}-snapshot.jpg",
  "time": { "capture": "ns", "unit": "ns" } },
{ "id": "walks", "name": "Walk videos", "kind": "videos",
  "path": "chicago/west-loop/{began:%Y-%m-%d-%H-%M-%S-%f}/video.mp4",
  "time": { "capture": "began", "timezone": "America/Chicago" } }
```

`W042/images/2025_07/1752710404341667481-snapshot.jpg` gets the `taken_at` 2025-07-17 00:00:04.341667481, and the walk in `2026-10-26-16-03-17-016` 2026-10-26 21:03:17.016, both in UTC. `ns` stays a number, and `began` the local time. A local time the clocks show twice, when they go back, is read as the first of the two; one they skip, when they go forward, is read with the offset from before the change.

The example storage source's manifest, with one resource per use case (abridged):

```jsonc
{
  "id": "source.curio.example-storage", "name": "Example storage", "version": "1.0.0",
  "compatibility": { "major": 1 },
  "provider": { "type": "folder", "root": "docs/examples/data/storage" },
  "auth": { "mode": "public" },
  "resources": [
    // A folder of CSV files, by sensor and day: one table.
    { "id": "air-quality", "name": "Air quality readings", "kind": "table", "format": "csv",
      "path": "air-quality/{sensor}/{day:date}.csv" },
    // Different files in one folder: a resource each.
    { "id": "roads", "name": "Roads", "kind": "table", "format": "shp", "path": "city/roads.shp" },
    { "id": "parks", "name": "Parks", "kind": "table", "format": "geojson", "path": "city/parks.geojson" },
    // Orthorectified images, by year.
    { "id": "orthos", "name": "Drone orthoimagery", "kind": "rasters",
      "path": "orthos/{year:int}/{tile}.tif" },
    // Video frames, with a telemetry file.
    { "id": "dashcam", "name": "Dashcam frames", "kind": "frames", "fps": 10,
      "path": "dashcam/{date:date}/{sequence}_{frame:int}.jpg",
      "metadata": { "path": "dashcam/{date:date}/telemetry.csv", "on": "file_name" } },
    // Photos and videos.
    { "id": "survey", "name": "Street survey", "kind": "media", "path": "survey/{year:int}/**/*" },
    // Audio recordings, timed by their file names.
    { "id": "noise", "name": "Noise recordings", "kind": "audio", "time": "recorded",
      "path": "noise/{sensor}/{recorded:%Y%m%d_%H%M%S}.wav" }
  ]
}
```

A bucket or a Hugging Face dataset repository is declared the same way, with the templates matching object keys:

```jsonc
{ "provider": { "type": "s3", "baseUrl": "https://sentinel-cogs.s3.us-west-2.amazonaws.com",
                "options": { "prefix": "sentinel-s2-l2a-cogs/16/T/DM/2024/7/" } },
  "resources": [ { "id": "previews", "name": "True-color previews", "kind": "rasters",
                   "path": "{scene}/L2A_PVI.tif" } ] }
```

Curio reads public S3 buckets, and Hugging Face dataset repositories, with your token for one that needs it. It does not sign S3 requests, reach buckets on a private network, or read images stored inside Parquet files.

[`discovery/ICONS.md`](../discovery/ICONS.md) records where each shipped icon came from. Replacing or removing one is a PNG and a manifest line.

### Request sources

A `request` source is a photo its service gives as Web Mercator map tiles. The pages show it as an **Endpoint**. Each of its resources is a `rasters` resource with a `request`: the request that asks for one tile. Its `description` says what the photo covers, and its row on the page goes on from there: *Adding it downloads nothing: maps stream it straight from its service, and a node downloads only the tiles it reads.* **Add to Data Catalog** adds the photo as a dataset of one row and asks its service for nothing. The photo of another place is another manifest, and needs no code.

A service is told which tile it is asked for in one of two ways, and a manifest writes the one its service understands. Maps draw both, and nodes read both:

- **By the tile's sides**, a service that cuts any box out of its photo: an ArcGIS image or map service, or a WMS. The photos of Cook County, Rio de Janeiro, New York State, the Netherlands and France are asked for this way.
- **By the tile's numbers**, its zoom, column and row, a service that has the tiles ready. The USGS's photos are asked for this way.

Cook County's aerial photo, by its tiles' sides (abridged):

```jsonc
{
  "id": "source.cookcounty.aerial-imagery-2025", "name": "Cook County Aerial Imagery 2025",
  "provider": { "type": "request",
                "baseUrl": "https://gis.cookcountyil.gov/imagery/rest/services/CookOrtho2025/ImageServer" },
  "auth": { "mode": "public" },
  "limits": { "tilesAtOnce": 4, "tilesPerMinute": 600, "tilesPerRun": 2000, "tilesPerDay": 20000 },
  "resources": [ {
    "id": "photo", "name": "Cook County aerial photo 2025", "kind": "rasters",
    "request": {
      "path": "exportImage",
      "query": { "bbox": "{tile.west},{tile.south},{tile.east},{tile.north}", "bboxSR": "3857",
                 "imageSR": "3857", "size": "{tile.size},{tile.size}", "bandIds": "0,1,2",
                 "format": "jpgpng", "f": "image" },
      "returns": "tiles",
      "tile": { "size": 256, "zoom": 19, "minZoom": 8, "maxZoom": 20,
                "bounds": [-88.2942, 41.4410, -87.4912, 42.1782] }
    }
  } ]
}
```

The tile at zoom 19, column 134528 and row 194864, in downtown Chicago, is asked for at `.../ImageServer/exportImage?bbox=-9754587.801641%2C5142606.825998%2C-9754511.364613%2C5142683.263027&bboxSR=3857&imageSR=3857&size=256%2C256&bandIds=0%2C1%2C2&format=jpgpng&f=image`.

The USGS's aerial photos, by their tiles' numbers (abridged):

```jsonc
{
  "id": "source.usgs.imagery", "name": "United States Aerial Imagery (USGS)",
  "provider": { "type": "request",
                "baseUrl": "https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer" },
  "auth": { "mode": "public" },
  "resources": [ {
    "id": "photo", "name": "United States aerial photo", "kind": "rasters",
    "request": {
      "path": "tile/{tile.z}/{tile.y}/{tile.x}",
      "returns": "tiles",
      "tile": { "size": 256, "zoom": 16, "minZoom": 0, "maxZoom": 16,
                "bounds": [-125.0, 24.4, -66.9, 49.4] }
    }
  } ]
}
```

The tile at zoom 16, column 18746 and row 25072, on the National Mall in Washington, is asked for at `.../USGSImageryOnly/MapServer/tile/16/25072/18746`.

| Field | What it declares |
|---|---|
| `path` | Where the request goes, under `baseUrl`: names of letters, digits, placeholders and `._~-` joined by `/`, none starting with a dot. Without it, the request goes to `baseUrl` itself. |
| `query` | The query's names and values, at most 32, sent in this order, each percent-encoded. A value may be empty, and may hold placeholders. Leave it out when the path says which tile. |
| `returns` | `tiles`: the answer is one tile, a JPEG or a PNG. Curio reads which from the answer's first bytes, whatever its Content-Type says, and refuses any other answer in the service's words: a JSON error's message, or an error page's text. It also refuses a picture of another size than `tile.size`, and one of more than 4 bytes a pixel. |
| `tile.size` | How many pixels wide and tall a tile is: 256 or 512. |
| `tile.zoom` | The zoom a node reads the photo at when its code names none. |
| `tile.minZoom`, `tile.maxZoom` | The coarsest and the finest zoom the service is asked for, whole numbers from 0 to 24, with `tile.zoom` between them. |
| `tile.bounds` | Where the photo lies: `[west, south, east, north]` in degrees, at most 180 east or west and 85.06 north or south. No tile outside it is asked for. |

`tile.bounds` is a box, so it may hold places the photo does not show. There a service may answer with a 404, which says that it has no tile there, or with a blank picture, which Curio keeps as the tile.

A placeholder is filled with a number of the tile asked for:

| Placeholder | What fills it |
|---|---|
| `{tile.west},{tile.south},{tile.east},{tile.north}` | The sides of the tile's box, in Web Mercator metres (EPSG:3857). All four stand together, in this order, and only once in a request. |
| `{tile.z}`, `{tile.x}`, `{tile.y}` | Its zoom, its column counted from the west and its row counted from the north. |
| `{tile.tmsy}` | Its row counted from the south, as a TMS service counts rows. |
| `{tile.size}` | `tile.size`. |

Together they say which tile it is: all four sides, or `{tile.z}`, `{tile.x}` and one of `{tile.y}` and `{tile.tmsy}`, never both.

A ready tile service takes a `path` and no `query`, such as `tile/{tile.z}/{tile.y}/{tile.x}` or `{tile.z}/{tile.x}/{tile.y}.png`. A WMS, as the Netherlands' and France's services are, takes a GetMap `query`: `{ "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetMap", "LAYERS": "<layer>", "STYLES": "", "CRS": "EPSG:3857", "BBOX": "{tile.west},{tile.south},{tile.east},{tile.north}", "WIDTH": "{tile.size}", "HEIGHT": "{tile.size}", "FORMAT": "image/jpeg" }`.

The source's `limits` say how many tiles its service is asked for. Each is a whole number, at least 1, that a manifest may lower and not raise:

| Limit | Default | What it counts |
|---|---|---|
| `tilesAtOnce` | 4 | The requests its host gets at one time. |
| `tilesPerMinute` | 600 | The requests its host gets in a minute. A redirect that stays on the host is part of the request it answers. |
| `tilesPerRun` | 2,000 | The tiles one run of a node takes, those downloaded before among them. |
| `tilesPerDay` | 20,000 | The new tiles one person downloads in a day. |

A `request` source needs no key (`auth.mode` is `public`), and neither it nor its resources take `parameters`.

`baseUrl`, `path` and `query` make the address its service is asked at. A map asks this address from the browser of whoever opens the map, so write no key in it, and check that the service lets browsers read its tiles: its answers carry `Access-Control-Allow-Origin`.

A zip beside the manifest, `tiles/<digest>.zip`, named by a digest of the photo's request, holds the photo's tiles that come with Curio. A node that reads one of them does not download it from the photo's service. The manifest's `downloadOnFirstUse` leaves the zip out of the pip package. `scripts/record_discovery_fixtures.py` writes the zip, for the shipped dataflows that its plan names for the photo.

### JSON Lines tables

A `table` of `"format": "jsonl"` reads files that hold one JSON object per line. Each line is a row, and its fields are the columns, unless the resource's `options` say otherwise:

| Option | What it declares |
|---|---|
| `parse` | Fields of a line that hold JSON as text, such as `"value": "{\"a\": 1}"`. Each is read as the JSON it holds, before anything else. |
| `columns` | The columns a line keeps: an object of names, each with the path to its value, or with `{"path": ..., "type": ...}` to give the column a type. |
| `unpack` | Lists or objects in a line whose items are the rows, outermost first. Each level has a `path`, from the level above, or from the line for the first level. It may name a `key`, a column that takes each item's name in an object or its position in a list, and `columns`, what a row keeps of each item. |

A path is keys joined by dots. A number picks an item of a list, as `bbox.0` does. A key may itself hold dots, as `meta.vsn` does: the longest key that is there is taken first. The empty path, `""`, is the item itself.

With `unpack`, a row holds only the columns the line and the levels name. An object or a list lands as its JSON text, and `NaN`, `Infinity` and `-Infinity` land as null. A column whose values are of several kinds, such as numbers and text, lands as text. A column name may not start with `__curio_`, and no two columns may share a name, whatever their case.

A column in a line's or a level's `columns` may take a `type`:

| `type` | Reads | Lands as |
|---|---|---|
| `timestamp` | ISO 8601 text with its offset: `2025-07-17T03:00:16.492384585+00:00`, `...Z`, `...-05:00` | A UTC time, to the nanosecond, with no time zone attached |
| `int` | A whole number, or text holding one | A 64-bit whole number |
| `float` | A number, or text holding one | A number |
| `bool` | `true` or `false`, or that text | True or false |
| `string` | Any value | Text; a number or an object as its JSON text |

A value its type cannot read, such as a time with no offset or `1.5` for an `int`, is left empty; a missing or null value is empty in any column.

A line is skipped when it is not a JSON object, when a `parse` field holds text that is not JSON, when a path `unpack` names holds no list or object in an item it reaches, or when the line is longer than 16 MiB. An empty list or object gives no row and skips nothing. When lines are skipped or values are left empty, the message when the add finishes and the dataset's description say how many and why, by reason and, for values, by column, with the first line each was met on. When no line gives a row, the add fails and says why.

A detection log, one row per detection:

```jsonc
{ "id": "detections", "name": "Detections", "kind": "table", "format": "jsonl",
  "path": "{crossing}/data/*_{year:int}_{month:int}.jsonl",
  "options": {
    // "value" holds the detections as JSON text.
    "parse": ["value"],
    "columns": { "timestamp": { "path": "timestamp", "type": "timestamp" },
                 "image_timestamp_ns": "value.image_timestamp_ns" },
    "unpack": [
      // One item per model, named by its key.
      { "path": "value.models_results", "key": "model",
        "columns": { "inference_time_seconds": "inference_time_seconds" } },
      // One row per detection of that model.
      { "path": "detections",
        "columns": { "class": "class", "confidence": "confidence",
                     "x0": "bbox.0", "y0": "bbox.1", "x1": "bbox.2", "y1": "bbox.3" } }
    ]
  } }
```

This line of `W042/data/W042_2025_07.jsonl`, shortened and broken over lines here:

```text
{"timestamp":"2025-07-17T03:00:25.101747549+00:00","name":"object.detections.all",
 "value":"{\"image_timestamp_ns\": 1752721225101747549, \"models_results\": {
   \"YOLOv5n\": {\"detections\": [{\"class\": \"person\", \"confidence\": 0.459, \"bbox\": [2176.9, 680.6, 2219.9, 809.8]}], \"inference_time_seconds\": 1.847, ...},
   \"YOLOv8n\": {\"detections\": [{\"class\": \"car\", \"confidence\": 0.313, \"bbox\": [1076.1, 605.0, 1140.4, 638.8]}], \"inference_time_seconds\": 1.897, ...},
   \"YOLOv10n\": {\"detections\": [], \"inference_time_seconds\": 1.902, ...}}}",
 "meta.vsn":"W042","meta.filename":NaN}
```

gives two rows, numbers rounded here, each followed by the path's `crossing`, `year` and `month` and by `source_file`. `timestamp` is a UTC time:

| timestamp | image_timestamp_ns | model | inference_time_seconds | class | confidence | x0 | y0 | x1 | y1 |
|---|---|---|---|---|---|---|---|---|---|
| 2025-07-17 03:00:25.101747549 | 1752721225101747549 | YOLOv5n | 1.847 | person | 0.459 | 2176.9 | 680.6 | 2219.9 | 809.8 |
| 2025-07-17 03:00:25.101747549 | 1752721225101747549 | YOLOv8n | 1.897 | car | 0.313 | 1076.1 | 605.0 | 1140.4 | 638.8 |

YOLOv10n saw nothing in that image, so it gives no row.

---

## Operator notes

| Variable | Flag | Effect |
|---|---|---|
| `CURIO_DISCOVERY_ROOT` | `--discovery-root` | Reads the shipped sources from this directory instead of `<repo_root>/discovery`. |
| `CURIO_DISCOVERY_MAX_DOWNLOAD_MB` | `--discovery-max-download-mb` | The largest file a download or a bucket add takes, in megabytes. Default 1024. A source's manifest may set a lower limit for itself. |
| `CURIO_DEFAULT_SOCRATA_APP_TOKEN` | none | A Socrata app token every account inherits until it saves its own, for the City of Chicago Data Portal. A source whose manifest sets `auth.operatorDefault` reads its key's default from `CURIO_DEFAULT_` and its `auth.secretId` in capitals, with every other character as `_`, never from one of Curio's own settings such as `CURIO_DEFAULT_LLM_ENDPOINT_FILE`. |
| `CURIO_MEDIA_CACHE_MAX_GB` | `--media-cache-max-gb` | How much each account may hold in cached bucket files and downloaded street-level images, in gigabytes. Default 20. |
| `CURIO_MEDIA_CACHE_MAX_FILE_GB` | `--media-cache-max-file-gb` | The largest file **Cache files** copies from a bucket, in gigabytes. Default 4. |

**Sources ship with the deployment.** To change or remove a shipped one, edit the sources directory and restart. The Docker image bakes `discovery/` in; see [DEPLOYMENT.md § Configure the stack](DEPLOYMENT.md#1-configure-the-stack).

**Your own sources** go in `.curio/discovery/<sourceId>@<major>/manifest.json`, which the `.curio` volume keeps across image rebuilds. They appear the next time the page loads. A `folder` source there takes an absolute `root`, and one whose folder name a shipped source already uses is not listed; the server's log says so. Under `--deploy`, nodes cannot write to this directory.

**Folders.** Mount a folder read-only; Curio never writes to one. Under `--deploy`, each account's node code runs as a system account of its own with `curio-exec`'s group, and must be able to read the folder: at startup the backend logs every folder source it cannot, naming the folder or file in the way. See [DEPLOYMENT.md § Storage sources](DEPLOYMENT.md#storage-sources).

**Buckets read in place.** With `docker-compose.bucket-mounts.yml` and `--bucket-mounts-dir` and `--bucket-mount-socket` ([DEPLOYMENT.md § Bucket mounts](DEPLOYMENT.md#bucket-mounts)), a source's public S3 bucket is mounted read-only the first time one of its files is read, and its files are read in place from then on, by every account: **Cache files** copies none of them. A source whose `baseUrl` is `https://host[:port]/<bucket>`, or `https://<bucket>.<host>` with no path, mounts, with its `options.prefix`; a Hugging Face repository, an `http://` bucket, a `baseUrl` with a deeper path, and a source that sends a token (`auth.mode` other than `public`) keep **Cache files**. `/monitor` shows the mount service under Deployment, as **Bucket mounts**.

**Outbound requests.** This catalog makes requests to third-party portals, buckets and repositories on your users' behalf. What bounds them is in [DEPLOYMENT.md § Outbound requests](DEPLOYMENT.md#outbound-requests).

---

## See also

- [`docs/DATA-CATALOG.md`](DATA-CATALOG.md): where downloads land, and how a dataset reaches a dataflow.
- [`docs/MODEL-CATALOG.md`](MODEL-CATALOG.md): where added models land, and how a node runs one.
- [`docs/AGENT-CATALOG.md`](AGENT-CATALOG.md): the Dataset Finder and the other agents.
- [`docs/NODE-CATALOG.md`](NODE-CATALOG.md): the node package catalog.
- [`docs/ARCHITECTURE.md`](ARCHITECTURE.md#discovery-catalog): how search and downloads work, and how to add a provider.
- [`docs/schemas/discovery-source.v1.json`](schemas/discovery-source.v1.json): the manifest JSON Schema.
