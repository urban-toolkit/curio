// Run Autark's own parentLots, parcelLineages and parcelHistory, its TypeScript
// unchanged, on the links make_parcel_history_fixtures.py hands over on the
// standard input, and write what they give to the standard output.
// Usage: node run_autark_lineages.mjs <parcel-history.ts>
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const { parentLots, parcelLineages, parcelHistory } = await import(pathToFileURL(process.argv[2]).href);
const { years, blocks } = JSON.parse(readFileSync(0, 'utf8'));
const given = {};
for (const [block, { footprints, links }] of Object.entries(blocks)) {
  const parents = parentLots(links);
  const lineages = parcelLineages(links);
  // The page hands each shape as a feature, whose id the functions read.
  const shown = footprints.map((footprint) => ({ ...footprint, shape: { properties: { id: footprint.shape } } }));
  const histories = {};
  for (const lineage of new Set(lineages.values())) {
    const { periods } = parcelHistory(shown, links, years, lineage.split('/')[1], parents);
    histories[lineage] = periods.map(({ start, end, lots }) => ({
      start,
      end,
      lots: lots.map(({ lot, shape, parent }) => [lot, shape.properties.id, parent]),
    }));
  }
  given[block] = { parents: Object.fromEntries(parents), lineages: Object.fromEntries(lineages), histories };
}
process.stdout.write(JSON.stringify(given));
