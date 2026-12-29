"""Per-dataset E2E coverage recipes for the committed Data Catalog.

Shared by two layers that must agree on *which* datasets exist and *how* each
one is exercised:

* ``tests/test_frontend/test_dataset_catalog_datasets_e2e.py`` drives a browser
  per dataset - install it, load it through a Data Loading node, feed a
  consumer - and asserts the markers named here.
* ``tests/test_datasets/test_catalog_dataset_coverage.py`` re-parametrizes over
  the same list without a browser, so a dataset whose file is missing or whose
  format has no recipe fails in milliseconds instead of after a Chromium boot.

Stdlib at *import* time (``csv``/``json``): the fast guard must import this
without pulling Playwright in. ``pyarrow`` and ``rasterio``/``numpy`` are
imported lazily inside the parquet and geotiff expectations, so collection stays
in the milliseconds - and both are declared dependencies of ``curio.builtin@1``
and ``curio.weather@1``, which ``python curio.py setup`` installs before any
suite runs. The NetCDF expectations read the file through the sandbox's own
reader (xarray and netCDF4, ``curio.builtin@1`` dependencies).

WHY THE COMMITTED FILE IS THE ORACLE, NOT THE MANIFEST
------------------------------------------------------
``manifest.json`` is decorative metadata that has drifted from the fixtures it
describes: ``acs-neighborhood-profile`` advertises ``rowCount: 2408`` over 3
committed rows, and ``chicago-community-areas`` advertises ``featureCount: 77``
/ ``MultiPolygon`` over 2 committed ``Polygon`` features. Every expectation here
is therefore parsed out of the data file itself. (This generalises
``_expected_row_count`` in ``test_canvas_authoring_e2e.py``, which makes the
same point for the CSV alone.)

MARKER FORMAT
-------------
A node's inline output box is read as one flat string, so a bare ``"MARKER 3"``
substring check also matches ``"MARKER 30"``. Markers are emitted - and
asserted - fully delimited as ``NAME=value;``.
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from utk_curio.backend.app.datasets.domain.manifest import (
    DatasetManifest,
    load_dataset_manifest,
)
from utk_curio.backend.app.datasets.infrastructure.storage import list_catalog_datasets


@dataclass(frozen=True)
class CatalogDataset:
    """One committed catalog entry, as both test layers see it."""

    root: Path
    manifest: DatasetManifest

    @property
    def dataset_id(self) -> str:
        return self.manifest.id

    @property
    def data_file(self) -> Path:
        return self.root / self.manifest.data_file

    @property
    def slug(self) -> str:
        """Dot-free stem for a screenshot baseline filename.

        ``save_workflow_test_screenshot`` runs its argument through
        ``os.path.splitext``, so a raw dataset id would be truncated at its
        last dot - collapsing the two ``data.utk.*`` geojson params onto
        one baseline file.
        """
        return "dataset-" + self.manifest.id.replace(".", "-")


def _tracked_catalog_dirs() -> set[str] | None:
    """Directory names under ``datasets/`` that git actually tracks.

    ``None`` when git cannot answer (no repo, no git on PATH), in which case the
    caller falls back to "everything on disk" - degrading to the old behaviour
    rather than silently testing nothing.
    """
    import subprocess
    from pathlib import Path

    try:
        out = subprocess.run(
            ["git", "ls-files", "--", "datasets/"],
            cwd=Path(__file__).resolve().parents[3],
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return None
    dirs = {
        rel.split("/", 2)[1]
        for rel in out.splitlines()
        if rel.startswith("datasets/") and rel.count("/") >= 2
    }
    return dirs or None


def catalog_datasets() -> list[CatalogDataset]:
    """Every dataset in the committed catalog, sorted by id.

    The single source of truth both test layers parametrize over, so adding a
    directory under ``datasets/`` adds a test rather than needing one written.

    "Committed" is load-bearing and was not enforced: this scanned the directory,
    so anything published into ``datasets/`` from a running Curio - which is
    exactly what the Publish button does - became a parametrized case asserting
    invariants that only apply to the datasets this repo ships (marker files,
    counts matching a committed CSV). A user publishing their own data broke the
    suite, which is the opposite of what a coverage test should do.
    """
    tracked = _tracked_catalog_dirs()
    found = [
        CatalogDataset(root=root, manifest=load_dataset_manifest(root))
        for root in list_catalog_datasets()
        if tracked is None or root.name in tracked
    ]
    return sorted(found, key=lambda entry: entry.dataset_id)


#: The recorded corpus the suites read for a portal or a bucket: the stand-in
#: for a bucket on CI, which mounts none and opens no socket.
CORPUS = Path(__file__).resolve().parent / "test_discovery" / "fixtures"


def _source_of(dataset: CatalogDataset):
    """The Discovery source a committed collection is of. None for every other
    dataset."""
    if dataset.manifest.format != "collection":
        return None
    from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
    from utk_curio.backend.app.discovery.infrastructure.storage import source_dir

    return load_source_manifest(source_dir((dataset.manifest.collection or {})["sourceId"]))


def bucket_source(dataset: CatalogDataset):
    """The Discovery source a committed collection's files are in, when it is
    a bucket: read through its mount where the deployment mounts it, and once
    **Cache files** has copied them elsewhere. None for every other dataset,
    a folder's collection, whose files are on this machine, among them."""
    source = _source_of(dataset)
    if source is None or source.provider.type == "folder" or source.is_service:
        return None
    return source


def bucket_collections() -> list[CatalogDataset]:
    """Every committed collection whose files are in a bucket (:func:`bucket_source`)."""
    return [dataset for dataset in catalog_datasets() if bucket_source(dataset) is not None]


def photo_of(dataset: CatalogDataset):
    """A committed photo that its service gives as map tiles, as its source's
    manifest has it: the Discovery source, and the photo there. None for every
    other dataset."""
    source = _source_of(dataset)
    photo = source.resource(dataset.manifest.collection["resource"]) if source is not None else None
    return (source, photo) if photo is not None and photo.request is not None else None


def committed_photos() -> list[CatalogDataset]:
    """Every committed photo that comes as map tiles (:func:`photo_of`)."""
    return [dataset for dataset in catalog_datasets() if photo_of(dataset) is not None]


def recorded_bucket(source, resource: str) -> tuple[dict[str, int], set[str]]:
    """What :data:`CORPUS` holds of the bucket *source*'s resource *resource*:
    each file the listing an add of it reads lists, by relpath, with its
    size, and the relpaths of those it serves whole, as **Cache files** reads
    them."""
    from utk_curio.backend.app.discovery.application import scan
    from utk_curio.backend.app.discovery.infrastructure.transport import FixtureDiscoveryTransport
    from utk_curio.backend.app.discovery.providers import build_storage

    transport = FixtureDiscoveryTransport(CORPUS)
    provider = build_storage(source, transport)
    result = scan.scan(source, provider, specs=[source.resource(resource)])
    listed = {found.relpath: found.size for group in result.groups for found in group.files}
    return listed, {relpath for relpath in listed if provider.file_url(relpath) in transport.index}


@dataclass(frozen=True)
class FormatPlan:
    """How to consume - and what to assert about - one dataset format."""

    #: The code of the Data Loading node a drop of the dataset on the canvas
    #: makes, whose Data widget holds the dataset: the node's starter, or what
    #: a drop writes from it for the format (``widgetLoaderCode`` in
    #: ``datasetLoaderSnippets.ts``).
    loader_code: str
    #: Downstream Python Computation source. Prints ``NAME=value;`` markers and
    #: returns a frame the view stage (if any) can chart.
    transform_code: str
    #: Vega-Lite spec for a third, view node - or ``None`` for no view stage.
    vega_spec: str | None
    #: Marker name -> expected value, parsed from the committed data file.
    expectations: Callable[[Path], dict[str, str]]
    #: Code the test appends to the loader, for a format whose value stays in
    #: the loader's own code (``KEPT_IN_CODE`` in ``datasetLoaderSnippets.ts``:
    #: a node's output cannot carry it). The loader uses the value there and
    #: returns a table its consumer reads.
    loader_suffix: str | None = None


#: Data Loading's starter (``packages/curio.builtin@1/sources/data-loading.py``),
#: which loads what its Data widget holds and hands it on.
_STARTER = "data = curio_load_data([!! data !!])\nreturn data\n"

#: A GeoTIFF's loader names its window, ``bounds``, so its node shows it.
_GEOTIFF_LOADER = "data = curio_load_data([!! data !!], bounds=None)\nreturn data\n"

#: An xarray Dataset cannot leave its node, so the loader keeps it in the code.
_NETCDF_LOADER = (
    "ds = curio_load_data([!! data !!])\n"
    "# ds cannot leave this node: return a table, a raster or a value made from it.\n"
)


_CSV_TRANSFORM = '''df = input_0
print("CURIO_E2E_ROWS=%d;" % len(df))
print("CURIO_E2E_COLS=%s;" % ",".join(map(str, df.columns)))
return df
'''


def _csv_expectations(data_file: Path) -> dict[str, str]:
    with open(data_file, newline="", encoding="utf-8") as handle:
        rows = [row for row in csv.reader(handle) if row]
    assert rows, f"{data_file} has no rows at all"
    header, body = rows[0], rows[1:]
    return {
        "CURIO_E2E_ROWS": str(len(body)),
        "CURIO_E2E_COLS": ",".join(header),
    }


# Geometry *bounds*, deliberately, not ``.area``: area on an EPSG:4326 frame
# emits a geographic-CRS UserWarning into the output box for no extra signal,
# while bounds are equally impossible to compute unless geopandas really parsed
# the coordinates.
_GEOJSON_TRANSFORM = '''import pandas as pd

gdf = input_0
bounds = gdf.geometry.bounds
widths = (bounds["maxx"] - bounds["minx"]).tolist()
print("CURIO_E2E_FEATURES=%d;" % len(gdf))
print("CURIO_E2E_GEOM=%s;" % ",".join(sorted(set(gdf.geom_type))))
print("CURIO_E2E_WIDTH_POSITIVE=%d;" % int(all(w > 0 for w in widths)))
return pd.DataFrame({
    "feature": [str(i) for i in range(len(gdf))],
    "width": widths,
})
'''

# No ``data`` block in these specs: the vis-vega node injects its upstream rows
# as the spec's data when it compiles, so one written here would be inert.
_GEOJSON_VEGA_SPEC = json.dumps(
    {
        "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
        "description": "Per-feature bounding-box width of the loaded geometry.",
        "mark": "bar",
        "encoding": {
            # One category per feature, so per-feature labels and ticks would
            # draw as a solid band.
            "x": {
                "field": "feature",
                "type": "nominal",
                "axis": {"title": "Feature", "labels": False, "ticks": False},
            },
            "y": {
                "field": "width",
                "type": "quantitative",
                "axis": {"title": "Width (deg)"},
            },
        },
    },
    indent=2,
)


def _geojson_expectations(data_file: Path) -> dict[str, str]:
    doc = json.loads(data_file.read_text(encoding="utf-8"))
    features = doc.get("features") or []
    assert features, f"{data_file} carries no features"
    return {
        "CURIO_E2E_FEATURES": str(len(features)),
        "CURIO_E2E_GEOM": ",".join(
            sorted({feature["geometry"]["type"] for feature in features})
        ),
        # Every committed geometry is a real polygon, so no bounding box may be
        # degenerate. A zero here means coordinates were dropped in transit.
        "CURIO_E2E_WIDTH_POSITIVE": "1",
    }


# A layer of points (plan_for picks it when every feature is a point): a
# point's bounding box has no width, so the polygon recipe's check cannot hold
# for one. The layer's extent must span an area instead, which dropped
# coordinates cannot, and the view charts each point at its longitude and
# latitude, which it can only draw if the coordinates parsed.
_GEOJSON_POINTS_TRANSFORM = '''import pandas as pd

gdf = input_0
west, south, east, north = gdf.total_bounds
print("CURIO_E2E_FEATURES=%d;" % len(gdf))
print("CURIO_E2E_GEOM=%s;" % ",".join(sorted(set(gdf.geom_type))))
print("CURIO_E2E_EXTENT_POSITIVE=%d;" % int(east > west and north > south))
return pd.DataFrame({
    "feature": [str(i) for i in range(len(gdf))],
    "longitude": gdf.geometry.x.tolist(),
    "latitude": gdf.geometry.y.tolist(),
})
'''

_GEOJSON_POINTS_VEGA_SPEC = json.dumps(
    {
        "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
        "description": "Each loaded point at its longitude and latitude.",
        "mark": "point",
        "encoding": {
            "x": {
                "field": "longitude",
                "type": "quantitative",
                "scale": {"zero": False},
                "axis": {"title": "Longitude (deg)"},
            },
            "y": {
                "field": "latitude",
                "type": "quantitative",
                "scale": {"zero": False},
                "axis": {"title": "Latitude (deg)"},
            },
        },
    },
    indent=2,
)


def _only_points(data_file: Path) -> bool:
    """Whether every feature of a GeoJSON file is a point."""
    features = json.loads(data_file.read_text(encoding="utf-8")).get("features") or []
    return bool(features) and all(
        (feature.get("geometry") or {}).get("type") == "Point" for feature in features
    )


def _geojson_points_expectations(data_file: Path) -> dict[str, str]:
    doc = json.loads(data_file.read_text(encoding="utf-8"))
    features = doc.get("features") or []
    assert features, f"{data_file} carries no features"
    longitudes = [feature["geometry"]["coordinates"][0] for feature in features]
    latitudes = [feature["geometry"]["coordinates"][1] for feature in features]
    assert max(longitudes) > min(longitudes) and max(latitudes) > min(latitudes), (
        f"{data_file}'s points span no area, so the extent check could not tell a dropped coordinate"
    )
    return {
        "CURIO_E2E_FEATURES": str(len(features)),
        "CURIO_E2E_GEOM": "Point",
        "CURIO_E2E_EXTENT_POSITIVE": "1",
    }


# Deliberately not ``return df``: the two violations tables are ~400k rows, and
# pushing one of those through the artifact pipeline is exactly the failure
# docs/examples/03's own loader comment documents ("the inter-node
# serialization times out the frontend with a NetworkError"). A per-column
# non-null count is small, charts cleanly, and still cannot be produced without
# actually decoding the columns.
_PARQUET_TRANSFORM = '''import pandas as pd

df = input_0
cols = [str(c) for c in df.columns]
head = cols[:8]
print("CURIO_E2E_ROWS=%d;" % len(df))
print("CURIO_E2E_NCOLS=%d;" % len(cols))
print("CURIO_E2E_COLS=%s;" % ",".join(head))
# Type, not just shape: curio_load_data tries gpd.read_parquet before
# pd.read_parquet, so this marker is what proves a GeoParquet dataset came back
# as a GeoDataFrame rather than as a plain frame of WKB bytes. Compared by class
# name so this snippet needs no geopandas import of its own.
print("CURIO_E2E_GEO=%d;" % int(type(df).__name__ == "GeoDataFrame"))
return pd.DataFrame({
    "column": head,
    "non_null": [int(df[c].notna().sum()) for c in head],
})
'''


_PARQUET_VEGA_SPEC = json.dumps(
    {
        "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
        "description": "Non-null cell count for the first columns of the table.",
        "mark": "bar",
        "encoding": {
            "x": {"field": "column", "type": "nominal", "axis": {"title": "Column"}},
            "y": {
                "field": "non_null",
                "type": "quantitative",
                "axis": {"title": "Non-null rows"},
            },
        },
    },
    indent=2,
)


def _parquet_expectations(data_file: Path) -> dict[str, str]:
    """Read the parquet footer - schema and row count - without loading the data.

    A hard failure rather than an ``importorskip``: pyarrow is a declared
    dependency of ``curio.builtin@1``, and a skipped expectation is a dataset
    silently losing its only end-to-end proof, which is exactly the lapse
    ``plan_for`` exists to prevent.
    """
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:  # pragma: no cover - environment problem
        raise AssertionError(
            f"reading {data_file.name} needs pyarrow, declared by "
            f"packages/curio.builtin@1; run `python curio.py setup`"
        ) from exc

    parquet_file = pq.ParquetFile(data_file)
    schema = parquet_file.schema_arrow
    names = [str(name) for name in schema.names]
    assert names, f"{data_file} declares no columns"
    row_count = int(parquet_file.metadata.num_rows)
    assert row_count > 0, f"{data_file} has a schema but no rows"
    # GeoParquet stamps a "geo" key into the arrow schema metadata, and that key
    # is what decides the try/except race in the generated loader - so reading it
    # here predicts the type the node will hand downstream.
    is_geo = b"geo" in (schema.metadata or {})
    return {
        "CURIO_E2E_ROWS": str(row_count),
        "CURIO_E2E_NCOLS": str(len(names)),
        # Bounded on purpose: an energy-usage-shaped table carries ~70 columns
        # and a full join would overrun the output box's per-line cap without
        # proving anything the first few do not.
        "CURIO_E2E_COLS": ",".join(names[:8]),
        "CURIO_E2E_GEO": "1" if is_geo else "0",
    }


# Per-band *valid pixel counts*, deliberately, not means or min/max: an integer
# decode count is bit-identical across the two processes that have to agree on
# it (the pytest process computing the expectation and the sandbox process
# printing the marker), whereas a float aggregate can differ in its last digit
# between numpy builds and would make the marker flaky for no extra signal. A
# band that decoded to zero valid pixels is still caught, which is the failure
# that matters: the file transferred but the pixels did not.
_GEOTIFF_TRANSFORM = '''import numpy as np
import pandas as pd

src = input_0
bands = list(range(1, src.count + 1))
valid = []
for band in bands:
    values = np.ma.filled(src.read(band, masked=True).astype("float32"), np.nan)
    valid.append(int(np.isfinite(values).sum()))
print("CURIO_E2E_BANDS=%d;" % src.count)
print("CURIO_E2E_SHAPE=%dx%d;" % (src.width, src.height))
print("CURIO_E2E_DTYPES=%s;" % ",".join(sorted(set(src.dtypes))))
print("CURIO_E2E_VALID=%d;" % sum(valid))
return pd.DataFrame({
    "band": [str(band) for band in bands],
    "valid_pixels": valid,
})
'''


_GEOTIFF_VEGA_SPEC = json.dumps(
    {
        "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
        "description": "Valid (non-nodata, finite) pixel count per raster band.",
        "mark": "bar",
        "encoding": {
            "x": {"field": "band", "type": "nominal", "axis": {"title": "Band"}},
            "y": {
                "field": "valid_pixels",
                "type": "quantitative",
                "axis": {"title": "Valid pixels"},
            },
        },
    },
    indent=2,
)


# The same counts of a raster with more bands than bars can tell apart, such as
# one of a band for each run and time of a simulation (plan_for picks it past
# MOST_BARS bands): a line over the bands' numbers.
_GEOTIFF_MANY_BANDS_VEGA_SPEC = json.dumps(
    {
        "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
        "description": "Valid (non-nodata, finite) pixel count over the raster's many bands.",
        "transform": [{"calculate": "toNumber(datum.band)", "as": "number"}],
        "mark": "line",
        "encoding": {
            "x": {"field": "number", "type": "quantitative", "axis": {"title": "Band"}},
            "y": {
                "field": "valid_pixels",
                "type": "quantitative",
                "axis": {"title": "Valid pixels"},
            },
        },
    },
    indent=2,
)

#: The most bands the geotiff recipe draws as a bar each.
MOST_BARS = 100


def _band_count(data_file: Path) -> int:
    """How many bands a GeoTIFF has, read off its header."""
    import rasterio

    with rasterio.open(data_file) as src:
        return src.count


def _geotiff_expectations(data_file: Path) -> dict[str, str]:
    """Decode every band of the committed raster and count its valid pixels.

    Mirrors ``_GEOTIFF_TRANSFORM`` line for line, including the ``masked=True``
    read and the float32 cast, because the two have to produce the same
    integers. Reads band by band so peak allocation is one band rather than the
    whole cube.
    """
    try:
        import numpy as np
        import rasterio
    except ImportError as exc:  # pragma: no cover - environment problem
        raise AssertionError(
            f"reading {data_file.name} needs rasterio and numpy, declared by "
            f"packages/curio.weather@1 - an OPT-IN catalog package, so a plain "
            f"`python curio.py setup` will NOT install them: its catalog walk is "
            f"scoped to curio.builtin@* unless CURIO_SEED_EXAMPLES=1. Boot once "
            f"with `python curio.py start --with-examples` (what scripts/test.sh "
            f"does before this suite runs), or pip-install them directly. If the "
            f"import fails with a DLL/extension error rather than ModuleNotFound, "
            f"the wheel is installed but broken and needs --force-reinstall."
        ) from exc

    with rasterio.open(data_file) as src:
        assert src.count > 0, f"{data_file} declares no bands"
        valid = 0
        for band in range(1, src.count + 1):
            values = np.ma.filled(src.read(band, masked=True).astype("float32"), np.nan)
            valid += int(np.isfinite(values).sum())
        assert valid > 0, (
            f"{data_file} decoded to zero finite pixels across all "
            f"{src.count} bands - the file is present but carries no data"
        )
        return {
            "CURIO_E2E_BANDS": str(src.count),
            "CURIO_E2E_SHAPE": f"{src.width}x{src.height}",
            "CURIO_E2E_DTYPES": ",".join(sorted(set(src.dtypes))),
            "CURIO_E2E_VALID": str(valid),
        }


# A collection's index is the dataset; its files stay in the source that
# indexed them. ``curio_load_collection`` adds a readable ``path`` for each row, so
# counting the rows whose file opens proves the files were reached, not only
# the index.
_COLLECTION_TRANSFORM = '''import os

media = input_0
print("CURIO_E2E_ROWS=%d;" % len(media))
print("CURIO_E2E_KINDS=%s;" % ",".join(sorted(set(media["kind"]))))
print("CURIO_E2E_READABLE=%d;" % sum(1 for p in media["path"] if p and os.path.isfile(p)))
return media
'''


def _collection_expectations(data_file: Path) -> dict[str, str]:
    """Rows and kinds off the index. Every one of its files is readable: a
    folder's where it is, and a bucket's once **Cache files** has copied it
    (:func:`bucket_source`), which the browser case does first."""
    import pyarrow.parquet as pq

    table = pq.read_table(data_file, columns=["kind"])
    kinds = sorted(set(table.column("kind").to_pylist()))
    assert table.num_rows > 0, f"{data_file} indexes no files"
    return {
        "CURIO_E2E_ROWS": str(table.num_rows),
        "CURIO_E2E_KINDS": ",".join(kinds),
        "CURIO_E2E_READABLE": str(table.num_rows),
    }


# A photo of map tiles is one row with no file: its consumer reads the tile the
# photo is shown by, and CURIO_E2E_READABLE is 1 once that tile's file is there.
_PHOTO_TRANSFORM = '''import os

tiles = curio_load_tiles(input_0, tiles=["{tile}"], zoom={zoom}, most=1)
print("CURIO_E2E_ROWS=%d;" % len(input_0))
print("CURIO_E2E_KINDS=%s;" % ",".join(sorted(set(input_0["kind"]))))
print("CURIO_E2E_READABLE=%d;" % sum(1 for p in tiles["path"] if p and os.path.isfile(p)))
return tiles
'''


# A NetCDF file's loader holds an xarray Dataset, which no node output can
# carry, so the loader describes it: each data variable, its dimensions and
# shape, and how many of its values are finite, proof that the values were read
# and not only the header.
_NETCDF_LOADER_SUFFIX = '''import numpy as np
import pandas as pd

names = list(ds.data_vars)
return pd.DataFrame({
    "variable": names,
    "dims": ["x".join(ds[name].dims) for name in names],
    "shape": ["x".join(str(n) for n in ds[name].shape) for name in names],
    "finite": [int(np.isfinite(ds[name].values).sum()) for name in names],
})
'''

_NETCDF_TRANSFORM = '''df = input_0
print("CURIO_E2E_VARIABLES=%s;" % ",".join(v + ":" + s for v, s in zip(df["variable"], df["shape"])))
print("CURIO_E2E_DIMS=%s;" % ",".join(df["dims"]))
print("CURIO_E2E_FINITE=%d;" % int(df["finite"].sum()))
return df
'''


def _netcdf_expectations(data_file: Path) -> dict[str, str]:
    """Read the committed file as ``curio_load_data`` reads it and describe it
    the way the loader suffix does."""
    import textwrap

    from utk_curio.sandbox.util.catalog_helpers import read_dataset

    namespace: dict = {}
    exec("def describe(ds):\n" + textwrap.indent(_NETCDF_LOADER_SUFFIX, "    "), namespace)
    ds = read_dataset(str(data_file), "netcdf")
    try:
        table = namespace["describe"](ds)
    finally:
        ds.close()
    assert len(table), f"{data_file} holds no data variable"
    assert int(table["finite"].sum()) > 0, f"{data_file} holds no finite value"
    return {
        "CURIO_E2E_VARIABLES": ",".join(v + ":" + s for v, s in zip(table["variable"], table["shape"])),
        "CURIO_E2E_DIMS": ",".join(table["dims"]),
        "CURIO_E2E_FINITE": str(int(table["finite"].sum())),
    }


# A bundle loads as its parts in the container its bundle.json records (a
# tuple when it records none), so the consumer counts the parts and the rows of
# each, in order.
_BUNDLE_TRANSFORM = '''parts = list(input_0.values()) if isinstance(input_0, dict) else list(input_0)
print("CURIO_E2E_PARTS=%d;" % len(parts))
print("CURIO_E2E_LENGTHS=%s;" % ",".join(str(len(part)) for part in parts))
return parts[0]
'''


def _bundle_expectations(data_file: Path) -> dict[str, str]:
    """The parts ``bundle.json`` lists, and each part's rows in index order,
    counted off each part's own file."""
    import pyarrow.parquet as pq

    spec = json.loads(data_file.read_text(encoding="utf-8"))
    parts = sorted(spec.get("parts", []), key=lambda part: part.get("index", 0))
    assert parts, f"{data_file} lists no parts"
    root = data_file.parent.parent
    lengths = []
    for part in parts:
        part_file = root / part["file"]
        fmt = part.get("format")
        if fmt == "geojson":
            lengths.append(len(json.loads(part_file.read_text(encoding="utf-8"))["features"]))
        elif fmt == "parquet":
            lengths.append(pq.ParquetFile(part_file).metadata.num_rows)
        elif fmt == "csv":
            with open(part_file, newline="", encoding="utf-8") as handle:
                lengths.append(sum(1 for row in csv.reader(handle) if row) - 1)
        else:
            raise AssertionError(
                f"{data_file}: part {part['file']} is {fmt!r}, which the bundle recipe cannot count"
            )
    return {
        "CURIO_E2E_PARTS": str(len(parts)),
        "CURIO_E2E_LENGTHS": ",".join(str(length) for length in lengths),
    }


FORMAT_PLANS: dict[str, FormatPlan] = {
    "csv": FormatPlan(
        loader_code=_STARTER,
        transform_code=_CSV_TRANSFORM,
        vega_spec=None,
        expectations=_csv_expectations,
    ),
    "geojson": FormatPlan(
        loader_code=_STARTER,
        transform_code=_GEOJSON_TRANSFORM,
        vega_spec=_GEOJSON_VEGA_SPEC,
        expectations=_geojson_expectations,
    ),
    "parquet": FormatPlan(
        # curio_load_data reads it geo first; CURIO_E2E_GEO in the transform
        # is what proves a geo dataset reloads as a GeoDataFrame.
        loader_code=_STARTER,
        transform_code=_PARQUET_TRANSFORM,
        vega_spec=_PARQUET_VEGA_SPEC,
        expectations=_parquet_expectations,
    ),
    "geotiff": FormatPlan(
        loader_code=_GEOTIFF_LOADER,
        transform_code=_GEOTIFF_TRANSFORM,
        vega_spec=_GEOTIFF_VEGA_SPEC,
        expectations=_geotiff_expectations,
    ),
    "collection": FormatPlan(
        # curio_load_data reads a collection as curio_load_collection does,
        # each file's path added; CURIO_E2E_READABLE proves the paths.
        loader_code=_STARTER,
        transform_code=_COLLECTION_TRANSFORM,
        vega_spec=None,
        expectations=_collection_expectations,
    ),
    "netcdf": FormatPlan(
        loader_code=_NETCDF_LOADER,
        transform_code=_NETCDF_TRANSFORM,
        vega_spec=None,
        expectations=_netcdf_expectations,
        loader_suffix=_NETCDF_LOADER_SUFFIX,
    ),
    "bundle": FormatPlan(
        loader_code=_STARTER,
        transform_code=_BUNDLE_TRANSFORM,
        vega_spec=None,
        expectations=_bundle_expectations,
    ),
}

#: The geojson recipe of a layer whose every feature is a point.
GEOJSON_POINTS_PLAN = FormatPlan(
    loader_code=_STARTER,
    transform_code=_GEOJSON_POINTS_TRANSFORM,
    vega_spec=_GEOJSON_POINTS_VEGA_SPEC,
    expectations=_geojson_points_expectations,
)

#: The geotiff recipe of a raster of many bands: another chart of the same table.
GEOTIFF_MANY_BANDS_PLAN = replace(FORMAT_PLANS["geotiff"], vega_spec=_GEOTIFF_MANY_BANDS_VEGA_SPEC)


def plan_for(dataset: CatalogDataset) -> FormatPlan:
    """Return the recipe for *dataset*, or fail with what to go and write.

    A hard failure, never a skip: the promise this module exists to keep is
    that *every* catalog dataset is exercised end to end, and a skip is exactly
    how that promise lapses without anyone noticing.
    """
    plan = FORMAT_PLANS.get(dataset.manifest.format)
    if plan is None:
        raise AssertionError(
            f"dataset {dataset.dataset_id!r} has format "
            f"{dataset.manifest.format!r}, which has no E2E recipe. Add a "
            f"FormatPlan for it to FORMAT_PLANS in "
            f"utk_curio/backend/tests/dataset_catalog_coverage.py "
            f"(known formats: {sorted(FORMAT_PLANS)}). Every dataset in the "
            f"catalog must be covered by at least one end-to-end test."
        )
    if dataset.manifest.format == "geojson" and _only_points(dataset.data_file):
        return GEOJSON_POINTS_PLAN
    if dataset.manifest.format == "geotiff" and _band_count(dataset.data_file) > MOST_BARS:
        return GEOTIFF_MANY_BANDS_PLAN
    if photo := photo_of(dataset):
        from utk_curio.backend.app.discovery.domain.request_form import picture_tile

        tile = picture_tile(photo[1].request.tile)
        return replace(plan, transform_code=_PHOTO_TRANSFORM.format(tile=tile.tile_id, zoom=tile.z))
    return plan


def expected_markers(dataset: CatalogDataset) -> dict[str, str]:
    """Marker name -> expected value for *dataset*, read off its data file."""
    return plan_for(dataset).expectations(dataset.data_file)


def marker_text(name: str, value: str) -> str:
    """The exact delimited string a node's output box must contain."""
    return f"{name}={value};"
