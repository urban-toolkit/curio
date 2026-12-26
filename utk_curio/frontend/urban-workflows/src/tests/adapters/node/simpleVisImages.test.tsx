/**
 * Simple View's image modes (#276).
 *
 * The reported bug was that the CV Gallery never received its upstream output,
 * and the chosen fix was to let Simple View display images from any frame and
 * retire that node. The case that could not work before is the first one here:
 * a GeoDataFrame of image URLs. `getMode` read `input.data.image_id`, a
 * DataFrame column map, so a GeoDataFrame - whose columns live under
 * `features[i].properties` - always fell through to a table.
 *
 * `behaviors.test.tsx` covers the same hook but asserts only that
 * `contentComponent` is defined, which is also true of the empty state. These
 * assert what actually rendered.
 */
import React from 'react';
import { render, screen, act, fireEvent } from '@testing-library/react';
import { useSimpleVisBehavior, resolveImageColumnChoice, ALL_IMAGE_COLUMNS } from '../../../adapters/node/simpleVisBehavior';
import nodeSettings from '../../../contracts/nodeSettings.json';
import { writeNodeSettings } from '../../../utils/nodeSettingsWriters';

const mockUpdateDataNode = jest.fn();

jest.mock('reactflow', () => ({ useEdges: () => [{ source: 'up', target: 'sv-1' }] }));
jest.mock('../../../providers/ProvenanceProvider', () => ({
  useProvenanceContext: () => ({ nodeExecProv: jest.fn() }),
}));
jest.mock('../../../providers/FlowProvider', () => ({
  useFlowContext: () => ({ workflowNameRef: { current: 'wf' }, updateDataNode: mockUpdateDataNode }),
}));
jest.mock('../../../providers/ToastProvider', () => ({
  useToastContext: () => ({ showToast: jest.fn() }),
}));
jest.mock('../../../services/api', () => ({ fetchData: jest.fn() }));
jest.mock('../../../utils/backendUrl', () => ({ backendUrl: () => 'http://backend.test' }));
jest.mock('../../../utils/authApi', () => ({ getToken: () => 'tok-123' }));

const nodeState = { setOutput: jest.fn() } as any;

function Harness({ data }: { data: any }) {
  const { contentComponent } = useSimpleVisBehavior(data, nodeState);
  return <>{contentComponent}</>;
}

function nodeData(input: any, extra: any = {}) {
  return {
    nodeId: 'sv-1',
    input,
    outputCallback: jest.fn(),
    interactionsCallback: jest.fn(),
    ...extra,
  };
}

/** A GeoDataFrame the way the sandbox serialises one: a FeatureCollection. */
function geoFrame(properties: Record<string, unknown>[]) {
  return {
    dataType: 'geodataframe',
    data: {
      type: 'FeatureCollection',
      features: properties.map((props) => ({
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [0, 0] },
        properties: props,
      })),
    },
  };
}

const longBase64 = 'iVBORw0KGgo' + 'A'.repeat(80);

describe('Simple View image modes', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    // jsdom ships neither; the overlay column takes the authenticated path,
    // which ImageCardGrid.test.tsx covers in detail.
    (global as any).fetch = jest
      .fn()
      .mockResolvedValue({ ok: true, blob: () => Promise.resolve(new Blob()) });
    (global as any).URL.createObjectURL = jest.fn(() => 'blob:stub');
    (global as any).URL.revokeObjectURL = jest.fn();
  });

  it('renders a GeoDataFrame of image URLs as images, not a table', async () => {
    const input = geoFrame([
      { image_url: 'https://example.test/a?size=640', image_id: 'CAoSL1', vegetation: 31.2 },
      { image_url: 'https://example.test/b?size=640', image_id: 'CAoSL2', vegetation: 12.7 },
    ]);
    await act(async () => {
      render(<Harness data={nodeData(input)} />);
    });
    expect(screen.getAllByRole('img')).toHaveLength(2);
    expect(screen.getByText('image_id: CAoSL1')).toBeInTheDocument();
  });

  it('renders a DataFrame of image URLs as images', async () => {
    const input = {
      dataType: 'dataframe',
      data: {
        image_url: { 0: 'https://example.test/a?size=640', 1: 'https://example.test/b?size=640' },
        label: { 0: 'leafy', 1: 'paved' },
      },
    };
    await act(async () => {
      render(<Harness data={nodeData(input)} />);
    });
    expect(screen.getAllByRole('img')).toHaveLength(2);
  });

  it('still renders the base64 image_content contract image.json ships', async () => {
    const input = {
      dataType: 'dataframe',
      data: { image_id: { 0: 0, 1: 1 }, image_content: { 0: longBase64, 1: longBase64 } },
    };
    await act(async () => {
      render(<Harness data={nodeData(input)} />);
    });
    const imgs = screen.getAllByRole('img');
    expect(imgs).toHaveLength(2);
    expect(imgs[0]).toHaveAttribute('src', `data:image/png;base64,${longBase64}`);
  });

  it('flattens a row whose image cell holds a list', async () => {
    // The numpy-array-cell shape parseOutput emits: one row, two pictures.
    const input = {
      dataType: 'dataframe',
      data: { image_id: { 0: [0, 1] }, image_content: { 0: [longBase64, longBase64] } },
    };
    await act(async () => {
      render(<Harness data={nodeData(input)} />);
    });
    expect(screen.getAllByRole('img')).toHaveLength(2);
  });

  it('leaves a frame with no image column as a table', async () => {
    const input = geoFrame([{ name: 'Lincoln Park', shape_area: 4849 }]);
    await act(async () => {
      render(<Harness data={nodeData(input)} />);
    });
    expect(screen.queryAllByRole('img')).toHaveLength(0);
    expect(screen.getByRole('table')).toBeInTheDocument();
  });

  it('shows source and overlay side by side, with a picker to narrow', async () => {
    const input = geoFrame([
      {
        image_url: 'https://example.test/a?size=640',
        overlay_url: '/api/datasets/data.curio.mapillary-sample/media/a.jpg',
        image_id: 'CAoSL1',
      },
    ]);
    await act(async () => {
      render(<Harness data={nodeData(input)} />);
    });
    // Two image columns, so both are drawn and the picker appears.
    const picker = screen.getByLabelText('Image column') as HTMLSelectElement;
    expect(picker.value).toBe(ALL_IMAGE_COLUMNS);
    expect(Array.from(picker.options).map((o) => o.value))
      .toEqual([ALL_IMAGE_COLUMNS, 'image_url', 'overlay_url']);
  });

  it('draws only the pinned column when the node carries a choice', async () => {
    const input = geoFrame([
      {
        image_url: 'https://example.test/a?size=640',
        overlay_url: 'https://example.test/a-overlay.png',
        image_id: 'CAoSL1',
      },
    ]);
    await act(async () => {
      render(<Harness data={nodeData(input, { simpleVis: { imageColumn: 'overlay_url' } })} />);
    });
    const imgs = screen.getAllByRole('img');
    expect(imgs).toHaveLength(1);
    expect(imgs[0]).toHaveAttribute('src', 'https://example.test/a-overlay.png');
  });

  it('falls back to every column when the pinned one is not in this frame', async () => {
    const input = geoFrame([{ image_url: 'https://example.test/a?size=640' }]);
    await act(async () => {
      render(<Harness data={nodeData(input, { simpleVis: { imageColumn: 'overlay_url' } })} />);
    });
    expect(screen.getAllByRole('img')).toHaveLength(1);
  });

  it('hides the picker when there is only one image column', async () => {
    const input = geoFrame([{ image_url: 'https://example.test/a?size=640' }]);
    await act(async () => {
      render(<Harness data={nodeData(input)} />);
    });
    expect(screen.queryByLabelText('Image column')).not.toBeInTheDocument();
  });
});

describe('Simple View with nothing to show', () => {
  it('renders the empty state, not an empty text payload', async () => {
    // A freshly dropped node carries `input: ''`. Rendering that as text put a
    // bare `""` in the box instead of the message saying what to wire in
    // (#224), which the empty-nodes-say-why walkthrough caught.
    await act(async () => {
      render(<Harness data={nodeData('')} />);
    });
    expect(document.querySelector('[data-curio-node-empty]')).toBeInTheDocument();
    expect(screen.queryByText('""')).not.toBeInTheDocument();
  });
});

describe('the image column, picked in the node or by an agent', () => {
  /** One row whose photo and overlay are both images. */
  const photoAndOverlay = () =>
    geoFrame([
      {
        image_url: 'https://example.test/a?size=640',
        overlay_url: 'https://example.test/a-overlay.png',
        image_id: 'CAoSL1',
      },
    ]);

  beforeEach(() => {
    jest.clearAllMocks();
    (global as any).fetch = jest
      .fn()
      .mockResolvedValue({ ok: true, blob: () => Promise.resolve(new Blob()) });
    (global as any).URL.createObjectURL = jest.fn(() => 'blob:stub');
    (global as any).URL.revokeObjectURL = jest.fn();
  });

  it('picking all clears the setting, so the node shows every image column as one that never picked a column', async () => {
    await act(async () => {
      render(<Harness data={nodeData(photoAndOverlay(), { simpleVis: { imageColumn: 'overlay_url' } })} />);
    });
    const picker = screen.getByLabelText('Image column') as HTMLSelectElement;
    // The select words every column as the shared contract does, which the
    // card of an agent's change reads too.
    expect(picker.options[0].value).toBe(ALL_IMAGE_COLUMNS);
    expect(picker.options[0].textContent).toBe(nodeSettings.simpleVis.all);
    fireEvent.change(picker, { target: { value: ALL_IMAGE_COLUMNS } });
    expect(mockUpdateDataNode).toHaveBeenCalledTimes(1);
    const [nodeId, saved] = mockUpdateDataNode.mock.calls[0];
    expect(nodeId).toBe('sv-1');
    expect(saved.simpleVis?.imageColumn).toBeUndefined();
  });

  /** A collection's photo: its small view, and the photo at full size. */
  const collectionPhoto = (more: Record<string, unknown> = {}) =>
    geoFrame([{
      thumbnail: 'https://example.test/a-small.jpg', image_url: 'https://example.test/a.jpg', name: 'a', ...more,
    }]);
  const shown = () => screen.getAllByRole('img').map((img) => img.getAttribute('src'));
  const offered = () =>
    Array.from((screen.getByLabelText('Image column') as HTMLSelectElement).options).map((option) => option.value);

  it('a gallery with nothing picked shows each photo once, from its thumbnail, with no picker', async () => {
    await act(async () => {
      render(<Harness data={nodeData(collectionPhoto())} />);
    });
    expect(shown()).toEqual(['https://example.test/a-small.jpg']);
    expect(screen.queryByLabelText('Image column')).not.toBeInTheDocument();
  });

  it('with nothing picked, the picker offers the columns the cards show', async () => {
    await act(async () => {
      render(<Harness data={nodeData(collectionPhoto({ overlay_url: 'https://example.test/a-overlay.png' }))} />);
    });
    expect(shown()).toEqual(['https://example.test/a-small.jpg', 'https://example.test/a-overlay.png']);
    expect(offered()).toEqual([ALL_IMAGE_COLUMNS, 'thumbnail', 'overlay_url']);
  });

  it('image_url picked beside a thumbnail shows the full photos, and the picker names it and undoes it', async () => {
    await act(async () => {
      render(<Harness data={nodeData(collectionPhoto(), { simpleVis: { imageColumn: 'image_url' } })} />);
    });
    expect(shown()).toEqual(['https://example.test/a.jpg']);
    const picker = screen.getByLabelText('Image column') as HTMLSelectElement;
    expect(picker.value).toBe('image_url');
    expect(offered()).toEqual([ALL_IMAGE_COLUMNS, 'image_url', 'thumbnail']);
    fireEvent.change(picker, { target: { value: ALL_IMAGE_COLUMNS } });
    expect(mockUpdateDataNode.mock.calls[0][1].simpleVis?.imageColumn).toBeUndefined();
  });

  it('a picked column of another name shows when it holds images, and the picker offers each that does', async () => {
    const input = collectionPhoto({ street_view: 'https://example.test/a-street.png', page: 'https://example.test/a' });
    await act(async () => {
      render(<Harness data={nodeData(input, { simpleVis: { imageColumn: 'street_view' } })} />);
    });
    expect(shown()).toEqual(['https://example.test/a-street.png']);
    expect(offered()).toEqual([ALL_IMAGE_COLUMNS, 'image_url', 'thumbnail', 'street_view']);
  });

  it('a picked column that holds no image falls back to the default, and the picker still names it to undo', async () => {
    await act(async () => {
      render(<Harness data={nodeData(collectionPhoto(), { simpleVis: { imageColumn: 'name' } })} />);
    });
    expect(shown()).toEqual(['https://example.test/a-small.jpg']);
    const picker = screen.getByLabelText('Image column') as HTMLSelectElement;
    expect(picker.value).toBe('name');
    expect(offered()).toEqual([ALL_IMAGE_COLUMNS, 'image_url', 'thumbnail', 'name']);
  });

  it('a saved all from an older dataflow still shows every image column', async () => {
    await act(async () => {
      render(<Harness data={nodeData(photoAndOverlay(), { simpleVis: { imageColumn: 'all' } })} />);
    });
    expect(screen.getAllByRole('img')).toHaveLength(2);
  });

  it("an agent's applied change picks a column as the picker does, and every column clears it", async () => {
    await act(async () => {
      render(<Harness data={nodeData(photoAndOverlay())} />);
    });
    const fallback = jest.fn();
    const flow = { nodes: () => [{ id: 'sv-1', data: {} }], updateDataNode: fallback };
    act(() => writeNodeSettings(flow, 'sv-1', { simpleVis: { imageColumn: 'overlay_url' } }));
    expect(mockUpdateDataNode).toHaveBeenLastCalledWith(
      'sv-1',
      expect.objectContaining({ simpleVis: { imageColumn: 'overlay_url' } }),
    );
    act(() => writeNodeSettings(flow, 'sv-1', { simpleVis: {} }));
    expect(mockUpdateDataNode).toHaveBeenCalledTimes(2);
    expect(mockUpdateDataNode.mock.calls[1][1].simpleVis?.imageColumn).toBeUndefined();
    // The node's own picker took both; nothing went around it.
    expect(fallback).not.toHaveBeenCalled();
  });
});

describe('resolveImageColumnChoice', () => {
  it('defaults to all, and reads the persisted choice', () => {
    expect(resolveImageColumnChoice(undefined)).toBe(ALL_IMAGE_COLUMNS);
    expect(resolveImageColumnChoice({ simpleVis: { imageColumn: '  ' } })).toBe(ALL_IMAGE_COLUMNS);
    expect(resolveImageColumnChoice({ simpleVis: { imageColumn: 'overlay_url' } })).toBe('overlay_url');
  });
});
