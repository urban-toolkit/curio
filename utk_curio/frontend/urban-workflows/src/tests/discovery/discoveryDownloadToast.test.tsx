import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

import { DiscoverySourceDetail } from '../../pages/discovery/DiscoverySourceDetail';
import { invalidateDiscoveryCatalogCache } from '../../services/discoveryCatalog';
import { resetDiscoveryAcquisitions } from '../../services/discoveryCatalog/discoveryCatalogHooks';
import { SEARCH_WAIT, answerSearchesLate } from '../_support/discoverySearch';

/**
 * A finished download says so, like an import does.
 *
 * Importing a file raised "Registered ... in the Data Catalog."; downloading
 * the same kind of file from a portal raised nothing, and the only sign it had
 * landed was the row's button changing. It now toasts, with the "View details"
 * every toast about a dataset carries.
 */

jest.mock('../../utils/authApi', () => ({
  apiFetch: jest.fn(),
  getToken: jest.fn(() => 'token'),
}));

const mockShowToast = jest.fn();
jest.mock('../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: mockShowToast }),
}));

// eslint-disable-next-line @typescript-eslint/no-var-requires
const { apiFetch } = require('../../utils/authApi') as { apiFetch: jest.Mock };

const source = {
  sourceId: 'source.a.portal',
  dirName: 'source.a.portal@1',
  name: 'Alpha Portal',
  version: '1.0.0',
  description: '',
  publisher: 'Alpha City',
  homepage: null,
  license: '',
  tags: [],
  iconUrl: null,
  provider: 'socrata',
  baseUrl: 'https://alpha.example',
  auth: { mode: 'public', required: false, usesToken: false, secretId: null, present: false, helpUrl: null },
  capabilities: { search: true, describe: true, download: true, formats: ['csv'], maxDownloadBytes: 67108864 },
  createdAt: null,
  updatedAt: null,
};

const row = {
  sourceId: 'source.a.portal',
  sourceName: 'Alpha Portal',
  resourceId: 'abcd-1234',
  name: 'Bike Routes',
  description: '',
  publisher: 'Alpha City',
  formats: ['csv'],
  updatedAt: null,
  landingUrl: null,
  sizeHint: null,
  acquirable: true,
  alreadyHeldDatasetId: null,
};

const job = (over: Record<string, unknown>) => ({
  jobId: 'j1',
  status: 'running',
  bytesRead: 0,
  totalBytes: null,
  stageMessage: 'Downloading…',
  error: null,
  datasetId: null,
  dataset: null,
  alreadyPresent: false,
  unchanged: false,
  sourceId: 'source.a.portal@1',
  resourceId: 'abcd-1234',
  ...over,
});

beforeEach(() => {
  invalidateDiscoveryCatalogCache();
  mockShowToast.mockReset();
  apiFetch.mockReset();
  apiFetch.mockImplementation((path: string) => {
    if (path.includes('/search')) {
      return Promise.resolve({ resources: [row], sources: [], nextCursor: null, totalHint: 1, truncated: false });
    }
    if (path.includes('/acquire')) return Promise.resolve(job({ status: 'queued' }));
    if (path.includes('/api/discovery/jobs/')) {
      return Promise.resolve(
        job({ status: 'completed', datasetId: 'imported.xbikes', dataset: { title: 'Bike Routes' } })
      );
    }
    if (path.includes('/api/discovery/sources/')) return Promise.resolve(source);
    return Promise.reject(new Error(`unexpected call: ${path}`));
  });
});

afterEach(resetDiscoveryAcquisitions);

async function downloadBikeRoutes() {
  render(
    <MemoryRouter initialEntries={['/catalog/discovery/source.a.portal@1?q=bike']}>
      <Routes>
        <Route path="/catalog/discovery/:sourceDir" element={<DiscoverySourceDetail />} />
      </Routes>
    </MemoryRouter>
  );
  const title = await screen.findByText('Bike Routes', {}, SEARCH_WAIT);
  const card = title.closest('[data-discovery-resource]') as HTMLElement;
  fireEvent.click(within(card).getByRole('button', { name: 'Download' }));
}

test('a finished download toasts, with a way to the dataset', async () => {
  await downloadBikeRoutes();

  await waitFor(
    () =>
      expect(mockShowToast).toHaveBeenCalledWith(
        'Downloaded Bike Routes to your Data Catalog.',
        'success',
        { action: expect.objectContaining({ label: 'View details' }) }
      ),
    { timeout: 4000 }
  );
});

test('a download that kept only some of its files says how many could not be fetched', async () => {
  const answer = apiFetch.getMockImplementation() as (path: string) => Promise<unknown>;
  apiFetch.mockImplementation((path: string) => {
    if (path.includes('/api/discovery/jobs/')) {
      return Promise.resolve(
        job({
          status: 'completed',
          datasetId: 'imported.xbikes',
          dataset: { title: 'Bike Routes' },
          stageMessage: 'Added to your Data Catalog; 1 could not be fetched',
          note: '1 could not be fetched',
        })
      );
    }
    return answer(path);
  });
  await downloadBikeRoutes();

  await waitFor(
    () =>
      expect(mockShowToast).toHaveBeenCalledWith(
        'Downloaded Bike Routes to your Data Catalog; 1 could not be fetched.',
        'warning',
        { action: expect.objectContaining({ label: 'View details' }) }
      ),
    { timeout: 4000 }
  );
  expect(mockShowToast).not.toHaveBeenCalledWith(
    'Downloaded Bike Routes to your Data Catalog.',
    expect.anything(),
    expect.anything()
  );
});

// An endpoint's add downloads nothing: the finished job's dataset says it is
// one, a photo of map tiles.
test('an endpoint is said to be added, not downloaded', async () => {
  const answer = apiFetch.getMockImplementation() as (path: string) => Promise<unknown>;
  apiFetch.mockImplementation((path: string) => {
    if (path.includes('/api/discovery/jobs/')) {
      return Promise.resolve(
        job({
          status: 'completed',
          datasetId: 'imported.xphoto',
          dataset: {
            title: 'County aerial photo',
            format: 'collection',
            collection: { kind: 'rasters', tiles: { size: 256, zoom: 19, minZoom: 8, maxZoom: 20 } },
          },
        })
      );
    }
    return answer(path);
  });
  await downloadBikeRoutes();

  await waitFor(
    () =>
      expect(mockShowToast).toHaveBeenCalledWith(
        'Added County aerial photo to your Data Catalog.',
        'success',
        { action: expect.objectContaining({ label: 'View details' }) }
      ),
    { timeout: 4000 }
  );
});

// What a loaded CI runner did to the first case: the row landed after
// Testing Library's default wait. Its own time limit, since it spends a
// second more than the others on purpose.
test('a row from a search that answers late downloads and toasts too', async () => {
  answerSearchesLate(apiFetch);
  await downloadBikeRoutes();

  await waitFor(
    () =>
      expect(mockShowToast).toHaveBeenCalledWith(
        'Downloaded Bike Routes to your Data Catalog.',
        'success',
        { action: expect.objectContaining({ label: 'View details' }) }
      ),
    { timeout: 4000 }
  );
}, 10000);
