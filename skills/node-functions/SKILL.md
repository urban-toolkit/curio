---
name: node-functions
description: >-
  Use this skill when a node's Python or JavaScript code calls a function Curio gives node code:
  loading a Data Catalog dataset, collection or file, loading or running a Model Catalog model,
  reading a saved key, writing a file the node returns, deriving a file from a collection's file,
  editing map features, or reading one layer of an input. It lists every curio_ function with the
  engines that have it and each argument, saying which arguments name a catalog's item.
license: MIT
compatibility: Written for Curio's agents, their tools and node code.
metadata:
  author: curio
  version: "1.0.0"
  curio-behaviors: code data-export data-summary edit-features
  curio-refusals: ungrounded-code
---
## Functions node code calls

Curio gives a node's code these functions, which it calls by name, with no import. Each is listed by its call, then the engines whose code has it (`python` or `javascript`, as a node's template names its engine), what it does, and each of its arguments.

An argument that names an item of a catalog says which: a Data Catalog dataset or collection, a Model Catalog model, or a Node code key saved in API Settings. The item must be one the account that runs the node has, and the code writes it as a string in the call, such as `curio_load_data("<id>")`, since Curio reads it from the code before the node runs.

### curio_load_data(dataset_id, bounds=None, part=None)

Engines: python.

Reads a dataset the way its format is read: a CSV file as a DataFrame, a GeoJSON file or a shapefile as a GeoDataFrame, a Parquet file as a GeoDataFrame when it has geometry and a DataFrame otherwise, a JSON file as its document, a GeoTIFF as an open rasterio dataset, a NetCDF file as an xarray Dataset, an ONNX file as an onnxruntime session, a collection as its index, a layer group, such as an OSM extract or a GeoPackage of several layers, as a dict of its layers by name, and the result of a node that returned several values as the tuple, list or dict it returned.

- `dataset_id` (a Data Catalog dataset): the dataset's id.
- `bounds`: `(west, south, east, north)` in a GeoTIFF's CRS: only the cells whose centres lie inside are read, at the raster's own cell size.
- `part`: the file name or label of one file of a dataset of several files, read as the dataset holds it; `bounds` then reads a window of it when it is a GeoTIFF.

### curio_data_path(dataset_id)

Engines: python.

Gives the path of a dataset's file, to read it your own way, such as `pd.read_csv(curio_data_path("<id>"), sep=";")`. Also takes the whole path of a folder or a file outside Curio: once it changes, the node is out of date.

- `dataset_id` (a Data Catalog dataset): its id, or a path.

### curio_load_collection(dataset_id)

Engines: python.

Reads a collection's index, one row per file: where this node can open the file (`path`), the ids that name it (`dataset_id` and `file_id`), the links a Simple View shows (`thumbnail`, and `image_url` or `audio_url`), and what was read from the file.

- `dataset_id` (a Data Catalog collection): the collection's id.

### curio_load_tiles(photo, tiles=None, bounds=None, zoom=None, most=None)

Engines: python.

Reads tiles of an aerial photo kept as map tiles, which is one row whose `ext` is `tiles`, as a GeoDataFrame in longitude and latitude, one row per tile: its id (`tile_id`), its outline (`geometry`) and where this node can open its image (`path`, None where the service has no picture), such as `rows = curio_load_tiles(input_0, bounds=(-87.63, 41.88, -87.62, 41.885))`. Curio downloads them before the node runs, so each argument is written in the call, or is a name given its value once on a line above, never worked out. Any other `photo`, such as a GeoTIFF, comes back as it is.

- `photo`: an input of the node, such as `input_0`, or `curio_load_collection("<id>")`.
- `tiles`: a list of tile ids, `"<zoom>/<column>/<row>"`; an id of another zoom stands for the tiles of `zoom` it holds, or for the one that holds it.
- `bounds`: a box instead of ids, `(west, south, east, north)` in degrees.
- `zoom`: the zoom of the tiles it gives; None is the photo's own.
- `most`: the most tiles the node takes, past which the run ends and downloads none; None is the source's limit for a run.

### curio_load_runs(setup)

Engines: python.

Gives the path of a folder with the runs a server has of a setup, for a model that runs there for hours: what the server answered (`answer.json`), the setup's document (`document.json`) and the files of each run so far, in a folder named by the run's id, such as `folder = curio_load_runs(input_0)`. Curio asks the server and downloads the files before the node runs, and the node is out of date once the server has something new.

- `setup`: an input of the node, such as `input_0`, which holds the server's address under `server` and what to run under `ensemble`.

### curio_derived_file(dataset_id, file_id, t_ms, ext=None, *, kind="video", tag=None)

Engines: python.

Gives where to write an image, a video or a recording derived from one file of a collection, of any kind, as its row, with a collection row's columns for its kind and a `path` whose folder exists; the node writes the file.

- `dataset_id`: the collection's id, as a row of `curio_load_collection` holds it.
- `file_id`: the file's id, as that row holds it.
- `t_ms`: the time in the file it is taken at, in milliseconds; 0 for a photo.
- `ext`: the extension of what it derives, an image (`jpg`, `jpeg`, `png`, `webp`, `gif`, `bmp`, `tif` or `tiff`), a video (`mp4`, `mov`, `m4v`, `webm`, `mkv` or `avi`) or a recording (`wav`, `flac`, `mp3`, `ogg`, `opus`, `m4a`, `aiff` or `aif`), with an `mp4` written as H.264 in `yuv420p`, which a browser plays; None derives the file's kind's own: a video's frame (`jpg`), a recording's clip (`wav`), an image's or a frame's overlay (`png`). Any other adds `.<ext>` to `file_id`. A table is no derived file: the node returns it, and writes any other file it returns with `curio_output_file`.
- `kind`: the kind of the file it comes from, as its row holds it: `"video"`, `"audio"`, `"image"`, `"frame"`, `"raster"` or `"file"`; a raster's or a file's `ext` is named.
- `tag`: 1 to 32 lowercase letters and digits that tell apart two files one run derives from one file at one time.

### curio_output_file(name)

Engines: python.

Gives the path to write a file the node returns, such as a raster or a mosaic's VRT; a function that writes such files takes it whole: `output_file=curio_output_file`.

- `name`: one plain file name, such as `mosaic.vrt`.

### curio_export(data, name="", part=None)

Engines: python.

Writes data to a file the node returns, and gives the file's name: a table as CSV, a GeoDataFrame as GeoJSON, or as vector map tiles for other map tools when `name` ends in `.pmtiles`, a raster as GeoTIFF, a tuple, list or dict that holds a table or a raster (a bundle's parts) as one zip of a file per part and a `bundle.json`, and any other value as JSON. A Data Export node's code is one such call, with its File name and Part widgets, and its Download button saves the file. A table or a raster inside a part, or a value JSON cannot hold, is refused.

- `data`: what to write, such as `input_0`.
- `name`: the file's name, which ends in its format's extension: a name with none gets it, one ending in another data format's, such as `trees.csv` for a GeoDataFrame, gets it in its place, and an empty one is `data_export`.
- `part`: one part of a tuple, list or dict to write alone, in its own format, named by its label (a bundle part's label, which each table carries in `metadata["partLabel"]`), its key in a dict, or its position from 0; None or empty writes every part.

### curio_load_model(model_id)

Engines: python.

Gives a model's `id`, `folder`, `manifest` and `path`, which node code or its package's module opens: an ONNX model with `ort.InferenceSession(model.path, providers=["CPUExecutionProvider"])`.

- `model_id` (a Model Catalog model): the model's id.

### curio_secret(name)

Engines: python.

Gives the value of a key saved for node code, which never appears in the code, the saved dataflow or the run's log: `api_key = curio_secret("<name>")`.

- `name` (a Node code key): the key's name.

### curio_edit_features(value, edits, key=None, layer=None, keys=None, new_layers=None, crs=None, by_input=False)

Engines: python.

Hands on its input with edits applied to the features of its layers: a Map Editor node's code is one such call, which the node writes from its edits.

- `value`: the input: an Autark node's layers, or tables and rasters.
- `edits`: the edits, in the order they were made, each a dict with an `op`, the features it applies to and, for an op that writes, a `column` and a `value`.
- `key`: the column whose values identify a feature, such as `osm_id` or `building_id`.
- `layer`: the layer an edit that names none applies to.
- `keys`: for each layer whose features another column identifies, that column, by the layer's name.
- `new_layers`: the layers the node makes, each with a `name`, a `geometry` and its `properties`.
- `crs`: the CRS the map drew the layers in, which a geometry drawn on it is in.
- `by_input`: whether `value` is the node's inputs, one per circle, rather than one input.

### curio_layer(value, layer, slot=0)

Engines: python, javascript.

Gives one layer of an input by its name, as a layer chip does: a GeoDataFrame in python and a GeoJSON FeatureCollection in javascript, a raster layer such as a heatmap as a rasterio dataset in python, and in a dict of frames a node returns, the frame or raster under that key; an input that is one frame or raster with no layer name is that layer.

- `value`: the input, such as `input_0`.
- `layer`: the layer's name, as the Autark node that hands it on names its table, such as `table_osm_roads`.
- `slot`: the input's circle, which the error names when the input has no such layer.
