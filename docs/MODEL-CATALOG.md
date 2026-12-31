# Model Catalog

The Model Catalog is where Curio keeps the **trained models** your nodes can run. A model ships with Curio, or you add one from the [Discovery Catalog](DISCOVERY-CATALOG.md) or import its package. You add a model to one dataflow, or to all your projects, as you add a node package in the [Node Catalog](NODE-CATALOG.md). Each model has a node that runs it, such as **Image Segmentation**: drag the model's card onto the canvas to add that node, or onto a node of the same type of model to run it there.

Curio has seven catalogs: the [Node Catalog](NODE-CATALOG.md) holds the nodes you drop on the canvas, the [Data Catalog](DATA-CATALOG.md) the datasets they read, the Model Catalog the models they run, the [Agent Catalog](AGENT-CATALOG.md) the assistants you attach to them, the [Skill Catalog](SKILL-CATALOG.md) the skills those assistants read, the [Discovery Catalog](DISCOVERY-CATALOG.md) the portals, storage, services and models you take datasets and models from, and the [Scenario Catalog](SCENARIO-CATALOG.md) the scenarios saved in your projects.

This guide is in six parts, plus operator notes:

- [1. What is the Model Catalog?](#1-what-is-the-model-catalog): models, what ships, and where they are stored.
- [2. Surfaces and workflows](#2-surfaces-and-workflows): the page, the canvas drawer and palette, the action matrix, and walkthroughs.
- [3. Using a model in a dataflow](#3-using-a-model-in-a-dataflow): dragging a model onto the canvas or a node, and what the node does with it.
- [4. Runtimes and libraries](#4-runtimes-and-libraries): ONNX, Transformers and PyTorch, and what each needs.
- [5. Importing, publishing, and sharing](#5-importing-publishing-and-sharing): where models come from, exporting and publishing one, and sharing a dataflow that names one.
- [6. The manifest](#6-the-manifest): the fields a model package declares.
- [Operator notes](#operator-notes): shipping a model of your own.

---

## 1. What is the Model Catalog?

### Concept

A **model** is a model package: a package of kind `model` that holds the model's weights under `models/`, the weights' license, the node that runs the model, and any Python modules that node imports, under `sources/`. A model that ships with Curio is identified by `model.<publisher>.<name>` and a major version; a model you add gets an id of its own, such as `imported.x1f3a9c2b7d40`:

```
model.curio.ddrnet23-slim@1/
  manifest.json
  LICENSE
  models/ddrnet23_slim.onnx
  models/ddrnet23_slim.data
```

The manifest's `model` block says which runtime runs the model (**ONNX**, **Transformers** or **PyTorch**), its type (semantic segmentation: a class for every pixel; image to image: images in, an image out; node regression: a graph in, its node features and edges, and values for each node out; concept segmentation: text prompts as its labels, and every thing each prompt names found; or sidewalk extraction: an aerial photo in, the class of each pixel and the pedestrian network drawn from them out), the **labels** of its classes, and how an image is prepared for it. A node's code names the model it runs; a dataflow lists the model's package with the other packages it uses.

Some model packages ship without their weights: their `model` block's `fetch` names the files, on Hugging Face or each at a URL of its own, each with its digest. Curio downloads them the first time a node runs the model, or, for a model the examples run, when it starts with `--with-examples` ([DEPLOYMENT.md](DEPLOYMENT.md#model-weights-a-package-fetches)).

### What ships with Curio

| Model | Runtime | Labels | License |
|---|---|---|---|
| DDRNet23-Slim (street scenes) | ONNX | The 19 Cityscapes classes: road, sidewalk, building, wall, fence, pole, traffic light, traffic sign, vegetation, terrain, sky, person, rider, car, truck, bus, train, motorcycle, bicycle | MIT; trained on Cityscapes |
| Deep Umbra (accumulated shadows) | ONNX | None: image to image, building heights in, the share of a day in shadow out | Used with the permission of SCOUT's authors |
| SCOUT weather GNN (weather at road nodes) | ONNX | None: node regression, a road graph's nodes and the weather at each in, five weather values at each node out | Used with the permission of SCOUT's authors |
| SAM 3 (objects found by name) | Transformers | 35 phrases for what a camera looking at a sidewalk sees, such as curb ramp, tactile paving, pole, traffic cone and person; its node takes any short phrase | SAM License |
| Tile2Net (sidewalks from aerial photos) | PyTorch | sidewalk, road, crosswalk, background | No license stated on figshare |

Each package's code is MIT; its weights keep their own license.

DDRNet23-Slim is about 23 MB and labels a street photo in a fraction of a second on a CPU. Its package, `model.curio.ddrnet23-slim@1`, has the **Image Segmentation** node, which runs it on a collection's photos and reports each class's share of every image ([example 10](examples/10-street-vision-cv-analysis.md)); a model added from the Discovery Catalog's Hugging Face models gets the same node. A pip install downloads its weights from GitHub, the first time a node runs it or when Curio starts with `--with-examples` ([Installation from pip](USAGE.md#installation-from-pip)). The package is read-only, depends only on `onnxruntime`, and is installed with the example that declares it. See its [README](../packages/model.curio.ddrnet23-slim@1/README.md).

Deep Umbra, [SCOUT](https://github.com/urban-toolkit/scout)'s shadow model, is about 10.5 MB. Its package, `model.scout.deep-umbra@1`, has the **Accumulated Shadow** node, which runs it on a raster of building heights and returns the minutes of shadow on the same grid ([example 24](examples/24-scout-shadow-model-chicago-loop.md)). A pip install downloads its weights from GitHub, the first time a node runs it or when Curio starts with `--with-examples` ([Installation from pip](USAGE.md#installation-from-pip)). The package is read-only, depends on `onnxruntime`, `rasterio`, `numpy` and `pyproj`, and is installed when Curio starts with `--with-examples`. See its [README](../packages/model.scout.deep-umbra@1/README.md).

The weather GNN, SCOUT's weather graph network, is about 52 KB. Its package, `model.scout.weather-gnn@1`, has the **Weather Routing** node, which runs it on the road graph it builds from a roads layer, to weigh each road by the weather the network predicts on it from the WRF forecast its **Forecast** widget holds, before routing ([the chicago-rain-wind-routing test dataflow](examples/dataflows/chicago-rain-wind-routing.json)). The package is read-only, depends on `osmnx`, `networkx`, `scipy`, `scikit-learn`, `onnxruntime`, `geopandas`, `numpy`, `pandas` and `shapely`, and is installed when Curio starts with `--with-examples`. See its [README](../packages/model.scout.weather-gnn@1/README.md).

SAM 3, Meta's Segment Anything Model 3, finds every object a short phrase names and follows each one from frame to frame of a video. Its weights are Meta's, 3.4 GB, so neither git nor the pip package holds them: the first time a node runs SAM 3, or when it starts with `--with-examples`, Curio downloads them from an identical copy on Hugging Face, `jetjodh/sam3`, and checks each file against Meta's digest, which the package's manifest names ([DEPLOYMENT.md](DEPLOYMENT.md#model-weights-a-package-fetches)). Its package, `model.curio.sam3@1`, has two nodes, which run on the GPU when the machine has one:

- **Track Objects** follows what its **Labels** widget names through each video of a collection, one frame every **Gap between frames**, and returns two tables: each video's overlay, which Simple View plays, with how many objects of each label it followed, and one row per object, its track. Its Widgets tab holds those settings, and its code one call of `track_objects`, the function of the package's module `sam3_tracking`.
- **Segment Images** finds what its **Labels** widget names in each image of a collection, or each frame Sample Video Frames sampled, and returns each image with how many objects of each label it holds (`<label>_objects`), how much of it they cover (`<label>_pct`), the label covering the most (`dominant_class`), and an overlay Simple View shows beside the image. Its Widgets tab holds its settings, and its code one call of `find_in_images`, the function of the package's module `sam3_images`. The package is read-only and depends on `transformers` 5, `safetensors`, `torch` and `torchvision`; Curio's images hold the last two, built for CUDA, so adding it there installs neither. See its [README](../packages/model.curio.sam3@1/README.md).

Tile2Net, by VIDA-NYU, finds the sidewalks, crosswalks and roads in an aerial photo of about 0.3 m a pixel and draws the pedestrian network from them. Its weights are its authors', 578 MB, so neither git nor the pip package holds them: the first time a node runs Tile2Net, or when it starts with `--with-examples`, Curio downloads them from the authors' copy on figshare and checks the file against the digest the package's manifest names ([DEPLOYMENT.md](DEPLOYMENT.md#model-weights-a-package-fetches)). Its package, `model.curio.tile2net@1`, has two nodes:

- **Extract Sidewalks** runs Tile2Net on the map tiles its code names of an aerial photo from the [Discovery Catalog](DISCOVERY-CATALOG.md), or on an RGB GeoTIFF, in windows of 4 by 4 map tiles, on the GPU when the machine has one, at most **Maximum windows per run** of them, and returns the class of each pixel with the model's confidence, the sidewalk and crosswalk polygons, the network's lines, each with an id a Map Editor edits it by, and one row per map tile. Its code names the photo's tiles in `curio_load_tiles`, by [your selection on a map](USAGE.md#select-tiles-on-a-map), by their ids or by a box, then makes one call of `run_tile2net`, the function of the package's module `tile2net_sidewalks`. Tile2Net reads zoom 19, so it needs a photo that has it. A GeoTIFF needs no tiles named.
- **Screen Tiles** takes that photo and what Extract Sidewalks returned, and screens each map tile for places where the sidewalk mask and its lines disagree, naming the looks those tiles share as groups for a person to review. Its Widgets tab holds its seed and the tiles it leaves out, and its code names the same tiles, then makes one call of `screen_tiles`. The package is read-only and depends on `torch`, `numpy`, `scipy`, `rasterio`, `pyproj`, `shapely`, `geopandas`, `pandas`, `pyarrow`, `centerline`, `networkx` and `tqdm`; Curio's images hold torch, so adding it there does not install it. See its [README](../packages/model.curio.tile2net@1/README.md).

### Storage layers

| Layer | On disk | Written by |
|---|---|---|
| **Shared catalog** | `<repo_root>/packages/<packageId>@<major>/`, the weights under its `models/` | The release, and **Publish** when the operator allows it. |
| **Your package store** | `.curio/users/<user-key>/packages/<packageId>@<major>/` | **Add to Model Catalog** in the Discovery Catalog, **Import package**, and adding a model to a project. A copy of a shipped package, added or brought by a dataflow, holds no weights: they are read where they ship. Removing the model from the last dataflow that uses it deletes the copy, unless a package in your store needs it. |
| **Your defaults** | `.curio/users/<user-key>/default-packages.json` | **Add to all projects** adds an entry. Removing the model from the last dataflow that uses it drops the entry, unless a package with an entry needs it. |
| **A dataflow's lockfile** | `dataflow.packages` in the project's `spec.trill.json` | **Add to project** and **Remove from project** in the drawer. **Add to all projects** also patches every existing project. |
| **A node's model** | The node's code, `curio_load_model("<id>")`, saved with the dataflow | A drop on the node, or what you type. |

A node runs a model whose package is in your store: one you added, one a dataflow that names it brought, or one installed for the examples. A model whose package your store does not hold stops the node, with a message saying to add it.

On a dataflow you edit at its owner's invitation ([COLLABORATION.md](COLLABORATION.md#who-edits-owner-editors-and-watchers)), a node also runs the models the owner added to the dataflow, those its lockfile names and those dropped onto its nodes, from the owner's store, without your adding them: in a run of the node, a run on the server and a run its agents make for you. No other model of the owner's runs, and the owner's models stay the owner's to publish, export and remove.

An agent writes only models your store holds into a node, and asks you to add any other.

---

## 2. Surfaces and workflows

- **The Model Catalog drawer**, on the canvas, works on the open dataflow. Open it from the **Model Catalog** button in the top bar, or from the left Tools panel's **Model Catalog** dropdown and **Browse Model Catalog +**. Its two tabs are **Browse all**, the shared catalog's models and your own (imported, published, or downloaded from the Discovery Catalog), and **In project**, this dataflow's models, with their count. Each card shows the runtime, the label count (the type, for a model with no labels), the size and the weights' license. **Import package** is in its footer.
- **The `/catalog/models` page**, reached from **Model Catalog** in the top bar, works on your whole account: a model added here goes into every project you have and every new one. Search with **Search models…**, sort, and filter in the left rail by **All models**, **In all projects**, **By type** or **By runtime**. Each card shows the runtime, the type, the label count, the size and the weights' license. Click a card to describe it in the right-hand drawer, which offers **Add to all projects** (or **Update all projects**), **Publish** or **Unpublish** for a model of your own, **Remove from account** for a model of your own that no dataflow uses and no package needs, and **View details**. **Import package** is in the header, and `/catalog/models/<id>` opens the page with that model's details.
- **The Model Catalog dropdown**, in the left Tools panel, holds the models already added to this dataflow, under **Models in project** with their count, as cards to drag onto the canvas or a node. **Browse Model Catalog +** opens the drawer for the others.

**View details** opens the same details window as a node package's. For a model it starts with a **Model** section: **Type**, **Runtime**, **Input size**, **Labels**, **Size**, **Weights license** (with **View license** when the package ships its text), **Weights publisher**, **Homepage**, **Node** (the node a drop on the canvas creates), and **Weights**: *Downloads on first use* for weights that are not on this Curio yet, which a node's first run downloads: those a pip install leaves out, and those a `fetch` names. Then come the labels, **Downloaded from** (the Discovery Catalog source, linked) for a model you downloaded, **Package info** (**Identifier**, **Version**, **Category**, **Publisher**, **Code license**, **Channel**, **Nodes**, **In all projects**, **In the catalog**), **Nodes in this package**, **Modules** (the Python modules the package ships, such as Deep Umbra's `deep_umbra`), **Permissions** and **Dependencies**. **Export** is in the header.

### Action matrix

| Action | Where | What it changes | What you see |
|---|---|---|---|
| **View details** | A card, the page's right-hand drawer, or a row of the **Model Catalog** dropdown | Nothing | The model's details. |
| **View license** | The details | Nothing | The text of the weights' license, when the package ships it. |
| **Add to project** | Drawer | This dataflow's lockfile, plus your package store if the model is not there yet | A review first, listing the model's permissions, its libraries and the packages it needs. The model joins the **In project** tab. When the add changes a library under the running Curio, the drawer says to restart Curio to pick it up. |
| **Install** | Drawer, on a model of the shared catalog that this dataflow lists and your account does not have, such as one that could not be installed when the dataflow opened | Your package store | The same review first, then the model's nodes draw and run. |
| **Add to all projects** | `/catalog/models` | Your defaults and every project's lockfile, plus your package store | The same review first. The model is in every project, and new projects start with it. |
| **Update** (drawer), **Update all projects** (`/catalog/models`) | Shown when the shared catalog has a higher version than your copy | Your store copy, replaced by the catalog's version; Python libraries Curio installed for the old version alone may be uninstalled from your environment | Every project that uses the model gets the new version. |
| **Remove from project** | Drawer | This dataflow's lockfile. When no other dataflow uses the model, also your store copy, unless a package needs it, and your defaults entry, unless a package with an entry needs it. With the store copy, Python libraries Curio installed for it alone may be uninstalled from your environment | A confirmation first, which names every dataflow whose nodes load the model in their code alone, this one included: that code stays as it is, and fails once the model leaves your account. Then the model leaves the **In project** tab. Refused while the model's node is on the canvas, or a node the model was dropped onto, and while a package in the dataflow needs the model, such as one whose node calls a function of the model's package: the message names the one to remove first. |
| **Remove from account** | The `/catalog/models` right-hand drawer, for a model of your own that no dataflow uses and no package needs | Your store copy, weights included, and your defaults entry; Python libraries Curio installed for it alone may be uninstalled from your environment | A confirmation first, then the model leaves your account. |
| **Import package** | The drawer's footer, or the `/catalog/models` header | Your package store; from the drawer, this dataflow's lockfile too | The model from a `.curio.zip` archive, weights included, with the packages it needs that your account lacks, from the shared catalog. |
| **Export** | The details | Nothing | The model's package saved as `<packageId>@<major>.curio.zip`, weights included. Refused for a model whose weights Curio fetches, with a message saying why. |
| **Publish**, **Unpublish** | The `/catalog/models` right-hand drawer, for a model of your own | The shared catalog | **Publish** lets every user on this install browse and add the model; **Unpublish** takes it out. Both are hidden when the operator turns publishing off. **Publish** is refused for a model whose weights Curio fetches. |
| **Drag onto a node** | The **Model Catalog** dropdown or the canvas drawer | The node's code | The node's `curio_load_model(...)` line names the model, and the node keeps the model in the dataflow. Only a model of the type the node runs goes in: another type is refused, with a message naming both, and so is a drop when the node's type or the model's is unknown, with a message saying which. A node whose code calls no `curio_load_model` says *This node does not run a model*. |
| **Drag onto the canvas** | The **Model Catalog** dropdown or the canvas drawer | The dataflow; what **Add to project** changes, when the dataflow does not have the model yet | The model's node where you drop it (**Image Segmentation** for DDRNet23-Slim, **Accumulated Shadow** for Deep Umbra, **Weather Routing** for the weather GNN), its `curio_load_model(...)` line naming the model. A model whose package has several nodes, such as SAM 3 (**Track Objects** and **Segment Images**), offers them in a menu where you drop it, and makes the one you pick. When the dataflow does not have the model, the review of **Add to project** comes first, and the node appears once the model and its libraries are installed; **Cancel** adds no node. On a hosted deployment, a guest's drop of a model neither the dataflow nor the guest account has is refused. |
| **Save as package node** | A node's **Node settings**, for a node whose code loads one of your models | Your package store and this dataflow's lockfile; on someone else's dataflow, your package store alone | A new model package holding a copy of the model's weights, in the Model Catalog. The node becomes its node, and names the new package's id; on someone else's dataflow it stays as it is. Refused for a node that loads a model whose weights Curio fetches. |
| **Add to Model Catalog** | A **Hugging Face models** row, in the Discovery Catalog | Your Model Catalog gains a model | A progress bar, then *"Added `<name>` to your Model Catalog."* with **View model**. |

### Workflows

**I want to label street photos.** Load the photos with a **Data Loading** node (`curio_load_collection(...)`). Open the Model Catalog drawer and drag DDRNet23-Slim's card onto the canvas: confirm the review if the dataflow does not have the model yet, and its **Image Segmentation** node appears. Wire the two. [Example 10](examples/10-street-vision-cv-analysis.md) does this end to end.

**I want a different model.** Open the Discovery Catalog's **Hugging Face models**, search, and click **Add to Model Catalog** on a model ([DISCOVERY-CATALOG.md part 4](DISCOVERY-CATALOG.md#adding-a-model)). On the canvas, open the Model Catalog drawer and drag the model's card onto the Image Segmentation node, or onto the canvas for a node of its own. The node's Widgets tab's **Classes** lists the classes to report; a new node opens with it empty, every class the model names. The model's details list its labels.

**I want a node that runs a model as a model of my own.** Open **Node settings** in the node's menu, then **Save as package node…**, and choose **New package…**. The new package holds a copy of the model's weights and shows in the Model Catalog, and the node becomes its node. Export or publish it as any model of yours.

**I want to save a node of someone else's dataflow that loads a model I do not have.** Save it the same way. The new package is a node package that needs the model's package and holds none of its weights: the save adds the model to your account when the shared catalog has it, and is refused when only the dataflow's owner does ([Node Catalog](NODE-CATALOG.md#on-someone-elses-dataflow)). Then ask the owner to export the model for you, import it on the `/catalog/models` page, and save again: the model is yours now, so the new package is a model package with a copy of its weights.

**A node says a model is not one of your models.** The node names a model whose package is not in your store, for example in a dataflow someone shared with you. Add that model (**Add to project** in the drawer, or **Import package** with an archive of it), or drag one of yours onto the node. When a dataflow of your own lists a model of the shared catalog already, the drawer's button is **Install**. One that neither your account nor the shared catalog has is under **In project** in the Node Catalog's drawer, where **Remove from project** takes it off the dataflow.

**I want to remove a model.** Open each dataflow that has it and use **Remove from project** in the Model Catalog drawer. When you remove it from the last one, Curio deletes it from your account and drops it from your defaults, and Python libraries it installed for the model alone may be uninstalled. Libraries that were already installed stay.

**I edit someone else's dataflow and want to use a model of mine.** On a dataflow whose owner invited you to edit it ([Collaboration](COLLABORATION.md#who-edits-owner-editors-and-watchers)), a model reaches the dataflow through the owner's review, as a package does ([Node Catalog](NODE-CATALOG.md#workflows)). **Add to project** in the drawer, a card dropped on the canvas, which makes its node at once, and a model dropped on a node each ask the owner to add it, and the node reads **WAITING** until the owner reviews it. The owner's Model Catalog drawer lists your request under **Waiting for review**; **Apply** copies the model into the owner's Model Catalog with its weights, installs its libraries there and adds it to the dataflow, and your runs then load the owner's copy.

---

## 3. Using a model in a dataflow

A node's code loads its model with `curio_load_model("<id>")`. **Image Segmentation** passes the model to `segment_images`, the function of the **Segmentation** package's module `semantic_segmentation` ([`curio.segmentation@1`](../packages/curio.segmentation@1/README.md)), with `curio_derived_file`, where each overlay goes:

```python
from semantic_segmentation import segment_images

model = curio_load_model("model.curio.ddrnet23-slim")

return segment_images(input_0, model, curio_derived_file, classes=[!! classes !!])
```

Its Widgets tab's **Classes** lists the classes to report, such as `vegetation`, `sky` and `road`. A new Image Segmentation node opens with it empty, every class the model names. DDRNet23-Slim's package, and the package of every segmentation model you add from the Discovery Catalog, name the Segmentation package in `dependencies.packages`: adding the model adds it, and the header above the node's code lists `segment_images` under **Functions**. A segmentation model you added from the Discovery Catalog before its node had this code gets it, with the Segmentation package, the next time you open a dataflow or a catalog. A dataflow saved with a call of `curio_segment`, which was Curio's, stops when the node runs, with a message naming `segment_images`.

`segment_images` reads a collection's rows, each with a `path`, as a Data Loading node gives them for images from the Data or Discovery Catalog, and runs the model the way its manifest says: an `onnx` graph on onnxruntime, a `transformers` checkpoint with its own image processor and torch, both on the CPU. Each row comes back with the results as its first columns:

| Column | What it holds |
|---|---|
| `dominant_class`, `dominant_pct` | Of the classes the node asks for, the one that covers most of the image, and its share of the pixels, in percent. |
| `<class>_pct` | Each class asked for, as its share of all the image's pixels, in percent. |
| `overlay_url` | The image tinted by class, which **Simple View** shows beside the image. |
| `segment_error` | Empty, or why the row was skipped: *the image is not on this machine* when the row's file is missing, *the image could not be read* when the file is not an image Curio can open or is cut short. |

Every input column follows. A class the model does not label stops the node, with a message naming the labels it has. `curio_load_model`, `curio_derived_file` and their arguments are in [Functions node code calls](../skills/node-functions/SKILL.md); `segment_images` and its arguments are in the [Segmentation package's README](../packages/curio.segmentation@1/README.md).

Dragging a model onto a node rewrites the id in its first `curio_load_model(...)` call and nothing else, so `classes` stays as you set it. The model must be of the type the node runs, the type of the model its code names: a segmentation model takes another segmentation model's place. The dataflow saves the node's code, so it reopens with the same model.

An image-to-image or node-regression model is run by the node made for it, whose code, or the package's module it calls, opens the model's ONNX file in an onnxruntime session, `session = ort.InferenceSession(model.path, providers=["CPUExecutionProvider"])` after `import onnxruntime as ort`, prepares the model's inputs itself and calls `session.run(None, {input name: array})`, which returns the graph's outputs in order. **Accumulated Shadow** runs Deep Umbra this way, one map tile at a time in one session, and **Weather Routing** runs the weather GNN on its road graph's node features and edges. A model package whose node ships no code of its own opens with that session and a `session.run` skeleton that names each array the model's graph takes, whatever the model's type. `segment_images` refuses these models.

A concept segmentation model is run by the node its package ships, whose code, or the package's module it calls, loads the checkpoint at `model.path` with the library its package declares and finds what each prompt names; the model's labels are the prompts it ships with. Each template of such a package names its `source`. **Track Objects** runs SAM 3 this way: its code hands the model to `track_objects` of the package's module `sam3_tracking`, which loads it with Transformers' `Sam3VideoModel`. So does **Segment Images**: its code hands the model to `find_in_images` of the module `sam3_images`, which loads the same checkpoint's image model with Transformers' `Sam3Model`. Segmentation's `segment_images` refuses these models.

A new type of model's node is its package's own: the template's `source`, calling a function of its package's module, or of a package it names in `dependencies.packages`, as Image Segmentation calls Segmentation's. Curio writes no cell for a type.

The first run of a node that loads a model whose `fetch` names its weights downloads them before the node runs, which can take minutes for a model of gigabytes; meanwhile the node says which file of them comes and how far it has come, as do an agent's Solve and Run node of the node, and, on a dashboard, each tile below it, under *Computing...*. A run that needs weights a start with `--with-examples` is still downloading waits for them, and says how much has come. A download that stops, as a restart stops one, goes on from where it stopped the next time a node needs the model. Later runs read them where they were placed, until a later version of the package names other weights, which its first run downloads in turn. A download that fails stops the node with what failed, in an agent's run of the node too, *Curio could not download `<file>`, a file of the weights of `<id>`, from `<url>`: `<reason>`*, and the command that fetches them ahead, `python scripts/fetch_model_weights.py <id>`. An agent's Solve of a plan asks for the weights once: its other nodes that load the model stop with the same reason, until the weights are in place, fetched with that command, when it runs those nodes again.

---

## 4. Runtimes and libraries

| Runtime | What runs it | Libraries |
|---|---|---|
| **ONNX** | `onnxruntime`, on the CPU | `onnxruntime`, installed when you add the model. |
| **Transformers** | Hugging Face Transformers, on the CPU; a node that loads the model itself, as SAM 3's Track Objects and Segment Images do, picks its device | `torch`, `transformers` and `safetensors` (SAM 3 adds `torchvision`), installed when you add the model; Curio's images already hold torch and torchvision. |
| **PyTorch** | The code its package ships, which loads the weights its `fetch` names with torch and picks its device | The libraries its manifest names, such as `torch`, installed when you add the model; Curio's images already hold torch and torchvision. |

A model's libraries install the way a node package's do. When they do not install, the model is still added, and the message says why; the node then says what to install when it runs. An account that may not install libraries cannot add a model.

Once a model's weights are on this Curio, a node reads its model from your store and needs no network to run it.

---

## 5. Importing, publishing, and sharing

A model ships with the deployment, or you add one from the Discovery Catalog's **Hugging Face models**, or import a model package's archive with **Import package**: from the drawer's footer it joins your account and the open dataflow, from the `/catalog/models` header your account only. A model you add is yours: every dataflow you open can run it, and other users on the install see it once you publish it.

**Export**, in a model's details, saves its package as `<packageId>@<major>.curio.zip`, weights included, which **Import package** reads in any Curio. **Publish**, in the `/catalog/models` right-hand drawer, puts a model of your own in the shared catalog, where every user on this install can browse and add it, and **Unpublish** takes it out. Both are hidden when the operator turns publishing off ([NODE-CATALOG.md, Operator notes](NODE-CATALOG.md#operator-notes)).

**Export**, **Publish** and **Save as package node** refuse a model whose weights Curio fetches, with a message saying why: each Curio downloads them for itself.

A dataflow names its models by id, and lists their packages. Someone you share it with runs a shipped model once opening the dataflow has added its package. A model of your own keeps its id through **Export** and **Import package**, so send them its archive, or publish it for them to add; else they drag a model of their own onto the node.

To make a model package from a model you trained, see [BRINGING-MODELS.md](BRINGING-MODELS.md).

---

## 6. The manifest

A model package's `manifest.json` is a node package's ([NODE-CATALOG.md](NODE-CATALOG.md)) with `"kind": "model"` and a `model` block:

| Field | Required | What it declares |
|---|---|---|
| `kind` | Yes | `model`. |
| `id`, `name`, `version`, `compatibility.major`, `publisher`, `license`, `templates` | Yes | As every node package declares them. `license` is the license of the package's code; `id` is the id a node loads the model by. |
| `model.type` | Yes | What the model does: a lowercase name of words joined by hyphens, up to 64 characters, such as `semantic-segmentation`, `image-to-image`, `node-regression` or `concept-segmentation`, the types Curio's own models are, or any other, such as `depth-estimation`. A model dropped on a node swaps its model only when both are of one type. |
| `model.runtime` | Yes | `onnx`, `transformers` or `torch`. |
| `model.entry` | Yes | For `onnx`, the graph file; for `transformers`, the folder of the checkpoint; for `torch`, the folder its `fetch` fills. A path under `models/`. |
| `model.labels` | | The classes, in the order the model numbers them, or a model's text prompts, such as a `concept-segmentation` model's. A model with no classes has none; an `onnx` model that **Image Segmentation** runs names one per output channel. |
| `model.fetch` | For `torch` | Weights the package ships without, which Curio downloads into the entry folder, a folder directly under `models/`, such as `models/checkpoint`, the first time a node runs the model or, when a shipped example uses the package, at a start with `--with-examples`, named in one of two forms. From Hugging Face: `huggingface`, the repository, `<owner>/<name>`; `revision`, the full 40-digit hash of the commit the files are read at; and `files`, each file to download by its `path` in the repository, with the digest Hugging Face's model API lists for it: `sha256` for a file stored with Git LFS, `gitSha1` for any other; `model.sizeBytes` bounds each. Or each file at a URL of its own: `files` alone, each with its `path`, one file name, its `url`, an https URL of a host named by its name, its `size` in bytes and its `sha256`; the sizes add up to `model.sizeBytes`, 2 GiB at most, and each bounds its file's download. Each file is checked against its digest, a file at a URL against its size first, before it is placed where a node reads it, and stamped with its digest, so a later version of the package that names another digest for a file downloads that file again. List the files the runtime reads, not the whole repository. Git, the Docker image and the pip package leave the entry folder out, and so does `integrity.json`. Only a model that ships with Curio downloads them: **Import package**, and every other way a package of an account's own is made, refuses a package whose `fetch` names URLs. |
| `model.input` | | How an image is prepared for an image model: `width` and `height` (8 to 8192 pixels), `dtype` (`uint8` or `float32`), `layout` (`NCHW` or `NHWC`), `scale`, and an optional `mean` and `std` of three numbers each. A model that reads no image has none; an `onnx` model that **Image Segmentation** runs gives one, in `NCHW`. |
| `model.license`, `model.licenseFile` | `model.license` | The weights' license, and the file in the package that holds its text. |
| `model.publisher`, `model.homepage`, `model.sizeBytes` | | Who published the weights, where they are described, and their size. Shown on the card and in the details. |
| `downloadOnFirstUse` | | For a model package that ships with Curio: the weights the pip package leaves out, by their paths under `models/`, such as the `.onnx` file and an external-data file beside it, or the checkpoint's folder, which covers every file in it. A pip install downloads them from GitHub the first time a node loads the model or, when a shipped example uses the package, at a start with `--with-examples`. A node package has none, nor does a model package with `model.fetch`. |
| `dataflowCategories` | | The tags and data types a dataflow is filed under on the **Projects** page when it has a node of the package or loads the model with `curio_load_model`, as in a node package ([NODE-CATALOG.md](NODE-CATALOG.md#6-the-manifest)). A model's type gives none of its own: DDRNet23-Slim and SAM 3 declare Computer vision and Imagery, and a model added from the Discovery Catalog declares what the package of the node it gets declares. |
| `dependencies.packages` | | The packages the model's node needs, named as a node package names them ([NODE-CATALOG.md](NODE-CATALOG.md#6-the-manifest)). Adding the model adds them too, and the packages they name in turn, and its node can import the Python modules they ship. A model whose needed package is in neither your account nor the catalog is not added, and the message names that package. |

A template with no `source` opens with the cell Curio writes for a model package's node: the model's ONNX file in an onnxruntime session and a `session.run` skeleton naming the arrays its graph takes, whatever the model's type. A `transformers` or `torch` model's templates each name their `source`, and a manifest whose template does not is refused. A model package defines at least one template; a package of modules alone, such as Segmentation, defines none.

---

## Operator notes

**Shipping a model.** Add its model package to `packages/` and restart; `--packages-root` moves that folder. The Docker image bakes `packages/` in. A model there must be one Curio may redistribute, with the weights' license in the package; weights in git are files directly in `models/`.

**A model whose weights Curio fetches.** Curio downloads them the first time a node runs the model or, when a shipped example uses the package, at a start with `--with-examples`, into the folder `--model-weights-dir` names, `~/.curio/model-weights` by default, a folder per revision of them in it, or per set of files a `fetch` names by URL. A server started with `--deploy` and no such flag keeps them in the package's folder. The server writes them, and every account reads them. `scripts/fetch_model_weights.py <package id>` fetches them there ahead, as [DEPLOYMENT.md](DEPLOYMENT.md#model-weights-a-package-fetches) says.

---

## See also

- [`docs/BRINGING-MODELS.md`](BRINGING-MODELS.md): a model you trained, exported to ONNX or kept as its checkpoint, and made into a model package with the nodes that run it.
- [`docs/DISCOVERY-CATALOG.md`](DISCOVERY-CATALOG.md#adding-a-model): adding a model from Hugging Face.
- [`docs/NODE-CATALOG.md`](NODE-CATALOG.md): adding, removing and publishing packages, which the Model Catalog does the same way, and the manifest a model package extends.
- [`docs/examples/10-street-vision-cv-analysis.md`](examples/10-street-vision-cv-analysis.md): two models over the same street photos.
- [`docs/ARCHITECTURE.md`](ARCHITECTURE.md#model-catalog): how models are stored, staged for a run, and resolved.
