import fs from 'fs';
import path from 'path';

import React from 'react';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

import { DiscoveryCatalogBrowse } from '../../pages/discovery/DiscoveryCatalogBrowse';
import { DiscoverySourceDetail } from '../../pages/discovery/DiscoverySourceDetail';
import { invalidateDiscoveryCatalogCache, notifyDiscoveryCatalogRefresh } from '../../services/discoveryCatalog';
import type { DiscoveryCatalogResponse, DiscoverySourceRow } from '../../services/discoveryCatalog';
import { declaredValue } from '../_support/cssRules';
import { SEARCH_WAIT, answerSearchesLate } from '../_support/discoverySearch';
import { getAllByTooltip, getByTooltip } from '../_support/tooltips';

jest.mock('../../utils/authApi', () => ({
  apiFetch: jest.fn(),
  getToken: jest.fn(() => 'token'),
}));

// A finished download raises a toast; which toast is asserted where a download
// finishes, not here.
jest.mock('../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));

// eslint-disable-next-line @typescript-eslint/no-var-requires
const { apiFetch } = require('../../utils/authApi') as { apiFetch: jest.Mock };

function source(over: Partial<DiscoverySourceRow> = {}): DiscoverySourceRow {
  return {
    sourceId: 'source.a.portal',
    dirName: 'source.a.portal@1',
    name: 'Alpha Portal',
    version: '1.0.0',
    description: 'Alpha datasets.',
    publisher: 'Alpha City',
    homepage: null,
    license: '',
    tags: ['alpha'],
    iconUrl: null,
    provider: 'socrata',
    baseUrl: 'https://alpha.example',
    auth: {
      mode: 'public', required: false, usesToken: false,
      secretId: null, present: false, helpUrl: null,
    },
    capabilities: {
      search: true, describe: true, download: true,
      formats: ['csv', 'geojson'], maxDownloadBytes: 67108864,
    },
    kind: 'portal',
    resources: [],
    createdAt: null,
    updatedAt: null,
    ...over,
  };
}

const response = (sources: DiscoverySourceRow[]): DiscoveryCatalogResponse => ({
  sources,
  facets: {
    provider: sources.reduce<Record<string, number>>((acc, s) => {
      acc[s.provider] = (acc[s.provider] ?? 0) + 1;
      return acc;
    }, {}),
    auth: {},
  },
});

/** The card for one source. Queries are scoped to it because a provider
 *  label legitimately appears three times on this page - the rail, the filter
 *  chip and the card - and an unscoped getByText would match all of them. */
function card(dirName: string): HTMLElement {
  const el = document.querySelector(`[data-discovery-source="${dirName}"]`);
  if (!el) throw new Error(`no card for ${dirName}`);
  return el as HTMLElement;
}

function renderPage(entry = '/catalog/discovery') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <DiscoveryCatalogBrowse />
    </MemoryRouter>
  );
}

const searchResponse = (over: Record<string, unknown> = {}) => ({
  resources: [],
  sources: [],
  nextCursor: null,
  totalHint: null,
  truncated: false,
  ...over,
});

const resourceRow = (over: Record<string, unknown> = {}) => ({
  sourceId: 'source.a.portal',
  sourceName: 'Alpha Portal',
  resourceId: 'abcd-1234',
  name: 'Bike Routes',
  description: '',
  publisher: 'Alpha City',
  formats: ['geojson'],
  updatedAt: null,
  landingUrl: null,
  sizeHint: null,
  acquirable: true,
  alreadyHeldDatasetId: null,
  ...over,
});

/** Route the mocked client by path, so one test can serve both the roster and
 *  a search without caring which order the page asks in. */
function routeApi(handlers: Record<string, unknown>) {
  apiFetch.mockImplementation((path: string) => {
    for (const [fragment, value] of Object.entries(handlers)) {
      if (path.includes(fragment)) return Promise.resolve(value);
    }
    return Promise.reject(new Error(`unexpected call: ${path}`));
  });
}

beforeEach(() => {
  invalidateDiscoveryCatalogCache();
  apiFetch.mockReset();
});

describe('DiscoveryCatalogBrowse', () => {
  test('lists the portals the roster returns', async () => {
    apiFetch.mockResolvedValue(
      response([source(), source({ sourceId: 'source.b.other', dirName: 'source.b.other@1', name: 'Beta Portal', provider: 'ckan' })])
    );
    renderPage();
    expect(await screen.findAllByText('Alpha Portal')).not.toHaveLength(0);
    expect(screen.getByText('Beta Portal')).toBeInTheDocument();
  });

  test('a card shows its provider, publisher and the formats it can deliver', async () => {
    apiFetch.mockResolvedValue(response([source()]));
    renderPage();
    await screen.findAllByText('Alpha Portal');
    const tile = within(card('source.a.portal@1'));
    expect(tile.getByText('Socrata')).toBeInTheDocument();
    expect(tile.getByText('Alpha City')).toBeInTheDocument();
    expect(tile.getByText('CSV · GEOJSON')).toBeInTheDocument();
  });

  test('a source that cannot be searched says so instead of offering a browse', async () => {
    apiFetch.mockResolvedValue(
      response([
        source({
          name: 'Direct URL',
          provider: 'direct',
          capabilities: { ...source().capabilities, search: false },
        }),
      ])
    );
    renderPage();
    await screen.findAllByText('Alpha datasets.');
    const tile = within(card('source.a.portal@1'));
    expect(tile.getByText('Link only')).toBeInTheDocument();
    // "Browse datasets" would be a lie: there is nothing to browse. The card
    // offers what the drawer offers, and the drawer offers no browse here.
    expect(tile.queryByRole('button', { name: 'Browse datasets' })).toBeNull();
    expect(tile.queryByRole('button', { name: 'Open' })).toBeNull();
    expect(tile.getByRole('button', { name: 'View details' })).toBeInTheDocument();
  });

  test('a link-only source offers Add by link, which opens its page', async () => {
    apiFetch.mockResolvedValue(
      response([
        source({
          name: 'Direct URL',
          provider: 'direct',
          capabilities: { ...source().capabilities, search: false },
        }),
      ])
    );
    render(
      <MemoryRouter initialEntries={['/catalog/discovery']}>
        <Routes>
          <Route path="/catalog/discovery" element={<DiscoveryCatalogBrowse />} />
          <Route path="/catalog/discovery/:sourceDir" element={<div>source page</div>} />
        </Routes>
      </MemoryRouter>
    );
    await screen.findAllByText('Alpha datasets.');
    fireEvent.click(within(card('source.a.portal@1')).getByRole('button', { name: 'Add by link' }));
    expect(screen.getByText('source page')).toBeInTheDocument();
  });

  test('a source that needs a token it does not have offers no browse either', async () => {
    // The drawer already said "needs a token before it can be searched" while
    // the card beside it offered Browse datasets.
    apiFetch.mockResolvedValue(
      response([
        source({
          auth: { mode: 'required-token', required: true, usesToken: true,
                  secretId: 'socrata.app-token', present: false, helpUrl: null },
        }),
      ])
    );
    renderPage();
    await screen.findAllByText('Alpha datasets.');
    const tile = within(card('source.a.portal@1'));
    expect(tile.queryByRole('button', { name: 'Browse datasets' })).toBeNull();
    expect(tile.getByRole('button', { name: 'View details' })).toBeInTheDocument();
  });

  test('the drawer opens on the first source, as on the other catalog pages', async () => {
    apiFetch.mockResolvedValue(
      response([source(), source({ sourceId: 'source.b.other', dirName: 'source.b.other@1', name: 'Beta Portal' })])
    );
    renderPage();
    await screen.findAllByText('Beta Portal');
    const drawer = document.querySelector('[data-curio-drawer-ctas]') as HTMLElement;
    expect(drawer).not.toBeNull();
    expect(within(drawer).getByRole('button', { name: 'Browse datasets' })).toBeInTheDocument();
    expect(card('source.a.portal@1').className).toMatch(/cardActive/);
  });

  test('a closed drawer stays closed', async () => {
    apiFetch.mockResolvedValue(response([source()]));
    renderPage();
    await screen.findAllByText('Alpha datasets.');
    fireEvent.click(screen.getByRole('button', { name: /close/i }));
    expect(document.querySelector('[data-curio-drawer-ctas]')).toBeNull();
  });

  test('a token-needing source is marked, and not as an error', async () => {
    apiFetch.mockResolvedValue(
      response([
        source({
          auth: { mode: 'required-token', required: true, usesToken: true,
                  secretId: 'socrata.app-token', present: false, helpUrl: null },
        }),
      ])
    );
    renderPage();
    await screen.findAllByText('Alpha Portal');
    const tile = within(card('source.a.portal@1'));
    expect(tile.getByText('Token needed')).toBeInTheDocument();
  });

  test("a card's glyph and mark say what they show in their tooltips, and ask for no side", async () => {
    // Beta's mark is fetched with the token and shown through an object URL,
    // neither of which jsdom has: both stand in for this test alone.
    const globals = global as any;
    const real = { fetch: globals.fetch, create: globals.URL.createObjectURL, revoke: globals.URL.revokeObjectURL };
    globals.fetch = jest.fn().mockResolvedValue({
      ok: true,
      blob: () => Promise.resolve(new Blob(['png'], { type: 'image/png' })),
    });
    globals.URL.createObjectURL = jest.fn(() => 'blob:mark');
    globals.URL.revokeObjectURL = jest.fn();
    try {
      apiFetch.mockResolvedValue(
        response([
          source(),
          source({
            sourceId: 'source.b.portal',
            dirName: 'source.b.portal@1',
            name: 'Beta Portal',
            iconUrl: '/api/discovery/sources/source.b.portal@1/icon',
          }),
        ])
      );
      const { unmount } = renderPage();
      // Alpha ships no mark, so the source glyph stands in for it; Beta's mark
      // is its image, once the fetch lands.
      await waitFor(() => expect(card('source.b.portal@1').querySelector('img')).not.toBeNull());
      const pictures: [string, string][] = [
        ['source.a.portal@1', 'Alpha Portal'],
        ['source.b.portal@1', 'Beta Portal'],
      ];
      for (const [dirName, name] of pictures) {
        expect(getByTooltip(card(dirName), 'Source')).not.toHaveAttribute('data-tooltip-side');
        expect(getByTooltip(card(dirName), name)).not.toHaveAttribute('data-tooltip-side');
      }
      // Beta's is the loaded mark's frame, not the glyph that stood in for it.
      expect(getByTooltip(card('source.b.portal@1'), 'Beta Portal').querySelector('img')).not.toBeNull();
      // Gone while the stand-ins are in place, as the mark lets its URL go.
      unmount();
    } finally {
      globals.fetch = real.fetch;
      globals.URL.createObjectURL = real.create;
      globals.URL.revokeObjectURL = real.revoke;
    }
  });

  test('an empty roster explains itself rather than showing a blank grid', async () => {
    apiFetch.mockResolvedValue(response([]));
    renderPage();
    expect(
      await screen.findByText('This deployment has no Discovery Catalog sources configured.')
    ).toBeInTheDocument();
  });

  test('a failed load surfaces the error and keeps a retry', async () => {
    apiFetch.mockRejectedValue(new Error('backend is down'));
    renderPage();
    expect(await screen.findByText('backend is down')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
    // Its face is only ↻: hovering it says Retry, as the Node and Model
    // Catalog pages' Retry does.
    expect(getByTooltip(document.body, 'Retry')).toBe(screen.getByRole('button', { name: 'Retry' }));
  });

  test('a failed load does not say the deployment has no sources', async () => {
    apiFetch.mockRejectedValue(new Error('backend is down'));
    renderPage();
    expect(await screen.findByText('backend is down')).toBeInTheDocument();
    expect(
      screen.queryByText('This deployment has no Discovery Catalog sources configured.')
    ).toBeNull();
  });

  test('it asks the backend to filter rather than filtering locally', async () => {
    // One implementation of "does this match", so the chips and the search box
    // cannot disagree with each other.
    apiFetch.mockResolvedValue(response([source()]));
    renderPage();
    await screen.findAllByText('Alpha Portal');
    expect(apiFetch).toHaveBeenCalledWith('/api/discovery/catalog');
  });
});


describe('DiscoveryCatalogBrowse: federated search mode', () => {
  test('a query in the URL swaps the card grid for portal results', async () => {
    routeApi({
      '/catalog': response([source()]),
      '/api/discovery/search': searchResponse({
        resources: [resourceRow(), resourceRow({ resourceId: 'x', name: 'Cycle Parking' })],
        sources: [{ sourceId: 'source.a.portal', status: 'ok', count: 2 }],
      }),
    });
    renderPage('/catalog/discovery?q=bike');
    expect(await screen.findByText('Bike Routes', {}, SEARCH_WAIT)).toBeInTheDocument();
    expect(screen.getByText('Cycle Parking')).toBeInTheDocument();
    // The source CARDS are gone while results are showing.
    expect(document.querySelector('[data-discovery-source]')).toBeNull();
  });

  test('each result is tagged with the portal it came from', async () => {
    routeApi({
      '/catalog': response([source()]),
      '/api/discovery/search': searchResponse({
        resources: [resourceRow()],
        sources: [{ sourceId: 'source.a.portal', status: 'ok' }],
      }),
    });
    renderPage('/catalog/discovery?q=bike');
    await screen.findByText('Bike Routes', {}, SEARCH_WAIT);
    const row = document.querySelector('[data-discovery-resource]') as HTMLElement;
    expect(row).not.toBeNull();
    expect(within(row).getByText('Alpha Portal')).toBeInTheDocument();
    // The tag and the icon in it name the portal, and ask for no side.
    const named = getAllByTooltip(row, 'Alpha Portal');
    expect(named).toHaveLength(2);
    named.forEach((el) => expect(el).not.toHaveAttribute('data-tooltip-side'));
  });

  test('a portal that did not answer is named, and the rest still render', async () => {
    // The property that matters: one portal having a bad afternoon must not
    // empty the page.
    routeApi({
      '/catalog': response([
        source(),
        source({ sourceId: 'source.b.other', dirName: 'source.b.other@1', name: 'Beta Portal' }),
      ]),
      '/api/discovery/search': searchResponse({
        resources: [resourceRow()],
        sources: [
          { sourceId: 'source.a.portal', status: 'ok' },
          { sourceId: 'source.b.other', status: 'failed', detail: 'timed out' },
        ],
      }),
    });
    renderPage('/catalog/discovery?q=bike');
    expect(await screen.findByText(/Beta Portal did not answer/, {}, SEARCH_WAIT)).toBeInTheDocument();
    expect(screen.getByText('Bike Routes')).toBeInTheDocument();
  });

  test('a link-only source reporting unsupported is not called a failure', async () => {
    routeApi({
      '/catalog': response([source()]),
      '/api/discovery/search': searchResponse({
        resources: [resourceRow()],
        sources: [
          { sourceId: 'source.a.portal', status: 'ok' },
          { sourceId: 'source.curio.direct-url', status: 'unsupported' },
        ],
      }),
    });
    renderPage('/catalog/discovery?q=bike');
    await screen.findByText('Bike Routes', {}, SEARCH_WAIT);
    expect(screen.queryByText(/did not answer/)).toBeNull();
  });

  test('a storage source still being scanned is said to be, not to have failed', async () => {
    routeApi({
      '/catalog': response([
        source(),
        source({ sourceId: 'source.curio.example-storage', dirName: 'source.curio.example-storage@1', name: 'Example storage' }),
      ]),
      '/api/discovery/search': searchResponse({
        resources: [resourceRow()],
        sources: [
          { sourceId: 'source.a.portal', status: 'ok' },
          { sourceId: 'source.curio.example-storage', status: 'scanning' },
        ],
      }),
    });
    renderPage('/catalog/discovery?q=bike');
    expect(
      await screen.findByText(
        'Example storage is still being scanned; its rows appear here when it is done.',
        {},
        SEARCH_WAIT
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/did not answer/)).toBeNull();
  });

  test('no matches anywhere says so', async () => {
    routeApi({
      '/catalog': response([source()]),
      '/api/discovery/search': searchResponse({
        sources: [{ sourceId: 'source.a.portal', status: 'ok', count: 0 }],
      }),
    });
    renderPage('/catalog/discovery?q=nothing');
    expect(
      await screen.findByText(/No portal returned anything/, {}, SEARCH_WAIT)
    ).toBeInTheDocument();
  });

  test('the roster is not filtered by the search text', async () => {
    // That text is a question for the portals, not for the roster - the rail
    // counts and the source names beside results both come from the roster.
    routeApi({
      '/catalog': response([source()]),
      '/api/discovery/search': searchResponse({ sources: [] }),
    });
    renderPage('/catalog/discovery?q=bike');
    await screen.findByText(/No portal returned anything/, {}, SEARCH_WAIT);
    const rosterCalls = apiFetch.mock.calls
      .map((c) => c[0])
      .filter((p) => p.includes('/discovery/catalog'));
    expect(rosterCalls.every((p) => !p.includes('q='))).toBe(true);
  });

  test('an access filter narrows the search as it narrows the cards (#627)', async () => {
    // A row from a source the filter leaves out has no source on this page,
    // so its Download would have nothing to start from.
    routeApi({
      '/catalog': { ...response([source()]), facets: { provider: { socrata: 1 }, auth: { public: 1 } } },
      '/api/discovery/search': searchResponse({
        resources: [resourceRow()],
        sources: [{ sourceId: 'source.a.portal', status: 'ok' }],
      }),
    });
    renderPage('/catalog/discovery?q=bike');
    await screen.findByText('Bike Routes', {}, SEARCH_WAIT);
    fireEvent.click(screen.getByRole('button', { name: /^Public/ }));
    await waitFor(() => {
      const searches = apiFetch.mock.calls
        .map((c) => String(c[0]))
        .filter((p) => p.startsWith('/api/discovery/search'));
      expect(searches[searches.length - 1]).toContain('auth=public');
    }, SEARCH_WAIT);
    const searches = apiFetch.mock.calls
      .map((c) => String(c[0]))
      .filter((p) => p.startsWith('/api/discovery/search'));
    expect(searches[searches.length - 1]).toContain('q=bike');
  });

  // A loaded CI runner can land the rows after Testing Library's default wait.
  test('results from a search that answers late replace the cards too', async () => {
    routeApi({
      '/catalog': response([source()]),
      '/api/discovery/search': searchResponse({
        resources: [resourceRow()],
        sources: [{ sourceId: 'source.a.portal', status: 'ok' }],
      }),
    });
    answerSearchesLate(apiFetch);
    renderPage('/catalog/discovery?q=bike');
    expect(await screen.findByText('Bike Routes', {}, SEARCH_WAIT)).toBeInTheDocument();
    expect(document.querySelector('[data-discovery-source]')).toBeNull();
  });
});


describe('DiscoveryCatalogBrowse: a source of endpoints', () => {
  const county = source({
    sourceId: 'source.county.photo',
    dirName: 'source.county.photo@1',
    name: 'County Photo',
    publisher: 'The County',
    provider: 'request',
    kind: 'service',
    capabilities: { ...source().capabilities, formats: ['collection'] },
  });

  test('the intro names portals, storage and endpoints', async () => {
    apiFetch.mockResolvedValue(response([county]));
    renderPage();
    await screen.findAllByText('County Photo');
    expect(document.body).toHaveTextContent(
      'Data portals, storage and endpoints this deployment can reach. Type to search all of them at once, ' +
        'or open one to browse it. What you add or download lands in your Data Catalog.'
    );
  });

  test('its card and its row of the filter say Endpoint, and a portal beside it keeps its words', async () => {
    apiFetch.mockResolvedValue(response([county, source()]));
    renderPage();
    await screen.findAllByText('County Photo');
    const tile = within(card('source.county.photo@1'));
    expect(tile.getByText('Endpoint')).toBeInTheDocument();
    expect(tile.getByText('MAP TILES')).toBeInTheDocument();
    expect(tile.queryByText(/COLLECTION/)).toBeNull();
    expect(tile.getByRole('button', { name: 'Browse endpoints' })).toBeInTheDocument();
    expect(tile.queryByRole('button', { name: 'Browse datasets' })).toBeNull();

    const portal = within(card('source.a.portal@1'));
    expect(portal.getByText('CSV · GEOJSON')).toBeInTheDocument();
    expect(portal.getByRole('button', { name: 'Browse datasets' })).toBeInTheDocument();

    const filter = within(screen.getByRole('complementary', { name: 'Filter portals' }));
    expect(filter.getByRole('button', { name: /^Endpoint/ })).toBeInTheDocument();
    expect(filter.getByRole('button', { name: /^Socrata/ })).toBeInTheDocument();
  });

  test("on a narrow card its id gives way, the whole of it in the tooltip, and not MAP TILES", async () => {
    apiFetch.mockResolvedValue(response([county, source()]));
    renderPage();
    await screen.findAllByText('County Photo');
    const tile = within(card('source.county.photo@1'));
    expect(tile.getByText('source.county.photo')).toHaveClass('metaRight', 'metaClipped');
    expect(tile.getByText('source.county.photo')).toHaveAttribute('data-tooltip', 'source.county.photo');
    expect(tile.getByText('MAP TILES')).toHaveClass('metaLeft', 'metaWhole');
    const css = fs.readFileSync(
      path.resolve(__dirname, '../../pages/catalog/CatalogBrowseLayout.module.css'),
      'utf8'
    );
    expect(declaredValue(css, '.metaLeft.metaWhole', 'flex')).toBe('none');
    expect(declaredValue(css, '.metaRight.metaClipped', 'flex-shrink')).toBe('1');
    // A portal's card is laid out as before.
    const portal = within(card('source.a.portal@1'));
    expect(portal.getByText('source.a.portal')).not.toHaveClass('metaClipped');
    expect(portal.getByText('CSV · GEOJSON')).not.toHaveClass('metaWhole');
  });

  test('a search over every source shows its row as its own page does', async () => {
    routeApi({
      '/catalog': response([county, source()]),
      '/api/discovery/search': searchResponse({
        resources: [
          resourceRow({
            sourceId: county.sourceId,
            sourceName: county.name,
            resourceId: 'photo',
            name: 'County aerial photo',
            description: 'The whole county.',
            formats: ['collection'],
            kind: 'rasters',
            heldFormats: {},
          }),
          resourceRow({ description: 'Every route.' }),
        ],
        sources: [
          { sourceId: county.sourceId, status: 'ok' },
          { sourceId: 'source.a.portal', status: 'ok' },
        ],
      }),
    });
    renderPage('/catalog/discovery?q=county');
    await screen.findByText('County aerial photo', {}, SEARCH_WAIT);
    const rowOf = (id: string) =>
      within(document.querySelector(`[data-discovery-resource="${id}"]`) as HTMLElement);
    const photo = rowOf('photo');
    expect(
      photo.getByText(
        'The whole county. Adding it downloads nothing: maps stream it straight from its service, ' +
          'and a node downloads only the tiles it reads.'
      )
    ).toBeInTheDocument();
    expect(photo.getByText('Map tiles')).toBeInTheDocument();
    expect(photo.getByText('ENDPOINT')).toBeInTheDocument();
    expect(photo.getByRole('button', { name: 'Add to Data Catalog' })).toBeEnabled();
    expect(photo.queryByRole('button', { name: 'Download' })).toBeNull();

    const portal = rowOf('abcd-1234');
    expect(portal.getByText('Every route.')).toBeInTheDocument();
    expect(portal.getByText('GEOJSON')).toBeInTheDocument();
    expect(portal.getByRole('button', { name: 'Download' })).toBeEnabled();
  });
});


describe('DiscoveryCatalogBrowse: a key saved in API Settings (#626)', () => {
  const needsToken = (present: boolean) =>
    source({
      auth: { mode: 'required-token', required: true, usesToken: true,
              secretId: 'socrata.app-token', present, helpUrl: null },
    });

  test('the cards reload, and read Token set', async () => {
    apiFetch.mockResolvedValue(response([needsToken(false)]));
    renderPage();
    await screen.findAllByText('Alpha Portal');
    const tile = within(card('source.a.portal@1'));
    expect(tile.getByText('Token needed')).toBeInTheDocument();

    apiFetch.mockResolvedValue(response([needsToken(true)]));
    act(() => notifyDiscoveryCatalogRefresh());
    expect(await tile.findByText('Token set')).toBeInTheDocument();
    expect(tile.queryByText('Token needed')).toBeNull();
  });

  test("a source's page reloads the source, and searches once the key is set", async () => {
    apiFetch.mockImplementation((path: string) =>
      Promise.resolve(path.includes('/search') ? searchResponse() : needsToken(false))
    );
    render(
      <MemoryRouter initialEntries={['/catalog/discovery/source.a.portal@1']}>
        <Routes>
          <Route path="/catalog/discovery/:sourceDir" element={<DiscoverySourceDetail />} />
        </Routes>
      </MemoryRouter>
    );
    expect(await screen.findByText('Alpha Portal needs a token before it can be searched.')).toBeInTheDocument();

    apiFetch.mockImplementation((path: string) =>
      Promise.resolve(path.includes('/search') ? searchResponse() : needsToken(true))
    );
    act(() => notifyDiscoveryCatalogRefresh());
    expect(await screen.findByRole('searchbox', { name: 'Search Alpha Portal' })).toBeInTheDocument();
    expect(screen.queryByText(/needs a token/)).toBeNull();
  });
});
