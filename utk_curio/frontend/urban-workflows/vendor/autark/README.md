Curio installs autk-db from the tarball in this folder, in place of its 5.0.0 release on npm, until Autark releases its change.

`urban-toolkit-autk-db-5.0.0-curio.1.tgz` is `@urban-toolkit/autk-db` 5.0.0, from its tag `@urban-toolkit/autk-db@5.0.0` (`27750076fdacf02151cc8eb27947717d54d32c59`), with the one commit of urban-toolkit/autark#161 on top:

- `360cccb7572f95c951ef3b108b23ae40a1be2996` (`d90c5627` on the tag): `destroy()` ends a database's DuckDB-Wasm worker at once. In 5.0.0 it waits for a start under way and for the database's connection to close, so a worker that answers neither keeps it from settling and keeps running.

It was built with Node 26 from the tag's lockfile: `npm ci`, then autk-core's and autk-db's builds. Its `dist/` is 5.0.0's file for file, and only the files that commit changes differ: `browser.js`, `node.js` and `autk-db.umd.cjs` with their maps, and the declarations of `db`, `duckdb-browser` and `duckdb-node`. Its version was set to `5.0.0-curio.1` in autk-db's `package.json`, then `npm pack`. Its dependencies are 5.0.0's, DuckDB-Wasm `1.33.1-dev57.0` among them.

- SHA-256: `79a2b1a5256d91c125557e98cece9886621f6da11a5d1637c5b948477fc3fdf5`
- npm integrity: `sha512-kxITywMVIvD5LC7HNqKjFbDwE80HHkhiHM2WgwSfAe1upnZdaNpH0O4h4IS2ASumD7QR3Ux7k9Y8neaGOxiW/w==`

Both of Curio's npm trees install it: the frontend's `package.json` names it as `file:vendor/autark/urban-toolkit-autk-db-5.0.0-curio.1.tgz`, and the repository's, which installs the sandbox's Node.js packages, as `file:utk_curio/frontend/urban-workflows/vendor/autark/urban-toolkit-autk-db-5.0.0-curio.1.tgz`. A pip install's launcher writes it beside the `package.json` it writes in `.curio/nodejs`. autk-grammar asks for autk-db `^5.0.0`, which the prerelease does not satisfy, so each tree's `overrides` give autk-grammar this copy too.

Once Autark releases the change, Curio installs that release from npm again, and this folder goes. Until then the wheel, which carries this tarball, is over PyPI's 100 MiB file limit, and `scripts/check_dist_sizes.py` stops a release to PyPI before its upload.
