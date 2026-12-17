type Corner = [number, number];

const tilesAtZoom = 2 ** 19;

function longitudeLatitude([column, row]: Corner): Corner {
  return [column / tilesAtZoom * 360 - 180,
    Math.atan(Math.sinh(Math.PI * (1 - 2 * row / tilesAtZoom))) * 180 / Math.PI];
}

export function imageryTileAt([longitude, latitude]: Corner): string | undefined {
  if (!Number.isFinite(longitude) || !Number.isFinite(latitude)
      || longitude < -180 || longitude >= 180 || Math.abs(latitude) > 85.05112878) return;
  const column = Math.floor((longitude + 180) / 360 * tilesAtZoom);
  const row = Math.floor((1 - Math.asinh(Math.tan(latitude * Math.PI / 180)) / Math.PI) * tilesAtZoom / 2);
  if (row >= 0 && row < tilesAtZoom) return `${column}_${row}`;
}

export function imageryTileCenter(tileId: string): Corner {
  const [x, y] = tileId.split('_').map(Number);
  return longitudeLatitude([x + .5, y + .5]);
}

export function focusedTileOutline(tileId: string): Corner[] {
  const [x, y] = tileId.split('_').map(Number);
  return ([[x, y], [x + 1, y], [x + 1, y + 1], [x, y + 1]] as Corner[]).map(longitudeLatitude);
}

/** Share edges between tiles and draw contiguous edges as one line. */
export function imageryTileGrid(tileIds: Iterable<string>): Corner[][] {
  const horizontal = new Map<number, Set<number>>();
  const vertical = new Map<number, Set<number>>();
  function mark(lines: Map<number, Set<number>>, fixed: number, start: number) {
    const segments = lines.get(fixed) ?? new Set<number>();
    segments.add(start);
    lines.set(fixed, segments);
  }
  for (const tileId of tileIds) {
    const [x, y] = tileId.split('_').map(Number);
    mark(horizontal, y, x);
    mark(horizontal, y + 1, x);
    mark(vertical, x, y);
    mark(vertical, x + 1, y);
  }
  function merge(lines: Map<number, Set<number>>, corner: (fixed: number, along: number) => Corner) {
    const features: Corner[][] = [];
    for (const [fixed, segments] of lines) {
      const sorted = [...segments].sort((a, b) => a - b);
      let start = sorted[0];
      let end = start + 1;
      for (const segment of sorted.slice(1)) {
        if (segment !== end) {
          features.push([corner(fixed, start), corner(fixed, end)].map(longitudeLatitude));
          start = segment;
        }
        end = segment + 1;
      }
      features.push([corner(fixed, start), corner(fixed, end)].map(longitudeLatitude));
    }
    return features;
  }
  return [...merge(horizontal, (y, x) => [x, y]), ...merge(vertical, (x, y) => [x, y])];
}
