Curio installs autk-db and autk-map from the tarballs in this folder, in place of their 5.0.0 releases on npm, until Autark releases their changes.

## autk-db

`urban-toolkit-autk-db-5.0.0-curio.1.tgz` is `@urban-toolkit/autk-db` 5.0.0, from its tag `@urban-toolkit/autk-db@5.0.0` (`27750076fdacf02151cc8eb27947717d54d32c59`), with the one commit of urban-toolkit/autark#161 on top:

- `360cccb7572f95c951ef3b108b23ae40a1be2996` (`d90c5627` on the tag): `destroy()` ends a database's DuckDB-Wasm worker at once. In 5.0.0 it waits for a start under way and for the database's connection to close, so a worker that answers neither keeps it from settling and keeps running.

It was built with Node 26 from the tag's lockfile: `npm ci`, then autk-core's and autk-db's builds. Its `dist/` is 5.0.0's file for file, and only the files that commit changes differ: `browser.js`, `node.js` and `autk-db.umd.cjs` with their maps, and the declarations of `db`, `duckdb-browser` and `duckdb-node`. Its version was set to `5.0.0-curio.1` in autk-db's `package.json`, then `npm pack`. Its dependencies are 5.0.0's, DuckDB-Wasm `1.33.1-dev57.0` among them.

- SHA-256: `79a2b1a5256d91c125557e98cece9886621f6da11a5d1637c5b948477fc3fdf5`
- npm integrity: `sha512-kxITywMVIvD5LC7HNqKjFbDwE80HHkhiHM2WgwSfAe1upnZdaNpH0O4h4IS2ASumD7QR3Ux7k9Y8neaGOxiW/w==`

Both of Curio's npm trees install it: the frontend's `package.json` names it as `file:vendor/autark/urban-toolkit-autk-db-5.0.0-curio.1.tgz`, and the repository's, which installs the sandbox's Node.js packages, as `file:utk_curio/frontend/urban-workflows/vendor/autark/urban-toolkit-autk-db-5.0.0-curio.1.tgz`. A pip install's launcher writes it beside the `package.json` it writes in `.curio/nodejs`. autk-grammar asks for autk-db `^5.0.0`, which the prerelease does not satisfy, so each tree's `overrides` give autk-grammar this copy too.

## autk-map

`urban-toolkit-autk-map-5.0.0-curio.3.tgz` is `@urban-toolkit/autk-map` 5.0.0, from its tag `@urban-toolkit/autk-map@5.0.0` (`27750076fdacf02151cc8eb27947717d54d32c59`), with the changes of three pull requests on top, packed at `7466021cb547fe855b9348b977b2a12c701f77d9`:

- urban-toolkit/autark#162: a map's tiles can be selected. The map's layer menu shows the Hover and Click button on a basemap too, and a layer that loses its selection in that menu reports an empty pick.
- urban-toolkit/autark#163: a tile's address can name the tile by its edges, `{bbox-epsg-3857}`, as well as by `{z}`, `{x}` and `{y}`.
- urban-toolkit/autark#174: a raster is colored once, when it is drawn, and each of its distinct values once. 5.0.0 colors every cell at each load and each new color map.

Two fixes that Autark's main has of its own come with them. A double-click on a hidden layer is dropped, where 5.0.0 applies it once the layer is shown again. A message about a tile that failed leaves out the query of its address, where 5.0.0 shows the address whole.

It was built with Node 26 from the tag's lockfile: `npm ci`, then autk-core's and autk-map's builds. Its `dist/` is 5.0.0's file for file but for `autk-map.js` and `autk-map.umd.cjs` with their maps, and the declarations of `api`, `index`, `layer`, `layer-raster`, `layer-tiles`, `map`, `map-picking`, `map-ui`, `tile-loader`, `tile-source`, `tile-view` and `types-events`; the declarations of `tile-set`, `tile-marks` and `pipeline-tile-marks` are new. Its version was set to `5.0.0-curio.3` in autk-map's `package.json`, then `npm pack`. Its dependencies are 5.0.0's.

- SHA-256: `faaf611ff0584883671053d244b63fca0e681ededf7e6c70038f1b30e2d4e338`
- npm integrity: `sha512-lgnxWq1u51yzBBKY0Qlo2ShkpCmowfkoL4ebrsBt2tWWaE5HlmB+0zlJIEX92OhWWt+PUOB0JbufOivB241RZA==`

The frontend's tree alone installs it: its `package.json` names it as `file:vendor/autark/urban-toolkit-autk-map-5.0.0-curio.3.tgz`, and its `overrides` give autk-grammar, which asks for autk-map `^5.0.0`, this copy too. The repository's tree draws no map, and keeps the 5.0.0 from npm that autk-grammar brings. A pip install carries the page as it was built, so `MANIFEST.in` leaves this tarball out.

Once Autark releases a package's changes, Curio installs that release from npm again and its tarball goes, and with the last one this folder.
