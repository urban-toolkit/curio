/**
 * A page that draws no node still names some: a dataset's details say which
 * nodes use it, a scenario's which nodes it holds, each as the palette calls
 * its kind. The node registry knows those names, but it brings every kind of
 * node with it, so only the canvas and the dashboard hold it. On any other page
 * a refresh of the installed packages reads what their templates are called,
 * from the same listing, and nothing else.
 */
const mockListInstalled = jest.fn();
let mockToken: string | undefined = 'a-session-token';

jest.mock('../../services/packages/packagesApi', () => ({
  packagesApi: { listInstalled: (...args: unknown[]) => mockListInstalled(...args) },
}));
jest.mock('../../utils/authApi', () => ({ getToken: () => mockToken }));

import { nodeKindLabel } from '../../components/datasets/catalog/nodeKindLabel';
import { scenarioNodeLabel } from '../../components/scenarios/catalog/scenarioFacts';
import { clearPackageNodes, registerNode } from '../../registry/nodeRegistry';
import { refreshPackageRegistry } from '../../registry/packageRegistryBootstrap';
import { registryFiller } from '../../registry/registryFiller';
import { isRegistryReady } from '../../registry/registryReadiness';
import { forgetTemplateLabels, templateLabel } from '../../registry/templateLabels';
import type { NodeDescriptor } from '../../registry/types';
import { resetEmbeddedDashboardForTests } from '../../standalone/dashboardPayload';

/** A package of the listing, with one template it calls *label*. */
const listed = (packageId: string, major: number, templateId: string, label: string) => ({
  packageId, major, dirName: `${packageId}@${major}`, templates: [{ id: `${packageId}/${templateId}@${major}`, templateId, label }],
});
const BUILTIN = listed('curio.builtin', 1, 'edit-features', 'Map Editor');
const MAP_EDITOR = 'curio.builtin/edit-features@1';

let warned: jest.SpyInstance;
beforeEach(() => {
  mockToken = 'a-session-token';
  mockListInstalled.mockReset();
  mockListInstalled.mockResolvedValue({ packages: [BUILTIN] });
  registryFiller.fill = null;
  forgetTemplateLabels();
  warned = jest.spyOn(console, 'warn').mockImplementation(() => undefined);
});
afterEach(() => {
  warned.mockRestore();
  clearPackageNodes();
});

describe('on a page that draws no node', () => {
  it('a refresh reads what the packages call their nodes', async () => {
    expect(nodeKindLabel(MAP_EDITOR)).toBe('Edit Features');
    await refreshPackageRegistry();
    expect(nodeKindLabel(MAP_EDITOR)).toBe('Map Editor');
    expect(nodeKindLabel('curio.builtin/edit-features')).toBe('Map Editor');
    expect(scenarioNodeLabel({ id: 'n1', type: MAP_EDITOR })).toBe('Map Editor');
    // A title comes first, and a kind no package has is said in words.
    expect(scenarioNodeLabel({ id: 'n1', type: MAP_EDITOR, label: ' Parks ' })).toBe('Parks');
    expect(nodeKindLabel('acme.maps/heat-map@2')).toBe('Heat Map');
    expect(scenarioNodeLabel({ id: 'n1', type: 'acme.maps/heat-map@2' })).toBe('heat-map');
  });

  it('a type with no version is the latest installed one, as in the registry', async () => {
    mockListInstalled.mockResolvedValue({
      packages: [listed('acme.maps', 10, 'heat', 'Heat 10'), listed('acme.maps', 2, 'heat', 'Heat 2'), listed('acme.maps', 9, 'heat', 'Heat 9')],
    });
    await refreshPackageRegistry();
    expect(templateLabel('acme.maps/heat')).toBe('Heat 10');
    expect(templateLabel('acme.maps/heat@2')).toBe('Heat 2');
  });

  it('it is no load of the registry: a canvas opened next still waits for its own', async () => {
    await refreshPackageRegistry();
    expect(isRegistryReady()).toBe(false);
  });

  it('it asks for nothing without a sign-in, nor on a dashboard served with its data', async () => {
    mockToken = undefined;
    await refreshPackageRegistry();
    expect(mockListInstalled).not.toHaveBeenCalled();

    const payload = document.createElement('script');
    payload.id = 'curio-dashboard-payload';
    payload.type = 'application/json';
    payload.textContent = JSON.stringify({ meta: { projectId: 'p', name: 'Trips' }, spec: { dataflow: { nodes: [], edges: [] } }, outputs: {} });
    document.body.appendChild(payload);
    resetEmbeddedDashboardForTests();
    try {
      await refreshPackageRegistry();
      expect(mockListInstalled).not.toHaveBeenCalled();
    } finally {
      payload.remove();
      resetEmbeddedDashboardForTests();
    }
  });

  it('an answer that comes after a later one changes nothing', async () => {
    let answerFirst: (listing: unknown) => void = () => undefined;
    mockListInstalled.mockReturnValueOnce(new Promise((resolve) => { answerFirst = resolve; }));
    const first = refreshPackageRegistry();
    await refreshPackageRegistry();
    answerFirst({ packages: [listed('curio.builtin', 1, 'edit-features', 'Its old name')] });
    await first;
    expect(templateLabel(MAP_EDITOR)).toBe('Map Editor');
  });

  it('a refresh that fails keeps what is known, and fails nobody', async () => {
    await refreshPackageRegistry();
    mockListInstalled.mockRejectedValueOnce(Object.assign(new Error('down'), { status: 503 }));
    await expect(refreshPackageRegistry()).resolves.toBeUndefined();
    expect(templateLabel(MAP_EDITOR)).toBe('Map Editor');
    expect(warned).toHaveBeenCalledTimes(1);
    // A sign-in that is over is said by the page itself.
    mockListInstalled.mockRejectedValueOnce(Object.assign(new Error('over'), { status: 401 }));
    await refreshPackageRegistry();
    expect(warned).toHaveBeenCalledTimes(1);
  });
});

describe('on a page that holds the registry', () => {
  it('a refresh fills it, and it answers for every package from then on', async () => {
    await refreshPackageRegistry();
    mockListInstalled.mockClear();
    const descriptor = { id: 'acme.maps/heat@1', label: 'Heat', source: 'package', package: { packageId: 'acme.maps', major: 1, version: '1.0.0' } } as unknown as NodeDescriptor;
    registryFiller.fill = async () => {
      registerNode(descriptor);
      return [descriptor];
    };
    await refreshPackageRegistry();
    expect(mockListInstalled).not.toHaveBeenCalled();
    expect(isRegistryReady()).toBe(true);
    expect(templateLabel('acme.maps/heat@1')).toBe('Heat');
    // Not installed any more, whatever an earlier page read of it.
    expect(templateLabel(MAP_EDITOR)).toBeUndefined();
  });

  it('a refresh that fills nothing leaves the names an earlier page read', async () => {
    await refreshPackageRegistry();
    registryFiller.fill = async () => [];
    await refreshPackageRegistry();
    expect(templateLabel(MAP_EDITOR)).toBe('Map Editor');
  });
});
