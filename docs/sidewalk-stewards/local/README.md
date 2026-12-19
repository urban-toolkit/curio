# Optional local map integration

Use this companion page to try the three packages together on a trusted local Curio instance. Curio's standard page has no public interface for these packages to obtain the live map. The extra page compiles the same frontend and a small entry together, so they share one map registry. It leaves the regular page, stock build, source files, native Map Editor and Autark dependencies in place.

## Build and open

From the Curio checkout root, with Curio’s frontend dependencies installed, run the following commands. Use the Node version specified by the frontend.

```sh
frontend="$PWD/utk_curio/frontend/urban-workflows"
local="$PWD/docs/sidewalk-stewards/local"
work=$(mktemp -d)
node "$local/test.cjs" "$frontend"
node "$local/build.cjs" "$frontend" "$work/page"
```

Keep a local test instance of Curio running. Use a separate test project, since both frontends talk to the same backend and changes to workflows are real. In the same shell, with the Curio Python environment active, serve this build on an unused loopback port. This example uses the default local backend address.

```sh
python -c 'import sys
from utk_curio.cli.static_server import run_spa_static_server
run_spa_static_server(sys.argv[1], 8091, backend_url="http://127.0.0.1:5002", host="127.0.0.1")' "$work/page"
```

Open [the companion page](http://127.0.0.1:8091) and sign in to the test instance. If the instance restricts frontend origins, its allowlist must include this exact origin. Stop this extra page with Ctrl+C. The standard frontend remains available throughout.

## Wiring and scope

1. Connect **Map Editor → Autark** with a data edge and run the map. That edge causes Curio to register the map. An interaction edge alone is insufficient. For a multi-view node, link the editor to the desired map pane through its interaction handle. Otherwise Curio uses the first map.
2. Configure each package to target the same Autark node. Keep the regular data and interaction edges for edits and selections. The bridge only supplies access to the registered map.
3. Use Model Studio for tile focus, previews and highlights, Typology Studio for review overlays and marking locations, and Street Vision for picking a point and showing its camera pointer. Each requires its own inputs, settings and running map. Live Google panorama requests are optional and external. Leave them disabled for local-only work.

The compatibility global `window.curioRecifeLiveMap` exposes only `editMap`, `editMapLayerId`, `onMapSession` and `toMercator`. It installs only at the top level on HTTP or HTTPS loopback pages with a loopback backend. It exports no session publishers, edit callbacks or registration functions. The live map itself is mutable. Use trusted scripts and packages only. The guard checks where the page runs. It does not intercept outbound requests.

This build supplies no model services, credentials, datasets, package installation or control over map editing. It depends on internal frontend modules and may require adjustment after a Curio update. The test bundles the real map registry and checks a synthetic map's registration, layer lookup, subscription, removal, host restrictions and output isolation. It does not exercise WebGPU, inference or external imagery. Keep generated assets local. Third-party frontend bundles can embed build paths.
