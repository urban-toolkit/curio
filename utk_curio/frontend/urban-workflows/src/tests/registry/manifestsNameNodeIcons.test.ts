/**
 * No code of the page names a node's icon (owner, 2026-12-30): a package's
 * manifest does, a built-in node's too, and `loadInstalledPackages` loads each
 * by that name (iconRefsLoadOnDemand.test.ts, shippedIconRefs.test.ts). Curio
 * brings the cube alone, which a template that names no icon shows.
 */

import fs from 'fs';
import path from 'path';
import { faCube } from '@fortawesome/free-solid-svg-icons';
import { resolveIconRef } from '../../registry/iconRegistry';
import { shippedManifests } from '../_support/shippedPackages';

const SRC = path.resolve(__dirname, '../..');
const ICON_REGISTRY = path.join('registry', 'iconRegistry.ts');

/** Every file of the page's code, by its path under `src/`. */
const files = fs
  .readdirSync(SRC, { recursive: true, encoding: 'utf8' })
  .filter((file) => /\.(tsx?|json)$/.test(file) && !file.startsWith(`tests${path.sep}`));
const read = (file: string) => fs.readFileSync(path.join(SRC, file), 'utf8');

const named: string[] = shippedManifests()
  .flatMap((manifest) => manifest.templates.map((template: { iconRef?: string }) => template.iconRef))
  .filter((ref): ref is string => typeof ref === 'string');

describe("a node's icon", () => {
  it('is named by no file of the page: only the cube is, in the registry', () => {
    expect(files).toContain(ICON_REGISTRY);
    const names = files.flatMap((file) =>
      [...read(file).matchAll(/\bfa-(?:solid|brands):[a-z0-9][a-z0-9-]*/g)].map(([ref]) => `${file} ${ref}`),
    );
    expect(names).toEqual([`${ICON_REGISTRY} fa-solid:cube`]);
  });

  it('is imported by no line of the registry but the cube', () => {
    const source = read(ICON_REGISTRY);
    const imported = [
      ...source.matchAll(/import\s*\{([^}]*)\}\s*from\s*['"]@fortawesome\/free-[a-z]+-svg-icons[^'"]*['"]/g),
    ].map(([, names]) => names.trim());
    expect(imported).toEqual(['faCube']);
  });

  it('is the cube until its package loads, a built-in node too', () => {
    const warn = jest.spyOn(console, 'warn').mockImplementation(() => {});
    try {
      expect(named).toContain('fa-solid:upload');
      expect(named.filter((ref) => resolveIconRef(ref) !== faCube)).toEqual([]);
    } finally {
      warn.mockRestore();
    }
  });

  it('comes from a registry that names no package', () => {
    const source = read(ICON_REGISTRY);
    const ids = shippedManifests().map((manifest) => manifest.id);
    expect(ids).toContain('curio.builtin');
    expect(ids.filter((id) => source.includes(id))).toEqual([]);
    // Nor any package coordinate, `<id>@<major>`, a shipped package or not.
    expect([...source.matchAll(/\b[a-z0-9-]+(?:\.[a-z0-9-]+)+@\d+/g)].map(([found]) => found)).toEqual([]);
  });
});
