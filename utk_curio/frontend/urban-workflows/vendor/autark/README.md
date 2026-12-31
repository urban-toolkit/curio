Curio installs autk-compute, autk-db, autk-map, autk-plot and autk-grammar from the tarballs in this folder, in place of their releases on npm, until those releases hold their changes.

## autk-compute

`urban-toolkit-autk-compute-5.0.0-curio.2.tgz` is `@urban-toolkit/autk-compute` 5.0.0, from its tag `@urban-toolkit/autk-compute@5.0.0` (`27750076fdacf02151cc8eb27947717d54d32c59`), with two commits on top, packed at `9034302a63ae79a47fe089da663f7992b834ec71`.

With the first, `5021901de3fe30db4057064d8447cfce35e93e3f`, its render pipeline takes three options more, which autk-grammar's render and impact passes use:

- `layers[].countAs`: the class a layer's pixels count under. 5.0.0 counts them under its `type` alone;
- `viewpoints.samples`: the looks themselves, each an eye and the point it looks at. 5.0.0 has one `sampling` for every row;
- `aggregation: { type: 'objects', coverage: 'tile-pixels' }`: how many pixels show each object, as Autark's main counts them (`76a84181`). 5.0.0 says only which looks show it.

A pass without them gives 5.0.0's numbers. The pass also hands the graphics card its looks in several jobs where one would be long, the bound of urban-toolkit/autark#166, so a large scene does not hang the page.

The second, `96c6e1071810d0edc5ca45f7a1f648e02f1634d1`, brings what autk-grammar's `shade` pass runs on, from Autark's main at `dde19326`, by the names it has there:

- `ComputeRender.prepare`: a city drawn from many directions, and for each point whether something stands between it and the sun;
- `ComputeRaycast`: rays through a city's triangles, and whose triangles they meet;
- `GpuWorkspace` and `ComputeGpgpu.reduceRuns`: tables that stay on the graphics card between steps, and runs added up over them.

It was built with Node 26 from the tag's lockfile: `npm ci`, then autk-core's and autk-compute's builds. Its version was set to `5.0.0-curio.2` in autk-compute's `package.json`, then `npm pack`. Its dependencies are 5.0.0's. 5.0.0 ignores each of the three options without a word, and has none of the second commit's calls, so the grammar asks the autk-compute it runs with whether it knows them, and a pass that needs one it does not know is refused.

- SHA-256: `5ccc696caa6ef08a63cff09d2e21286ee9896efba0df2c2765a4910342bc2b9e`
- npm integrity: `sha512-V08z4npsy/U2x/uac1GXe69k+DS9qCXOIEfsdLB8tW9T/KJiFroR1VwUVgaGYDEvAzAK1nRvDv4v/o2+hQNb7w==`

## autk-db

`urban-toolkit-autk-db-5.0.0-curio.1.tgz` is `@urban-toolkit/autk-db` 5.0.0, from its tag `@urban-toolkit/autk-db@5.0.0` (`27750076fdacf02151cc8eb27947717d54d32c59`), with the one commit of urban-toolkit/autark#161 on top:

- `360cccb7572f95c951ef3b108b23ae40a1be2996` (`d90c5627` on the tag): `destroy()` ends a database's DuckDB-Wasm worker at once. In 5.0.0 it waits for a start under way and for the database's connection to close, so a worker that answers neither keeps it from settling and keeps running.

It was built with Node 26 from the tag's lockfile: `npm ci`, then autk-core's and autk-db's builds. Its `dist/` is 5.0.0's file for file, and only the files that commit changes differ: `browser.js`, `node.js` and `autk-db.umd.cjs` with their maps, and the declarations of `db`, `duckdb-browser` and `duckdb-node`. Its version was set to `5.0.0-curio.1` in autk-db's `package.json`, then `npm pack`. Its dependencies are 5.0.0's, DuckDB-Wasm `1.33.1-dev57.0` among them.

- SHA-256: `79a2b1a5256d91c125557e98cece9886621f6da11a5d1637c5b948477fc3fdf5`
- npm integrity: `sha512-kxITywMVIvD5LC7HNqKjFbDwE80HHkhiHM2WgwSfAe1upnZdaNpH0O4h4IS2ASumD7QR3Ux7k9Y8neaGOxiW/w==`

Both of Curio's npm trees install it: the frontend's `package.json` names it as `file:vendor/autark/urban-toolkit-autk-db-5.0.0-curio.1.tgz`, and the repository's, which installs the sandbox's Node.js packages, as `file:utk_curio/frontend/urban-workflows/vendor/autark/urban-toolkit-autk-db-5.0.0-curio.1.tgz`. A pip install's launcher writes it beside the `package.json` it writes in `.curio/nodejs`. autk-grammar asks for autk-db `^5.0.0`, which the prerelease does not satisfy, so each tree's `overrides` give autk-grammar this copy too.

## autk-map

`urban-toolkit-autk-map-5.0.0-curio.6.tgz` is `@urban-toolkit/autk-map` 5.0.0, from its tag `@urban-toolkit/autk-map@5.0.0` (`27750076fdacf02151cc8eb27947717d54d32c59`), with the changes of five pull requests and a lens on top, packed at `32c36e176d126efa544712ad783e77b495de735d`:

- urban-toolkit/autark#162: a map's tiles can be selected. The map's layer menu shows the Hover and Click button on a basemap too, and a layer that loses its selection in that menu reports an empty pick.
- urban-toolkit/autark#163: a tile's address can name the tile by its edges, `{bbox-epsg-3857}`, as well as by `{z}`, `{x}` and `{y}`.
- urban-toolkit/autark#164: beside the empty parts of a map tile or a raster, the color next to them fades out. 5.0.0 draws a dark line there.
- urban-toolkit/autark#174: a raster is colored once, when it is drawn, and each of its distinct values once. 5.0.0 colors every cell at each load and each new color map.
- urban-toolkit/autark#175, its changes of autk-map:
  - the arrows between a map's regions, and the shapes of its own drawing tools, are drawn by the map in its canvas, where 5.0.0 lays an SVG over it. An arrow takes its selection's color, where 5.0.0 draws every one in the same;
  - borders and thin lines stay whole on a map with terrain, where 5.0.0 breaks up or loses those of a small map, and a small map asks for as many map tiles as a flat one;
  - a selected or hovered area keeps its layer's opacity, and never less than one half, where 5.0.0 fills it;
  - `updateRenderInfo(id, params, { keepSelection: true })` keeps what the other layers have selected as a layer takes the clicks;
  - `getTileStats` says `idle` once the last map tiles are drawn, where 5.0.0 says it once they came.
- `423891332429e4b45deed8f35c62820c60e03766`: a lens, a rectangle on the ground that people drag over a map (`setLens`, `MapEvent.LENS`), which draws the layers whose render state has `isLens` inside it alone. 5.0.0 has none.

Two fixes that Autark's main has of its own come with them. A double-click on a hidden layer is dropped, where 5.0.0 applies it once the layer is shown again. A message about a tile that failed leaves out the query of its address, where 5.0.0 shows the address whole.

It was built with Node 26 from the tag's lockfile: `npm ci`, then autk-core's and autk-map's builds. Its `dist/` is 5.0.0's file for file but for `autk-map.js` and `autk-map.umd.cjs` with their maps, and the declarations of `api`, `events-mouse`, `index`, `layer`, `layer-raster`, `layer-tiles`, `layer-triangles3D`, `map`, `map-flat`, `map-picking`, `map-style`, `map-terrain`, `map-ui`, `pipeline`, `pipeline-triangle-raster`, `region-drawer`, `renderer`, `selection-overlay`, `tile-loader`, `tile-source`, `tile-view`, `types-events` and `types-layers`; the declarations of `drawn-shapes`, `map-lens`, `mipmaps`, `pipeline-tile-marks`, `tile-marks` and `tile-set` are new. Its version was set to `5.0.0-curio.6` in autk-map's `package.json`, then `npm pack`. Its dependencies are 5.0.0's.

- SHA-256: `6a3d72c6796973c95b0ae60862ac93044d2c677cfe01d3f97c382e0673db6465`
- npm integrity: `sha512-1u/xKufujHje38MAPIhGOZuWcIoOYttm3NA9l6Pfy9m1MYz0tBZYb+QgQqQqgMU1glXXVTvtdA2aDcGpB3hNvQ==`

## autk-plot

`urban-toolkit-autk-plot-5.0.0-curio.1.tgz` is `@urban-toolkit/autk-plot` 5.0.0, from its tag `@urban-toolkit/autk-plot@5.0.0` (`27750076fdacf02151cc8eb27947717d54d32c59`), with the changes of autk-plot in urban-toolkit/autark#175 on top, packed at `e56e3bf49b319fbf8da0a71c23264a3bbad0d4d6`:

- a plot's axis titles, and its tick labels where they are crowded, stand at any scale of the page where they do at full size. 5.0.0 places them by the page's scale, which the canvas's zoom sets;
- a brush on an axis of parallel coordinates takes the lines whose value there it covers. 5.0.0 also takes a line that passes the brush within 10 pixels of the axis, and can take one with no value there.

It was built and packed as autk-map was. Its `dist/` is 5.0.0's file for file but for `autk-plot.js` and `autk-plot.umd.cjs` with their maps, and the declarations of `plot-base-interactive` and `plots/registered`. Its dependencies are 5.0.0's.

- SHA-256: `ec59d77b8c4eaafd957eeed758f7524f01d69979c0d4eba54bcc17346a9a0e2b`
- npm integrity: `sha512-LL4nWIDHwHPVnxVKtiDj0NIclSG7ATN0vqLUGExmUJyHay6k4BpyEYJvQg1arEh5KSljiEL3hNmL6kjGXoFAyQ==`

## autk-grammar

`urban-toolkit-autk-grammar-5.7.5-curio.5.tgz` is `@urban-toolkit/autk-grammar` 5.7.5, from its tag `@urban-toolkit/autk-grammar@5.7.5` (`632c5f883751488ed7b4f76e944b4430ed4e9bb9`), with eight commits on top, packed at `622cc8bef68d88026f9c86a6e67749c93140508b`:

- the one of urban-toolkit/autk-grammar#55, `d8bf5bdc99ee6709d705814fa6c9abdf363b2988`: a density plot of groups with no `axisLabels` titles its axes by its numbers and by their density. 5.7.5 titles them by the groups and the numbers;
- `fbb37a3`: an entry of a plot's `axis` can be a group of columns, `{ "startsWith": "share_" }`, on parallel coordinates and tables;
- `d8a1052`: a windows pass takes `rowHeight` in place of `floors`, `columns` and `indexColumnName`, and a map draws its table with each window upright on its wall (`layerType: "windows"`, `replaces`);
- `f46daf7`: a map's camera stands at a row of a table (`camera.standAt`);
- `71aa768`: a render pass looks each row's own way (`viewpoints.direction`) and counts by class (`aggregation.by`, `classProperty`);
- `12e6ac8`: the `impact` pass, which compares what is seen in two cities from the same places;
- `18b7230`: the `shade` pass, which measures where buildings cast shade and for how long, or names those that cast it;
- `622cc8b`: a map's `lens`, where it starts or whose lens it shares, and the layers in it (`isLens`).

A map that stands at a row, and a pass with any of the keys of `71aa768` or `12e6ac8`, refuse a workspace that is not in meters. A `shade` pass measures in meters by itself, and a map refuses its raster in a workspace of another system than the one it was measured in. A run refuses a `lens` with an autk-map that has none, as 5.0.0.

It was built with Node 26 from that commit's lockfile: `npm ci`, then the builds of `grammar` and `adapters/autk`. Its version was set to `5.7.5-curio.5` in `adapters/autk`'s `package.json`, then `npm pack`. Its dependencies are 5.7.5's.

- SHA-256: `2971f92f3f4ac4d3b85248eed57d8bf8e027c6311c490229e1034447cfb53fb4`
- npm integrity: `sha512-x/6UhZ8MxIHlcVnpkZAvamZVngeADADWXgbLM129frKmNYaM3xo5StZOTCB2lLxhH8i+LKdToiwK+zoQPCkO/Q==`

Curio's copy of the grammar's schema, `utk_curio/backend/app/agents/schemas/autk-grammar.v1.json`, is this tarball's, written by `python scripts/sync_autk_schema.py --tarball utk_curio/frontend/urban-workflows/vendor/autark/urban-toolkit-autk-grammar-5.7.5-curio.5.tgz`. Its record names the tarball, and the script's `--check` compares the copy with it.

## Who installs them

The frontend's tree alone installs autk-compute, autk-map, autk-plot and autk-grammar from here: its `package.json` names each tarball as `file:vendor/autark/<tarball>`, and its `overrides` give autk-grammar, which asks for autk-compute, autk-map and autk-plot `^5.0.0`, these copies too. The repository's tree runs no pass and draws no map and no plot. It takes autk-grammar 5.7.5 from npm, for its data entry, which 5.7.5-curio.5 leaves as it was, and keeps the 5.0.0 of autk-compute, autk-map and autk-plot that autk-grammar brings. A pip install carries the page as it was built, so `MANIFEST.in` leaves these four out.

Once a release holds a package's changes, Curio installs that release from npm again and its tarball goes, and with the last one this folder. For autk-grammar, `python scripts/sync_autk_schema.py --version <release>` then copies the release's schema.
