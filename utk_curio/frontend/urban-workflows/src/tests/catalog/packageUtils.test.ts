import type { PackagePayload } from "../../services/packages";
import { matchesSearch } from "../../services/packages";

/**
 * `matchesSearch` is the Node and Model Catalogs' search predicate: which of a
 * package's fields a search reads, by the rule of every search the page answers
 * itself (`contracts/textMatch.ts`, whose cases are textMatchCases.test.ts's).
 */
function pkg(over: Partial<PackagePayload> = {}): PackagePayload {
  return {
    packageId: "curio.weather",
    major: 1,
    version: "1.0.0",
    name: "Weather Analysis",
    publisher: "Example Org",
    description: "Temperature and precipitation summaries for a city boundary.",
    license: null,
    permissions: [],
    dependencies: {} as PackagePayload["dependencies"],
    templates: [],
    dirName: "curio.weather@1",
    lineage: null,
    familyKey: "curio.weather@1",
    channel: "stable",
    ...over,
  } as PackagePayload;
}

describe("matchesSearch", () => {
  it("passes every package for an empty or whitespace-only query", () => {
    expect(matchesSearch(pkg(), "")).toBe(true);
    expect(matchesSearch(pkg(), "   ")).toBe(true);
  });

  it("matches each promised field, case-insensitively", () => {
    expect(matchesSearch(pkg(), "WEATHER ANALYSIS")).toBe(true); // name
    expect(matchesSearch(pkg(), "example ORG")).toBe(true); // publisher
    expect(matchesSearch(pkg(), "precipitation")).toBe(true); // description
    expect(matchesSearch(pkg(), "curio.weather")).toBe(true); // packageId
  });

  it("rejects a package matching no field", () => {
    expect(matchesSearch(pkg(), "spatial join")).toBe(false);
  });

  // The behaviour #231 aligned the Projects list to: surrounding whitespace is not
  // part of the needle. The reporter noted this surface already did it right.
  it("trims the query before matching", () => {
    expect(matchesSearch(pkg(), "  Weather Analysis  ")).toBe(true);
    expect(matchesSearch(pkg(), "\tprecipitation\n")).toBe(true);
  });

  it("finds a package by words in any order, each in any field", () => {
    expect(matchesSearch(pkg(), "analysis weather")).toBe(true); // the name's, turned around
    expect(matchesSearch(pkg(), "city temperatures example")).toBe(true); // description, and publisher
    expect(matchesSearch(pkg(), "weather crime")).toBe(false); // no field says crime
  });
});
