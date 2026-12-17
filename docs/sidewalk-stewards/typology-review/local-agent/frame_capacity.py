"""Bound the size of a fresh protocol frame from saved Tile2Net coverage."""

import argparse
from itertools import product
import json
from pathlib import Path

import pandas as pd


OFFSETS = tuple(product(range(-1, 2), repeat=2))


def footprint(x, y):
    return {(x + dx, y + dy) for dx, dy in OFFSETS}


def assess(coverage, review):
    """Upper-bound disjoint 3×3 windows after excluding previously seen context."""
    if coverage['tile_id'].duplicated().any() or not coverage['zoom'].eq(19).all():
        raise ValueError('Coverage must contain unique z19 tiles.')
    rows = coverage.loc[coverage.coverage_fraction.ge(.98) & coverage.vectorized_context]
    eligible = set(zip(rows.tile_x, rows.tile_y))
    cases = review['packet']['cases']
    exposed = set()
    for case in cases:
        x, y = map(int, case['tileId'].removeprefix('19/').replace('/', '_').split('_'))
        exposed.update(footprint(x, y))

    centers = set()
    used_tiles = set()
    for x, y in eligible:
        tiles = footprint(x, y)
        if tiles <= eligible and tiles.isdisjoint(exposed):
            centers.add((x, y))
            used_tiles.update(tiles)

    # Centers in any one 3×3 cell have overlapping footprints. The tightest
    # of the nine offset grids gives an upper bound, without claiming a packing.
    cell_bounds = [len({((x - dx) // 3, (y - dy) // 3) for x, y in centers})
                   for dx, dy in product(range(3), repeat=2)]
    return {
        'kind': 'sidewalk-typology-frame-capacity',
        'packet': review['packet']['packet'],
        'baselineRunId': review['expectedRunId'],
        'coverageTiles': len(coverage),
        'eligibleSourceTiles': len(eligible),
        'excludedDevelopmentCases': [case['id'] for case in cases],
        'freshCenters': len(centers),
        'freshWindowUpperBound': min(len(used_tiles) // len(OFFSETS), *cell_bounds),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('coverage', type=Path, help='The coverage parquet from the frozen Tile2Net run.')
    parser.add_argument('review', type=Path, help='Typology Studio review configuration JSON.')
    parser.add_argument('provenance', type=Path, help='Provenance JSON from the same Tile2Net run.')
    args = parser.parse_args()
    review = json.loads(args.review.read_text())
    provenance = json.loads(args.provenance.read_text())
    if review['expectedRunId'] != provenance['run_id']:
        parser.error('The coverage run must match the review baseline.')
    coverage = pd.read_parquet(args.coverage, columns=[
        'tile_id', 'tile_x', 'tile_y', 'zoom', 'coverage_fraction', 'vectorized_context',
    ])
    print(json.dumps(assess(coverage, review), indent=2))


if __name__ == '__main__':
    main()
