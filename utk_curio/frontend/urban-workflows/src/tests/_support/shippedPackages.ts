/**
 * The packages Curio ships, read from `packages/` and listed as
 * `GET /api/packages` lists them, for a suite that registers them as the app
 * does. The listing says all a template declares, which
 * `test_the_listing_says_all_a_template_declares` holds the server to, so a
 * template's keys go into the row as its manifest has them.
 */
import fs from "fs";
import path from "path";

export const PACKAGES = path.resolve(__dirname, "../../../../../../packages");

/** The manifest of the shipped package *dirName* (`<id>@<major>`), its
 *  `templates` empty for one that ships no node. */
export function shippedManifest(dirName: string): any {
  return { templates: [], ...JSON.parse(fs.readFileSync(path.join(PACKAGES, dirName, "manifest.json"), "utf8")) };
}

/** Every shipped package's manifest. */
export function shippedManifests(): any[] {
  return fs.readdirSync(PACKAGES)
    .filter((dirName) => fs.existsSync(path.join(PACKAGES, dirName, "manifest.json")))
    .map(shippedManifest);
}

/** The text a new node of *template* opens with, or undefined when it ships none. */
export function shippedSource(manifest: any, template: any): string | undefined {
  if (!template.source) return undefined;
  const folder = `${manifest.id}@${manifest.compatibility.major}`;
  return fs.readFileSync(path.join(PACKAGES, folder, template.source), "utf8");
}

/** The type of a node of *template*, as the palette writes it. */
export function nodeTypeOf(manifest: any, template: any): string {
  return `${manifest.id}/${template.id}@${manifest.compatibility.major}`;
}

/** *manifest*'s package as `GET /api/packages` lists it (`package_payload`). */
export function listedPackage(manifest: any): any {
  const { major } = manifest.compatibility;
  return {
    packageId: manifest.id,
    major,
    version: manifest.version,
    name: manifest.name,
    publisher: manifest.publisher,
    description: manifest.description ?? "",
    license: manifest.license ?? null,
    permissions: manifest.permissions ?? [],
    dependencies: manifest.dependencies ?? { packages: {}, python: {}, js: {} },
    lineage: manifest.lineage ?? null,
    kind: manifest.kind ?? "node",
    model: manifest.model ?? null,
    dirName: `${manifest.id}@${major}`,
    templates: manifest.templates.map(({ id, ...template }: any) => ({
      description: "",
      icon: null,
      iconRef: null,
      behavior: null,
      paletteOrder: null,
      hasCode: false,
      hasWidgets: false,
      hasGrammar: false,
      grammarId: null,
      badge: null,
      source: null,
      widgets: null,
      bidirectional: false,
      containerStyle: null,
      hasProvenance: null,
      backendHandler: null,
      loadsDataset: false,
      opensOnControls: false,
      starterIsContent: false,
      view: null,
      ...template,
      id: nodeTypeOf(manifest, { id }),
      templateId: id,
    })),
  };
}
