/**
 * A service source's page (OpenStreetMap): the resources its manifest
 * declares, each downloaded once its questions are answered, and named after
 * the place it covers unless the person names it.
 */
import React from 'react';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

import { DiscoverySourceDetail } from '../../pages/discovery/DiscoverySourceDetail';
import { resetDiscoveryAcquisitions } from '../../services/discoveryCatalog/discoveryCatalogHooks';
import { DatasetDetailsProvider } from '../../components/datasets/catalog/DatasetDetailsProvider';
import {
  DISCOVERY_PROVIDER_LABEL,
  SERVICE_PROVIDER_TYPES,
  browseSourceLabel,
  downloadBody,
  isEndpointSource,
  isServiceSource,
  sourceFormatLabels,
  type DiscoverySourceRow,
} from '../../services/discoveryCatalog';
import { PROVIDER_FILTERS } from '../../pages/discovery/discoveryBrowseConstants';

jest.mock('../../utils/authApi', () => ({
  apiFetch: jest.fn(),
  getToken: jest.fn(() => 'token'),
}));
jest.mock('../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
// The details modal pulls in the chart stack; this page only opens it.
jest.mock('../../components/datasets/catalog/DatasetDetailModal', () => ({
  DatasetDetailModal: () => null,
}));

// eslint-disable-next-line @typescript-eslint/no-var-requires
const { apiFetch } = require('../../utils/authApi') as { apiFetch: jest.Mock };

const AREA = {
  id: 'area', type: 'area', label: 'Area', description: '', required: true, accepts: ['names'],
};

const source: DiscoverySourceRow = {
  sourceId: 'source.osm.openstreetmap',
  dirName: 'source.osm.openstreetmap@1',
  name: 'OpenStreetMap',
  version: '1.0.0',
  description: '',
  publisher: 'OpenStreetMap contributors',
  homepage: 'https://www.openstreetmap.org',
  license: 'ODbL 1.0',
  tags: [],
  iconUrl: null,
  provider: 'autark-osm',
  baseUrl: 'https://overpass-api.de',
  auth: { mode: 'public', required: false, usesToken: false, secretId: null, present: false, helpUrl: null },
  capabilities: { search: true, describe: true, download: true, formats: ['geojson'], maxDownloadBytes: 1 },
  kind: 'service',
  resources: [],
  createdAt: null,
  updatedAt: null,
};

const parks = {
  sourceId: source.sourceId,
  sourceName: source.name,
  resourceId: 'parks',
  name: 'Parks',
  description: 'Parks, gardens, woods and other green space.',
  publisher: 'OpenStreetMap contributors',
  formats: ['geojson'],
  updatedAt: null,
  landingUrl: null,
  sizeHint: null,
  acquirable: true,
  alreadyHeldDatasetId: null,
  heldFormats: {},
  parameters: [AREA],
  kind: 'table',
  fileCount: null,
  fieldValues: [],
  samples: [],
};

function renderPage(dirName = source.dirName) {
  return render(
    <MemoryRouter initialEntries={[`/catalog/discovery/${dirName}`]}>
      <DatasetDetailsProvider closeOnNavigate>
        <Routes>
          <Route path="/catalog/discovery/:sourceDir" element={<DiscoverySourceDetail />} />
        </Routes>
      </DatasetDetailsProvider>
    </MemoryRouter>,
  );
}

// Places as the server's place search answers them: OpenStreetMap's own name
// and Nominatim's English label (Köln as test_places.py's Nominatim answer gives it).
const ILLINOIS = {
  name: 'Illinois', label: 'Illinois, United States',
  box: [-91.513052, 36.970131, -87.019924, 42.508338], kind: 'boundary/administrative', boundary: true,
};
const GOLF = {
  name: 'Golf', label: 'Golf, Cook County, Illinois', box: [-87.8, 42.05, -87.78, 42.06],
  kind: 'boundary/administrative', boundary: true,
};
const KOELN = {
  name: 'Köln', label: 'Cologne, North Rhine-Westphalia, Germany',
  box: [6.77253, 50.83044, 7.162028, 51.084974], kind: 'boundary/administrative', boundary: true,
};
const INNENSTADT = {
  name: 'Innenstadt', label: 'Innenstadt, Cologne, North Rhine-Westphalia, Germany',
  box: [6.929, 50.917, 6.99, 50.955], kind: 'boundary/administrative', boundary: true,
};
const COLOGNE_PLACES = {
  Cologne: [KOELN],
  'Innenstadt, Köln': [INNENSTADT],
  // Nominatim finds a place by its English name too; the loader does not.
  'Innenstadt, Cologne': [INNENSTADT],
};

/** The server, with the place search answering each query with its own places. */
function serve(acquireAnswer = { jobId: 'j1', status: 'queued' }, places: Record<string, unknown[]> = {}) {
  apiFetch.mockImplementation((path: string) => {
    if (path.startsWith('/api/discovery/places?')) {
      const query = new URLSearchParams(path.split('?')[1]).get('q') ?? '';
      return Promise.resolve({ places: places[query] ?? [] });
    }
    if (path.includes('/acquire')) return Promise.resolve(acquireAnswer);
    if (path.startsWith('/api/discovery/jobs/')) return Promise.resolve({ jobId: 'j1', status: 'running' });
    if (path.includes('/search')) {
      return Promise.resolve({
        resources: [parks],
        sources: [{ sourceId: source.sourceId, status: 'ok', count: 1 }],
        nextCursor: null,
        totalHint: null,
        truncated: false,
      });
    }
    return Promise.resolve(source);
  });
}

async function settle() {
  await act(async () => {
    await jest.advanceTimersByTimeAsync(0);
  });
  await act(async () => {
    await jest.advanceTimersByTimeAsync(400);
  });
}

function acquireCall() {
  return apiFetch.mock.calls.find(([path]) => String(path).includes('/acquire'));
}

beforeEach(() => {
  apiFetch.mockReset();
  jest.useFakeTimers();
});
afterEach(() => jest.useRealTimers());
afterEach(resetDiscoveryAcquisitions);

test('a service is its own kind of source, with a label and a filter chip', () => {
  expect(isServiceSource(source)).toBe(true);
  expect(isServiceSource({ kind: 'storage' })).toBe(false);
  expect(DISCOVERY_PROVIDER_LABEL['autark-osm']).toBe('OpenStreetMap (Autark)');
  expect(PROVIDER_FILTERS.map((f) => f.value)).toContain('autark-osm');
});

test('a request source is a service labelled Endpoint, with a filter chip', () => {
  expect(SERVICE_PROVIDER_TYPES).toContain('request');
  expect(DISCOVERY_PROVIDER_LABEL.request).toBe('Endpoint');
  expect(PROVIDER_FILTERS.find((f) => f.value === 'request')?.label).toBe('Endpoint');
});

test('only a request source is one of endpoints: every other source keeps its own words', () => {
  const others = PROVIDER_FILTERS.map((f) => f.value).filter((value) => value !== 'request');
  expect(others).toEqual(expect.arrayContaining(['socrata', 's3', 'mapillary', 'google-streetview', 'overture']));
  for (const provider of others) {
    const other = { ...source, provider };
    expect(isEndpointSource(other)).toBe(false);
    expect(browseSourceLabel(other)).toBe(provider === 'direct' ? 'Add by link' : 'Browse datasets');
    expect(sourceFormatLabels(other)).toEqual(['GEOJSON']);
  }
  const endpoints = { ...source, provider: 'request' as const };
  expect(isEndpointSource(endpoints)).toBe(true);
  expect(browseSourceLabel(endpoints)).toBe('Browse endpoints');
  expect(sourceFormatLabels(endpoints)).toEqual(['MAP TILES']);
});

test('a download is named after the row for a portal, and after the place for a service', () => {
  expect(downloadBody({ kind: 'portal' }, { name: 'Crimes' }, 'csv')).toEqual({ format: 'csv', title: 'Crimes' });
  expect(downloadBody(source, { name: 'Parks' }, 'geojson', { area: 1 })).toEqual({
    format: 'geojson',
    parameters: { area: 1 },
  });
  expect(downloadBody(source, { name: 'Parks' }, 'geojson', undefined, '  Golf parks ')).toEqual({
    format: 'geojson',
    title: 'Golf parks',
  });
});

test('the page lists the declared resources, and Download asks for the area first', async () => {
  serve();
  renderPage();
  await settle();
  const row = document.querySelector('[data-discovery-resource="parks"]') as HTMLElement;
  expect(within(row).getByText('Parks')).toBeInTheDocument();
  // The source's own page links its homepage; the row does not repeat it as a portal page.
  expect(within(row).queryByText(/View on the portal/)).toBeNull();

  fireEvent.click(within(row).getByRole('button', { name: 'Download' }));
  expect(acquireCall()).toBeUndefined();
  const dialog = screen.getByRole('dialog');
  expect(within(dialog).getByText('Area is needed.')).toBeInTheDocument();
  const name = within(dialog).getByLabelText('Name in your Data Catalog') as HTMLInputElement;
  expect(name.value).toBe('');
  expect(name.placeholder).toBe('Parks, and the place it covers');
});

test('the area is named areas inside a place, and no title is sent unless typed', async () => {
  serve(undefined, { Illinois: [ILLINOIS], 'Golf, Illinois': [GOLF] });
  renderPage();
  await settle();
  const row = document.querySelector('[data-discovery-resource="parks"]') as HTMLElement;
  fireEvent.click(within(row).getByRole('button', { name: 'Download' }));
  const dialog = screen.getByRole('dialog');
  // Names are the only form this source takes, so there are no tabs to pick from.
  expect(within(dialog).queryByRole('tab')).toBeNull();

  fireEvent.change(within(dialog).getByPlaceholderText(/A city or region/), { target: { value: 'Illinois' } });
  fireEvent.change(within(dialog).getByPlaceholderText(/A neighbourhood or district/), { target: { value: 'Golf' } });
  await act(async () => {
    fireEvent.click(within(dialog).getByRole('button', { name: 'Search' }));
    await jest.advanceTimersByTimeAsync(0);
  });
  fireEvent.click(within(dialog).getByRole('button', { name: /^Golf/ }));
  await act(async () => {
    fireEvent.click(within(dialog).getByRole('button', { name: 'Download' }));
    await jest.advanceTimersByTimeAsync(0);
  });

  const call = acquireCall();
  expect(call?.[0]).toBe('/api/discovery/sources/source.osm.openstreetmap%401/resources/parks/acquire');
  expect(JSON.parse(String(call?.[1]?.body))).toEqual({
    format: 'geojson',
    parameters: { area: { names: { geocodeArea: 'Illinois', areas: ['Golf'] } } },
  });
});

/** Open Parks' download, type the place and an area, search, and pick the area found. */
async function pickInnenstadtOf(place: string) {
  const row = document.querySelector('[data-discovery-resource="parks"]') as HTMLElement;
  fireEvent.click(within(row).getByRole('button', { name: 'Download' }));
  const dialog = screen.getByRole('dialog');
  fireEvent.change(within(dialog).getByPlaceholderText(/A city or region/), { target: { value: place } });
  fireEvent.change(within(dialog).getByPlaceholderText(/A neighbourhood or district/), { target: { value: 'Innenstadt' } });
  await act(async () => {
    fireEvent.click(within(dialog).getByRole('button', { name: 'Search' }));
    await jest.advanceTimersByTimeAsync(0);
  });
  fireEvent.click(within(dialog).getByRole('button', { name: /^Innenstadt/ }));
  return dialog;
}

async function clickDownload(dialog: HTMLElement) {
  await act(async () => {
    fireEvent.click(within(dialog).getByRole('button', { name: 'Download' }));
    await jest.advanceTimersByTimeAsync(0);
  });
}

test('a place typed in English in Within is downloaded as OpenStreetMap names it', async () => {
  serve(undefined, COLOGNE_PLACES);
  renderPage();
  await settle();
  const dialog = await pickInnenstadtOf('Cologne');
  await clickDownload(dialog);

  expect(JSON.parse(String(acquireCall()?.[1]?.body))).toEqual({
    format: 'geojson',
    parameters: { area: { names: { geocodeArea: 'Köln', areas: ['Innenstadt'] } } },
  });
});

test('a place in Within that OpenStreetMap does not have stops the download, saying so', async () => {
  serve(undefined, COLOGNE_PLACES);
  renderPage();
  await settle();
  const dialog = await pickInnenstadtOf('Cologne');
  // The place is changed after its areas were picked, so Download looks it up.
  fireEvent.change(within(dialog).getByPlaceholderText(/A city or region/), { target: { value: 'Atlantis' } });
  await clickDownload(dialog);

  expect(acquireCall()).toBeUndefined();
  expect(within(dialog).getByText('Area: No city or region called "Atlantis" in OpenStreetMap.')).toBeInTheDocument();
});

describe('an endpoint, a photo its service gives as map tiles', () => {
  const county: DiscoverySourceRow = {
    ...source,
    sourceId: 'source.county.photo',
    dirName: 'source.county.photo@1',
    name: 'County Photo',
    publisher: 'The County',
    provider: 'request',
    baseUrl: 'https://county.example/ImageServer',
    capabilities: { ...source.capabilities, formats: ['collection'] },
  };
  const photo = {
    ...parks,
    sourceId: county.sourceId,
    sourceName: county.name,
    resourceId: 'photo',
    name: 'County aerial photo',
    description: 'The whole county.',
    publisher: 'The County',
    formats: ['collection'],
    parameters: [],
    kind: 'rasters',
  };
  const job = {
    jobId: 'j1', bytesRead: 0, totalBytes: null, error: null, datasetId: null, dataset: null,
    alreadyPresent: false, unchanged: false, sourceId: county.dirName, resourceId: 'photo',
  };

  /** The server: an add's job ends as *ended*, and the listing holds *held*. */
  function serveCounty(ended: Record<string, unknown> = {}, held: Record<string, string> = {}) {
    apiFetch.mockImplementation((path: string) => {
      if (path.includes('/acquire')) return Promise.resolve({ ...job, status: 'queued', stageMessage: 'Queued' });
      if (path.startsWith('/api/discovery/jobs/')) return Promise.resolve({ ...job, ...ended });
      if (path.includes('/search')) {
        return Promise.resolve({
          resources: [{ ...photo, heldFormats: held }],
          sources: [{ sourceId: county.sourceId, status: 'ok', count: 1 }],
          nextCursor: null,
          totalHint: null,
          truncated: false,
        });
      }
      return Promise.resolve(county);
    });
  }

  const row = () => document.querySelector('[data-discovery-resource="photo"]') as HTMLElement;
  const add = () => within(row()).queryByRole('button', { name: 'Add to Data Catalog' });

  async function clickAdd() {
    await act(async () => {
      fireEvent.click(add() as HTMLElement);
      await jest.advanceTimersByTimeAsync(0);
    });
  }

  /** The row's own words, held or not. */
  function expectItsWords() {
    expect(
      within(row()).getByText(
        'The whole county. Adding it downloads nothing: maps stream it straight from its service, ' +
          'and a node downloads only the tiles it reads.',
      ),
    ).toBeInTheDocument();
    expect(within(row()).getByText('Map tiles')).toBeInTheDocument();
    expect(within(row()).getByText('ENDPOINT')).toHaveClass('formatBadge_endpoint');
    expect(row()).not.toHaveTextContent(/Rasters|COLLECTION/);
    expect(within(row()).queryByRole('button', { name: 'Download' })).toBeNull();
  }

  test('its page says Endpoint, and its row what adding it does', async () => {
    serveCounty();
    renderPage(county.dirName);
    await settle();
    expect(document.body).toHaveTextContent('The County · Endpoint · Public');
    expectItsWords();
    expect(row()).not.toHaveTextContent('In your Data Catalog');
  });

  test('one click adds it, with no dialog and nothing of the row moving meanwhile', async () => {
    serveCounty({
      status: 'completed',
      datasetId: 'imported.xphoto',
      dataset: { id: 'imported.xphoto', title: 'County aerial photo', format: 'collection' },
    });
    renderPage(county.dirName);
    await settle();
    const before = row().textContent;
    await clickAdd();
    expect(screen.queryByRole('dialog')).toBeNull();
    const call = acquireCall();
    expect(call?.[0]).toBe('/api/discovery/sources/source.county.photo%401/resources/photo/acquire');
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ format: 'collection' });
    // Its job runs: the row reads as before, its one button waiting in place.
    expect(row().textContent).toBe(before);
    expect(within(row()).queryByRole('progressbar')).toBeNull();
    expect(within(row()).getAllByRole('button')).toEqual([add()]);
    expect(add()).toBeDisabled();

    await act(async () => {
      await jest.advanceTimersByTimeAsync(1000);
    });
    expect(add()).toBeNull();
    expect(within(row()).getByText('In your Data Catalog')).toBeInTheDocument();
    expect(within(row()).getByRole('button', { name: 'View endpoint' })).toBeInTheDocument();
    expectItsWords();
  });

  test('a double click adds it once', async () => {
    serveCounty({ status: 'completed', datasetId: 'imported.xphoto', dataset: { id: 'imported.xphoto' } });
    renderPage(county.dirName);
    await settle();
    await act(async () => {
      // Both come before the server has answered the first.
      fireEvent.click(add() as HTMLElement);
      fireEvent.click(add() as HTMLElement);
      await jest.advanceTimersByTimeAsync(1000);
    });
    expect(apiFetch.mock.calls.filter(([path]) => String(path).includes('/acquire'))).toHaveLength(1);
    expect(within(row()).getByText('In your Data Catalog')).toBeInTheDocument();
  });

  test('it is held after a reload', async () => {
    serveCounty({}, { collection: 'imported.xphoto' });
    renderPage(county.dirName);
    await settle();
    expect(add()).toBeNull();
    expect(within(row()).getByText('In your Data Catalog')).toBeInTheDocument();
    expect(within(row()).getByRole('button', { name: 'View endpoint' })).toBeInTheDocument();
    expectItsWords();
  });

  test('an add that failed says why, and offers the button again', async () => {
    serveCounty({ status: 'failed', error: 'the disk is full' });
    renderPage(county.dirName);
    await settle();
    await clickAdd();
    await act(async () => {
      await jest.advanceTimersByTimeAsync(1000);
    });
    expect(within(row()).getByRole('alert')).toHaveTextContent('the disk is full');
    expect(add()).toBeEnabled();
  });
});
