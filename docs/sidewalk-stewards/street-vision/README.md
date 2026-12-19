# Street Vision for the Sidewalk Stewards workflow

This optional package adapts the Street View Panorama node for Curio. See the [node guide](curio.streetvision@1/README.md) for point inputs, browser keys and privacy. The node can be installed independently. No Street View backend routes, model weights or image archives are included.

## Build and verify locally

Set `frontend` to the absolute path of `utk_curio/frontend/urban-workflows` in a checkout with its frontend dependencies installed. From this directory run the following commands with Node 22 or newer.

```sh
work=$(mktemp -d)
node build.cjs "$frontend" "$work/curio.streetvision@1"
node test.cjs "$frontend"
(cd "$work/curio.streetvision@1" && zip -q -r ../Street-Vision.curio.zip manifest.json scripts sources README.md)
```

Import `Street-Vision.curio.zip` through Node Catalog and attach it to a project. The build uses the checkout’s map projection helper and shares Curio’s React and React Flow instances. It writes to a fresh output directory. The offline tests cover point inputs, an explicit keyed map selection, behavior without a key and the optional Stewards camera pointer through a simulated bridge. They do not exercise live Google imagery.

## Workflow connections

Add **Street View Panorama**. Enter coordinates manually, connect an upstream point, or link an Autark point layer via an Interaction edge. Keyed selections offer **View selected point** for a single location with numeric longitude and latitude. The viewer never guesses a position from a multi-selection. The older working copy’s direct map picker remains optional.

The node registers the `curio.streetvision/street-view-panorama` template under the `curio.streetvision@1` package. Curio hosts that already contain the older package should use a separate test profile. Replacing a package can affect other projects, particularly workflows that still use the retired Fetcher.
