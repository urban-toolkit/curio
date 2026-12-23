/**
 * The behaviors Curio's bundle registers (`registry/builtinBehaviors.ts`) are
 * the ones `curio.builtin@1`'s templates name, no more and no fewer. A
 * package's node takes one of them, most often `code` with the starter the
 * package ships as the template's `source`, or a behavior the package ships
 * itself (`behaviorScript`): core registers no behavior for one package.
 */
// The built-in behaviors pull in vega and vega-lite, whose ESM Jest's default
// transform skips; this suite never compiles a chart.
jest.mock('vega', () => ({}), { virtual: true });
jest.mock('vega-lite', () => ({}), { virtual: true });

import * as fs from 'fs';
import * as path from 'path';
import {
  behaviorPicture,
  behaviorSelection,
  getBehavior,
  isCuriosBehavior,
  registerBehavior,
} from '../../registry/behaviorRegistry';
import '../../registry/builtinBehaviors';
import { selectionInTheMountedView } from '../../utils/references/agentSelections';
import { pictureOfTheMountedView } from '../../utils/viewPictures';

const REPO_ROOT = path.resolve(__dirname, '../../../../../..');
const BUILTIN_BEHAVIORS = path.resolve(__dirname, '../../registry/builtinBehaviors.ts');

/** The keys `builtinBehaviors.ts` registers, in its order. */
function registeredKeys(): string[] {
  const source = fs.readFileSync(BUILTIN_BEHAVIORS, 'utf-8');
  const keys = [...source.matchAll(/registerBehavior\(\s*['"]([^'"]+)['"]/g)].map((match) => match[1]);
  // Every registration names its key as a literal the scan reads.
  expect(keys).toHaveLength((source.match(/registerBehavior\(/g) ?? []).length);
  return keys;
}

/** The behavior keys `curio.builtin@1`'s templates name. */
function builtinTemplateBehaviors(): string[] {
  const manifest = JSON.parse(
    fs.readFileSync(path.join(REPO_ROOT, 'packages', 'curio.builtin@1', 'manifest.json'), 'utf-8'),
  );
  return manifest.templates
    .map((template: { behavior?: string | null }) => template.behavior)
    .filter((key: string | null | undefined): key is string => typeof key === 'string' && key.length > 0);
}

describe('the behaviors Curio registers', () => {
  test('are read whole from builtinBehaviors.ts, each one registered', () => {
    const keys = registeredKeys();
    expect(keys).toContain('code');
    expect(new Set(keys).size).toBe(keys.length);
    for (const key of keys) expect(getBehavior(key)).toBeDefined();
  });

  test('are exactly the ones curio.builtin@1 templates name', () => {
    const named = new Set(builtinTemplateBehaviors());
    expect(named.has('code')).toBe(true);
    expect(registeredKeys().filter((key) => !named.has(key))).toEqual([]);
    expect([...named].filter((key) => !registeredKeys().includes(key))).toEqual([]);
  });

  test('draw a picture of each view a shipped template declares and put an agent\'s selection back in it, by what its view hands over, and in no other', () => {
    const templates = ['curio.builtin@1', 'curio.vega-lite@1'].flatMap((dir) =>
      JSON.parse(fs.readFileSync(path.join(REPO_ROOT, 'packages', dir, 'manifest.json'), 'utf-8')).templates as Array<{
        behavior?: string | null;
        view?: unknown;
      }>,
    );
    const drawsViews = new Set(templates.filter((t) => t.view !== undefined).map((t) => t.behavior));
    expect([...drawsViews].sort()).toEqual(['autk-grammar', 'vega']);
    for (const key of registeredKeys()) {
      expect(behaviorPicture(key)).toBe(drawsViews.has(key) ? pictureOfTheMountedView : null);
      expect(behaviorSelection(key)).toBe(drawsViews.has(key) ? selectionInTheMountedView : null);
    }
  });

  // Compare Scenarios is gone (step 6.4 of the plan answering komar41's
  // review of the #914 merges): a saved node of its type opens as a type no
  // package provides.
  test('hold none for Compare Scenarios, and no built-in template names it', () => {
    expect(getBehavior('compare-scenarios')).toBeUndefined();
    expect(registeredKeys()).not.toContain('compare-scenarios');
    const manifest = JSON.parse(
      fs.readFileSync(path.join(REPO_ROOT, 'packages', 'curio.builtin@1', 'manifest.json'), 'utf-8'),
    );
    const named = manifest.templates.filter(
      (template: { id?: string; behavior?: string | null }) =>
        template.id === 'compare-scenarios' || template.behavior === 'compare-scenarios',
    );
    expect(named).toEqual([]);
  });

  test("are Curio's own; one a package brings is not, nor one of Curio's names a package's hook takes", () => {
    for (const key of registeredKeys()) expect(isCuriosBehavior(key)).toBe(true);
    for (const none of ['acme-dial', '', null, undefined]) expect(isCuriosBehavior(none)).toBe(false);

    registerBehavior('acme-dial', () => ({}) as never);
    expect(isCuriosBehavior('acme-dial')).toBe(false);

    const warned = jest.spyOn(console, 'warn').mockImplementation(() => undefined);
    const curios = getBehavior('vega')!;
    registerBehavior('vega', () => ({}) as never);
    expect(isCuriosBehavior('vega')).toBe(false);
    registerBehavior('vega', curios, { picture: pictureOfTheMountedView, select: selectionInTheMountedView });
    expect(isCuriosBehavior('vega')).toBe(true);
    warned.mockRestore();
  });
});
