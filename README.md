<div align="center">
  <img src="https://github.com/urban-toolkit/curio/blob/main/logo.png?raw=true" alt="Curio Logo" height="180"/>

  <h1>Curio</h1>

  <p><strong>A dataflow-based framework for collaborative urban visual analytics.</strong></p>

  <p>
    <a href="https://arxiv.org/abs/2408.06139">Paper</a> ·
    <a href="https://curio.urbantk.org">Website</a>
  </p>

  <p>
    <a href="docs/README.md"><img alt="Documentation" src="https://img.shields.io/badge/Documentation-0366d6?style=for-the-badge&logo=readthedocs&logoColor=white"/></a>
    <a href="docs/USAGE.md"><img alt="Usage" src="https://img.shields.io/badge/Installation-f59e0b?style=for-the-badge&logo=lightning&logoColor=white"/></a>
    <a href="https://discord.gg/ajT6wF8TmN"><img alt="Discord" src="https://img.shields.io/badge/Discord-5865F2?style=for-the-badge&logo=discord&logoColor=white"/></a>
  </p>

  <p>
    <a href="https://pypi.org/project/utk-curio/"><img alt="PyPI" src="https://img.shields.io/pypi/v/utk-curio?style=for-the-badge&label=PyPI&color=0073b7&prefix=v"/></a>
    <a href="https://github.com/urban-toolkit/curio"><img alt="GitHub" src="https://img.shields.io/badge/dynamic/regex?url=https%3A%2F%2Fraw.githubusercontent.com%2Furban-toolkit%2Fcurio%2Fmain%2Futk_curio%2F__init__.py&search=__version__%5Cs*%3D%5Cs*%22(.%2B%3F)%22&replace=v%241&style=for-the-badge&label=GitHub&color=24292e"/></a>
    <a href="https://flow.urbantk.org"><img alt="flow.urbantk.org" src="https://img.shields.io/badge/dynamic/json?style=for-the-badge&url=https%3A%2F%2Fflow.urbantk.org%2Fapi%2Fversion&query=%24.version&label=flow.urbantk.org&color=2ea44f&cacheSeconds=300&prefix=v"/></a>
    <a href="https://dev.urbantk.org"><img alt="dev.urbantk.org" src="https://img.shields.io/badge/dynamic/json?style=for-the-badge&url=https%3A%2F%2Fdev.urbantk.org%2Fapi%2Fversion&query=%24.version&label=dev.urbantk.org&color=8957e5&cacheSeconds=300&prefix=v"/></a>
  </p>

  <p>
    <a href="https://github.com/urban-toolkit/curio/actions/workflows/docker-compose.yml"><img alt="Full stack build" src="https://github.com/urban-toolkit/curio/actions/workflows/docker-compose.yml/badge.svg"/></a>
    <a href="https://www.python.org/downloads/"><img alt="Python" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white"/></a>
    <a href="https://nodejs.org/"><img alt="Node.js" src="https://img.shields.io/badge/Node.js-26-339933?logo=nodedotjs&logoColor=white"/></a>
    <a href="https://github.com/urban-toolkit/curio/graphs/contributors"><img alt="Contributors" src="https://img.shields.io/github/contributors/urban-toolkit/curio"/></a>
    <a href="https://github.com/urban-toolkit/curio/blob/main/LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-blue.svg"/></a>
  </p>
</div>

> 🌐 **Hosted instances.** Try Curio in your browser without installing anything. Stable at [**flow.urbantk.org**](https://flow.urbantk.org), and the latest `main` build at [**dev.urbantk.org**](https://dev.urbantk.org). Sign in to save dataflows; guests can change the shared examples and make dataflows of their own, kept for their visit. To run your own server, see the [deployment guide](docs/DEPLOYMENT.md). For local deployment, see [installation and usage guide](docs/USAGE.md). Local installs require **Python 3.12**.

Curio is a framework for collaborative urban visual analytics that uses a dataflow model with multiple abstraction levels (code, grammar, GUI elements) to facilitate collaboration across the design and implementation of visual analytics components. The framework allows experts to intertwine preprocessing, managing, and visualization stages while tracking provenance of code and visualizations.

## Key features

<table align="center">
  <tr>
    <td align="center" width="33%">
      <strong>Provenance-aware dataflow</strong><br/>
      <sub>Track transformation and visualization steps</sub>
    </td>
    <td align="center" width="33%">
      <strong>Linked interactions</strong><br/>
      <sub>Brush or pick in one view, highlight in the views linked to it</sub>
    </td>
    <td align="center" width="33%">
      <strong>Autark + Vega-Lite</strong><br/>
      <sub>First-class 2D and 3D maps via Autark, plus Vega-Lite charts</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="33%">
      <strong>Agent Catalog</strong><br/>
      <sub>Attach AI agents to a node, a connection, or the whole dataflow</sub>
    </td>
    <td align="center" width="33%">
      <strong>Jupyter Notebook import</strong><br/>
      <sub>Bring existing notebooks into Curio dataflows</sub>
    </td>
    <td align="center" width="33%">
      <strong>Scenario-oriented analyses</strong><br/>
      <sub>Multi-user what-if exploration with branching dataflows</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="33%">
      <strong>One-click Node Catalog</strong><br/>
      <sub>Add packaged nodes from a catalog, or author your own from the canvas</sub>
    </td>
    <td align="center" width="33%">
      <strong>Composable node packages</strong><br/>
      <sub>Mix built-ins, community packages, and your own in a single dataflow</sub>
    </td>
    <td align="center" width="33%">
      <strong>Reproducible & shareable</strong><br/>
      <sub>Versioned, forkable <code>.curio.zip</code> archives pin a workflow's exact node set</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="33%">
      <strong>One-click Data Catalog</strong><br/>
      <sub>Add datasets to a dataflow, or publish your own for everyone on the deployment</sub>
    </td>
    <td align="center" width="33%">
      <strong>Bring your own data</strong><br/>
      <sub>Import CSV, GeoJSON, Parquet, GeoTIFF, Shapefile, or an OSM PBF extract</sub>
    </td>
    <td align="center" width="33%">
      <strong>Outputs become inputs</strong><br/>
      <sub>Node results are saved as computed datasets, with lineage back to the node that made them</sub>
    </td>
  </tr>
</table>

<p align="center">
  <img src="https://github.com/urban-toolkit/curio/blob/main/docs/images/banner.jpg?raw=true" alt="Curio Use Cases" width="1000"/>
</p>

## Highlights

- 🌐 **Hosted instances.** Public deployments at [flow.urbantk.org](https://flow.urbantk.org) (stable) and [dev.urbantk.org](https://dev.urbantk.org) (dev), plus a [deployment guide](docs/DEPLOYMENT.md) for self-hosting behind HTTPS.
- 📦 **Node Catalog.** Every node lives in a manifest-driven package, and you can freely mix built-ins, community packages, and your own in a single dataflow. Add ready-made packages from the catalog with one click, save a canvas node directly into a (new or existing) package via **Save as package node**, import `.curio.zip` archives shared by collaborators, or fork an existing package to extend it. Per-package metadata (description, license, README, permissions) is editable from the Tools panel; Python / JS dependencies are detected automatically from each template's source. Packages are **versioned and pinnable**, so a workflow can declare the exact node set it depends on, which gives reproducibility for shared research artefacts. See the [Node Catalog guide](docs/NODE-CATALOG.md).
- 🗂️ **Data Catalog.** Datasets get the same treatment as nodes: browse and add them to a dataflow, import your own files (CSV, GeoJSON, Parquet, GeoTIFF, a zipped shapefile, or an OSM PBF extract that is split into per-layer datasets), and publish them for everyone on your deployment. Drag a dataset onto the canvas and Curio writes the loader code for you. Every node run can also save its output as a **computed dataset**, with lineage back to the node and dataflow that produced it, so any intermediate result becomes a reusable, previewable input. See the [Data Catalog guide](docs/DATA-CATALOG.md).
- 🔎 **Discovery Catalog.** Search open data portals, open folders, buckets and repositories, or ask OpenStreetMap, Mapillary or Google Street View for an area, and bring what you find into your Data Catalog without writing fetch code. A key a source needs is set once, in API Settings. See the [Discovery Catalog guide](docs/DISCOVERY-CATALOG.md).
- 🧠 **Model Catalog.** Trained models your nodes run: DDRNet23-Slim, for street scenes, SCOUT's Deep Umbra, for the shadows of buildings, SCOUT's weather GNN, for the weather on each road, Meta's SAM 3, which follows objects you name in words through videos once whoever runs Curio fetches its weights, and VIDA-NYU's Tile2Net, which draws the sidewalks and crosswalks of an aerial photo as a pedestrian network, ship with Curio, and image segmentation models from Hugging Face are added from the Discovery Catalog. Drag a model onto an Image Segmentation node to run it. See the [Model Catalog guide](docs/MODEL-CATALOG.md).
- 🧭 **Scenario Catalog.** Every scenario in your projects in one place, grouped in scenario sets: the shared context each uses, its scenario-specific nodes, and the results its shared outcomes saved. See the [Scenario Catalog guide](docs/SCENARIO-CATALOG.md).
- 🤖 **LLM configurations per user and per agent.** Connect Curio to OpenAI, Anthropic, Gemini, or a custom endpoint as several named configurations, and choose which one each agent runs on.
- 📚 **Skill Catalog.** What Curio's agents know of its features is in skills, in the [Agent Skills](https://agentskills.io/specification) format: a chat loads the skill a task needs, and a call with no tools is handed the ones it needs. Import a skill written for another Agent Skills tool, give it to your agents, and publish it for everyone on your deployment. See the [Skill Catalog guide](docs/SKILL-CATALOG.md).
- 🗺️ **Autark integration.** A single `Autark` node whose UrbanSpec combines OSM/PBF data loading, GPU compute (WGSL), and map / plot rendering, with JS Computation I/O routed through Python DuckDB.
- ⚡ **JavaScript Computation node.** Run Node.js code in a sandbox subprocess alongside Python nodes.
- 🧬 **Provenance.** Curio keeps each dataflow's history as it changes, and a drawer lists every version, with each branch under the version it left from, and each node's runs and edits.
- 📓 **Jupyter ↔ dataflow conversion.** Turn a notebook into a dataflow and a dataflow into a notebook.
- 💾 **Every change kept.** The server keeps each change to a saved dataflow as it is made, and the top bar says whether it has them all (Saved, Saving..., Offline).
- ▶️ **Runs on the server.** **Run All** runs every node in order, and **Run this node** first runs the nodes above it whose output is out of date. On your own dataflows, and on those you are invited to edit, a run is made on the server and goes on when you close the tab.
- 👥 **Session-level multi-user isolation.** Across backend, sandbox, and frontend.
- 📊 **Shareable dashboards.** Pinned nodes get a page of their own at `/dashboard/<id>`, drawn from the dataflow's saved outputs. Share the link; nobody has to run anything.
- 🦆 **DuckDB-native artifact I/O.** Type-safe data exchange between sandbox and backend.
- 🖼️ **Project thumbnails** in the project list, plus the `--with-examples` flag to seed example projects on startup, and toast notifications.
- 👥 **Real-time collaboration.** Edit a dataflow with the people you invite: code typed together, every change live for everyone in it, and who is here at the top of the canvas. See [docs/COLLABORATION.md](docs/COLLABORATION.md).

See the full [release notes](https://github.com/urban-toolkit/curio/releases) for more. To get started, follow the [usage guide](docs/USAGE.md) or jump into the [quick start tutorial](docs/QUICK-START.md). If you'd like to contribute, read the [contribution guide](docs/CONTRIBUTING.md).

---

## Overview

**Curio: A Dataflow-Based Framework for Collaborative Urban Visual Analytics**  
*Gustavo Moreira, Maryam Hosseini, Carolina Veiga, Lucas Alexandre, Nico Colaninno, Daniel de Oliveira, Nivan Ferreira, Marcos Lage, Fabio Miranda*  
IEEE Transactions on Visualization and Computer Graphics (Volume: 31, Issue: 1, January 2025)  
Paper: [[DOI](https://doi.org/10.1109/TVCG.2024.3456353)], [[Arxiv](https://arxiv.org/abs/2408.06139)]

This project is part of the [Urban Toolkit ecosystem](https://urbantk.org), which includes [Autark](https://github.com/urban-toolkit/autark/). Curio is a framework for collaborative urban visual analytics that uses a dataflow model with multiple abstraction levels to facilitate collaboration across the design and implementation of visual analytics components. Autark is a flexible and extensible visualization framework that enables the easy authoring of web-based urban visualizations.

## Usage and contributions

For detailed instructions on how to use the project, please see the [usage](docs/USAGE.md) document. To build a node of your own, follow the [authoring nodes guide](docs/AUTHORING-NODES.md). To install, fork, or publish node packages, see the [node catalog guide](docs/NODE-CATALOG.md); for datasets, see the [data catalog guide](docs/DATA-CATALOG.md); for models, the [model catalog guide](docs/MODEL-CATALOG.md). The [example gallery](docs/README.md#examples) collects 23 worked examples, from Vega-Lite dashboards to GPU-accelerated Autark maps. Each one has a dataflow you can import and a step-by-step walkthrough, and they are seeded into the hosted instances, so you can open them without installing anything.

🐳 Curio supports a Docker-based setup for easier installation and orchestration of all components. See the [usage guide](docs/USAGE.md) for instructions on running Curio with Docker.

🌐 To host a multi-user instance on your own server with HTTPS, see the [deployment guide](docs/DEPLOYMENT.md).

If you'd like to contribute, see the [contributions](docs/CONTRIBUTING.md) and [architecture](docs/ARCHITECTURE.md) documents for guidelines.

---

## Citation

```
@ARTICLE{moreira2025curio,
  author={Moreira, Gustavo and Hosseini, Maryam and Veiga, Carolina and Alexandre, Lucas and Colaninno, Nicola and de Oliveira, Daniel and Ferreira, Nivan and Lage, Marcos and Miranda, Fabio},
  journal={IEEE Transactions on Visualization and Computer Graphics},
  title={Curio: A Dataflow-Based Framework for Collaborative Urban Visual Analytics},
  year={2025},
  volume={31},
  number={1},
  pages={1224-1234},
  doi={10.1109/TVCG.2024.3456353}
}
```

## License

Curio is MIT Licensed. Free for both commercial and research use.

## Acknowledgements

Curio and the Urban Toolkit have been supported by the National Science Foundation (NSF) (Awards [#2320261](https://www.nsf.gov/awardsearch/showAward?AWD_ID=2320261), [#2330565](https://www.nsf.gov/awardsearch/showAward?AWD_ID=2330565), and [#2411223](https://www.nsf.gov/awardsearch/showAward?AWD_ID=2411223)), Discovery Partners Institute (DPI), and IDOT.
