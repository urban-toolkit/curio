/** A loader's type and source are read from its code. */
import { buildDatasetLoaderCode } from "../../services/datasetCatalog/datasetLoaderSnippets";
import type { DatasetFormat } from "../../services/datasetCatalog/datasetCatalogTypes";
import {
  artifactDataType,
  detectLoaderProfile,
  formatOfPath,
  hasLoaderCode,
  LOADER_SCAN_CHARS,
  loaderTitle,
  stripPythonComments,
  urlHost,
} from "../../services/datasetCatalog/loaderProfile";

const catalogItem = (id: string, format: DatasetFormat) =>
  ({ id, datasetId: id, title: `Title of ${id}`, format, origin: "imported" }) as any;

describe("catalog loaders, as the Data Catalog writes them", () => {
  // Every format the catalog generates a loader for: the generator and the
  // detector cannot drift apart without this failing.
  const formats: DatasetFormat[] = ["csv", "geojson", "parquet", "geotiff", "netcdf", "json", "shp", "gpkg"];

  it.each(formats)("a %s dataset reads as that format, from the Data Catalog", (format) => {
    const id = `data.test.${format}-set`;
    const code = buildDatasetLoaderCode(catalogItem(id, format));
    const profile = detectLoaderProfile(code, {
      lookupDataset: (lookupId) => (lookupId === id ? { title: "Chicago community areas", format } : undefined),
    });
    expect(profile.sources[0]).toMatchObject({ kind: "catalog", address: id, datasetId: id, title: "Chicago community areas" });
    expect(profile.dataType).toBe(format);
  });

  it("names the dataset by its id while nothing knows it, and claims no type", () => {
    const code = buildDatasetLoaderCode(catalogItem("data.utk.chicago-community-areas", "geojson"));
    const profile = detectLoaderProfile(code);
    expect(profile.sources[0]).toMatchObject({ kind: "catalog", address: "data.utk.chicago-community-areas" });
    expect(profile.sources[0].title).toBeUndefined();
    expect(profile.dataType).toBe("unknown");
  });

  it("does not count a catalog id as a file, even when it ends like one", () => {
    const profile = detectLoaderProfile('gdf = curio_load_data("data.test.rivers.json")');
    expect(profile.sources).toHaveLength(1);
    expect(profile.sources[0].kind).toBe("catalog");
  });
});

describe("files on disk", () => {
  it("reads the file name and the format from a reader's literal path", () => {
    const profile = detectLoaderProfile('import pandas as pd\ndf = pd.read_csv("/data/chicago/taxi_trips_2024.csv")\nreturn df');
    expect(profile.sources).toEqual([{ kind: "disk", address: "/data/chicago/taxi_trips_2024.csv", dataType: "csv" }]);
    expect(profile.dataType).toBe("csv");
  });

  it.each([
    ["rasterio.open('lst/niteroi.tif')", "geotiff"],
    ["xr.open_dataset('wrf_t2_2023.nc')", "netcdf"],
    ["gpd.read_file('parcels.gpkg')", "gpkg"],
    ["gpd.read_file('roads.shp')", "shp"],
    ["pd.read_parquet('permits.parquet')", "parquet"],
    ["path = 'chicago_loop.osm.pbf'", "osm"],
  ])("%s reads as %s", (line, format) => {
    expect(detectLoaderProfile(line).dataType).toBe(format);
  });

  it("keeps a path with no extension as a file, typed by its reader", () => {
    const profile = detectLoaderProfile('df = pd.read_csv("exports/latest")');
    expect(profile.sources[0]).toMatchObject({ kind: "disk", address: "exports/latest" });
    expect(profile.dataType).toBe("csv");
  });

  it("keeps the literal part of a path built at run time", () => {
    const profile = detectLoaderProfile("import os\ndf = pd.read_csv(os.path.join(base, f'{city}.csv'))");
    expect(profile.sources[0]).toEqual({ kind: "disk", address: "{city}.csv", dataType: "csv" });
  });

  it("says the path is built in code when the reader gets no literal at all", () => {
    const profile = detectLoaderProfile("df = pd.read_csv(os.path.join(base, name))");
    expect(profile.sources[0]).toEqual({ kind: "disk", address: "" });
    expect(profile.dataType).toBe("csv");
  });
});

describe("external APIs", () => {
  it("shows only the host, never the path, the query or credentials", () => {
    const code =
      'import requests\nr = requests.get("https://user:pw@data.cityofchicago.org/resource/spqx-js37.json?$$app_token=SECRET&key=abc")\nreturn pd.DataFrame(r.json())';
    const profile = detectLoaderProfile(code);
    expect(profile.sources).toEqual([{ kind: "api", address: "data.cityofchicago.org", dataType: "json" }]);
    expect(JSON.stringify(profile)).not.toMatch(/SECRET|abc|pw|resource/);
  });

  it("reads the portal of a Socrata client", () => {
    const profile = detectLoaderProfile('client = Socrata("data.cityofchicago.org", None)\nrows = client.get("x")');
    expect(profile.sources[0]).toEqual({ kind: "api", address: "data.cityofchicago.org" });
  });

  it("takes the type from what the API returns, not from the API", () => {
    const profile = detectLoaderProfile('rows = requests.get(url).json()\nreturn pd.DataFrame(rows)');
    expect(profile.sources[0]).toEqual({ kind: "api", address: "" });
    expect(profile.dataType).toBe("json");
  });

  it("shows the host of an API a saved connection key opens, and nothing of the key", () => {
    const profile = detectLoaderProfile('key = curio_secret("census")\nr = requests.get("https://api.census.gov/data", params={"key": key})');
    expect(profile.sources[0].address).toBe("api.census.gov");
    expect(JSON.stringify(profile)).not.toContain('"census"');
  });

  it("treats a remote file read by pandas as an API", () => {
    const profile = detectLoaderProfile('df = pd.read_csv("https://example.org/files/stops.csv")');
    expect(profile.sources[0]).toEqual({ kind: "api", address: "example.org", dataType: "csv" });
  });
});

describe("what is no file, or no file on disk", () => {
  it.each([
    ["a file the code writes", 'df = pd.read_csv(path)\ndf.to_csv("out.csv")', { kind: "disk", address: "" }],
    ["a request whose address starts with a value", 'r = requests.get(f"{BASE}/a.json")', { kind: "api", address: "", dataType: "json" }],
    ["a host filled in as it runs", 'r = requests.get(f"https://{HOST}/a.json")', { kind: "api", address: "", dataType: "json" }],
    ["an address behind a prefix", 'rasterio.open("/vsicurl/https://host.org/x.tif?sig=KEY")', { kind: "api", address: "host.org", dataType: "geotiff" }],
  ])("%s", (_what, code, source) => {
    const profile = detectLoaderProfile(code);
    expect(profile.sources).toEqual([source]);
    expect(JSON.stringify([profile, loaderTitle(profile.sources[0])])).not.toContain("KEY");
  });

  it("a signature after a file's name is not said", () => {
    expect(loaderTitle({ kind: "disk", address: "data/x.tif?sig=KEY" })).toBe("x.tif");
  });
});

describe("data defined in code", () => {
  it.each([
    "df = pd.DataFrame({'a': [1, 2], 'b': [3, 4]})\nreturn df",
    "gdf = gpd.GeoDataFrame([{'name': 'x'}], geometry=[Point(0, 0)])",
    "return [{'a': 1}]",
  ])("%s is defined in code", (code) => {
    expect(detectLoaderProfile(code).sources[0].kind).toBe("inline");
  });

  it("does not call a frame built from a read file 'defined in code'", () => {
    const profile = detectLoaderProfile('rows = pd.read_csv("a.csv")\ndf = pd.DataFrame({"x": rows.x})');
    expect(profile.sources.map((s) => s.kind)).toEqual(["disk"]);
  });
});

describe("the rest", () => {
  it("is empty for empty code or code that is only comments", () => {
    expect(detectLoaderProfile("").sources).toEqual([]);
    expect(detectLoaderProfile("   \n# load something here\n").sources).toEqual([]);
    expect(hasLoaderCode("# nothing yet")).toBe(false);
    expect(hasLoaderCode('x = "# not a comment"')).toBe(true);
  });

  it("calls a loader it cannot read a custom loader, and claims no type", () => {
    const profile = detectLoaderProfile("x = build_everything()\nreturn x");
    expect(profile.sources).toEqual([{ kind: "unknown", address: "" }]);
    expect(profile.dataType).toBe("unknown");
  });

  it("ignores commented-out sources", () => {
    const profile = detectLoaderProfile('# df = pd.read_csv("old.csv")\ndf = pd.read_parquet("new.parquet")');
    expect(profile.sources.map((s) => s.address)).toEqual(["new.parquet"]);
  });

  it("lists several sources in the order the code reads them, and counts the other types", () => {
    const code = 'a = curio_load_data("data.x.areas")\nb = pd.read_csv("counts.csv")';
    const profile = detectLoaderProfile(code, { lookupDataset: () => ({ title: "Areas", format: "geojson" }) });
    expect(profile.sources.map((s) => s.kind)).toEqual(["catalog", "disk"]);
    expect(profile.dataType).toBe("geojson");
    expect(profile.extraTypes).toBe(1);
  });

  it("reads only the head of a huge loader", () => {
    const code = "x = 1\n" + "#".repeat(LOADER_SCAN_CHARS) + '\ndf = pd.read_csv("late.csv")';
    const profile = detectLoaderProfile(code);
    expect(profile.sources[0].kind).toBe("unknown");
  });
});

describe("evidence beyond the code, strongest first", () => {
  const silent = "x = build_everything()\nreturn x";

  it("takes the last result before the one type the template declares, and neither of two", () => {
    const type = (evidence: object) => detectLoaderProfile(silent, evidence).dataType;
    expect(type({ runDataType: "geodataframe", portTypes: ["DATAFRAME"] })).toBe("geodataframe");
    expect(type({ portTypes: ["RASTER"] })).toBe("raster");
    expect(type({ portTypes: ["RASTER", "DATAFRAME"] })).toBe("unknown");
  });

  it("lets what the code reads outrank a stale run of other code", () => {
    expect(detectLoaderProfile('df = pd.read_csv("a.csv")', { runDataType: "geodataframe" }).dataType).toBe("csv");
  });

  it("ignores run types that say nothing about a loader", () => {
    expect(detectLoaderProfile(silent, { runDataType: "str" }).dataType).toBe("unknown");
    expect(detectLoaderProfile(silent, { runDataType: "outputs" }).dataType).toBe("unknown");
  });
});

describe("helpers", () => {
  it("urlHost keeps only the host", () => {
    expect(urlHost("https://u:p@Data.Example.org:8080/a/b?c=d#e")).toBe("data.example.org");
    expect(urlHost("not a url")).toBeNull();
  });

  it("formatOfPath ignores the query", () => {
    expect(formatOfPath("https://x.org/a.geojson?limit=5")).toBe("geojson");
    expect(formatOfPath("archive.zip")).toBeUndefined();
  });

  it("stripPythonComments keeps a # inside a string", () => {
    expect(stripPythonComments('a = "x#y"  # note')).toBe('a = "x#y"  ');
  });

  it.each([
    [{ kind: "catalog", address: "data.x.areas", title: "Community areas" }, "Community areas"],
    [{ kind: "catalog", address: "data.x.areas" }, "data.x.areas"],
    [{ kind: "disk", address: "/data/chicago/trips.csv" }, "trips.csv"],
    [{ kind: "disk", address: "" }, "File (path built in code)"],
    [{ kind: "api", address: "data.cityofchicago.org" }, "data.cityofchicago.org"],
    [{ kind: "api", address: "" }, "API (address built in code)"],
    [{ kind: "inline", address: "" }, "Defined in code"],
    [{ kind: "unknown", address: "" }, "Custom loader"],
  ] as const)("loaderTitle of %j is %s", (source, title) => {
    expect(loaderTitle(source)).toBe(title);
  });

  it("artifactDataType reads an artifact object or its JSON", () => {
    expect(artifactDataType({ path: "a", dataType: "raster" })).toBe("raster");
    expect(artifactDataType('{"path":"a","dataType":"dataframe"}')).toBe("dataframe");
    expect(artifactDataType("Saved to file: a")).toBeNull();
    expect(artifactDataType(null)).toBeNull();
  });
});
