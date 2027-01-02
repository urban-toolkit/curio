"""Pure-Python structural checks for the 9 curated example workflows.

Catches drift in [docs/examples/0X-*.json] without running the browser,
complementing the full Playwright e2e in test_workflows.py.
"""

import ast
import json
import os
import re
import glob

import pytest

from .utils import REPO_ROOT
from .workflow_spec import parse_workflow


EXAMPLES_DIR = os.path.join(REPO_ROOT, "docs", "examples")


def _example_json_paths() -> list[str]:
    return sorted(glob.glob(os.path.join(EXAMPLES_DIR, "[0-9][0-9]-*.json")))


# (basename, expected_nodes, expected_edges, min_type_counts, requires_interaction_edge)
EXAMPLE_INVARIANTS = [
    ("01-vega-lite-chained-transforms.json", 6, 5,
     {"curio.builtin/data-loading": 1, "curio.builtin/python-computation": 3, "curio.builtin/vis-vega": 2}, False),
    ("02-vega-lite-spatial-density.json", 8, 6,
     {"curio.builtin/data-pool": 1, "curio.builtin/vis-vega": 2}, False),
    ("03-vega-lite-linked-temporal-charts.json", 4, 3,
     {"curio.builtin/vis-vega": 2}, False),
    ("04-vega-lite-multi-flow-dashboard.json", 21, 23,
     {"curio.builtin/python-computation": 3, "curio.builtin/vis-vega": 2}, False),
    ("05-vega-lite-multi-view-drilldown.json", 27, 22,
     {"curio.builtin/data-loading": 5, "curio.builtin/vis-vega": 2}, False),
    # The sun's steps once, and a Measure Shade in each scenario, which a
    # Vega-Lite Bars chart and a Python node that takes the sunlight change read
    # (no Compare Scenarios node). Each scenario's map draws the city from the
    # pool or its Map Editor node, and the roads from its Measure Shade. Its Map
    # Editor node feeds a map of the buildings and is linked to it.
    ("06-back-bay-road-sunlight.json", 14, 23,
     {"curio.builtin/autk-grammar": 6, "curio.builtin/data-pool": 1,
      "curio.shade/sun-steps": 1, "curio.shade/measure-shade": 3,
      "curio.builtin/python-computation": 1, "curio.builtin/edit-features": 1,
      "curio.vega-lite/bars": 1}, True),
    # The same two nodes of the Shade package over the Loop's layers, and a map
    # linked to a histogram.
    ("07-autark-gpu-shader.json", 5, 6,
     {"curio.builtin/autk-grammar": 3, "curio.shade/sun-steps": 1,
      "curio.shade/measure-shade": 1}, True),
    ("08-autark-spatial-join-regression.json", 6, 6,
     {"curio.builtin/autk-grammar": 4, "curio.builtin/js-computation": 1}, True),
    # Three loads, the Weather package's index and its zonal mean, then the views.
    ("09-heterogeneous-data-linked-views.json", 8, 9,
     {"curio.builtin/data-loading": 3, "curio.weather/utci-compute": 1,
      "curio.weather/utci-zonal": 1, "curio.builtin/autk-grammar": 1,
      "curio.builtin/vis-vega": 2}, True),
    ("10-street-vision-cv-analysis.json", 12, 12,
     {
         "curio.builtin/data-loading": 2,
         "model.curio.ddrnet23-slim/image-segmentation": 2,
         "curio.builtin/vis-simple": 2,
         "curio.builtin/spatial-join": 2,
         "curio.builtin/vis-vega": 3,
     }, False),
    ("11-autark-pbf-loading.json", 3, 3,
     {"curio.builtin/autk-grammar": 3}, True),
    ("12-vega-lite-geodataframe-maps.json", 5, 4,
     {"curio.builtin/data-loading": 1, "curio.builtin/python-computation": 1,
      "curio.builtin/vis-vega": 3}, False),
    ("13-vega-lite-geometry-columns.json", 14, 13,
     {"curio.builtin/data-loading": 1, "curio.builtin/python-computation": 6,
      "curio.builtin/vis-vega": 7}, False),
    ("14-vega-lite-crs-and-geometry-types.json", 15, 14,
     {"curio.builtin/data-loading": 1, "curio.builtin/python-computation": 7,
      "curio.builtin/vis-vega": 7}, False),
    ("15-vega-lite-spec-forms-and-catalogs.json", 12, 10,
     {"curio.builtin/data-loading": 3, "curio.builtin/spatial-join": 1,
      "curio.builtin/vis-vega": 8}, False),
    ("16-simple-view-tables-and-images.json", 4, 2,
     {"curio.builtin/data-loading": 2, "curio.builtin/vis-simple": 2}, False),
    ("17-autark-geodataframe-maps.json", 15, 15,
     {"curio.builtin/data-loading": 1, "curio.builtin/python-computation": 4,
      "curio.builtin/autk-grammar": 5, "curio.builtin/vis-vega": 5}, True),
    ("18-storage-orthorectified-imagery.json", 6, 5,
     {"curio.builtin/data-loading": 1, "curio.builtin/python-computation": 2,
      "curio.media/mosaic-map": 1, "curio.builtin/vis-vega": 1,
      "curio.builtin/vis-simple": 1}, False),
    ("19-storage-video-frames.json", 3, 2,
     {"curio.builtin/data-loading": 1, "curio.builtin/vis-simple": 1,
      "curio.builtin/vis-vega": 1}, False),
    ("20-storage-folder-of-csv-files.json", 5, 4,
     {"curio.builtin/data-loading": 2, "curio.builtin/python-computation": 1,
      "curio.builtin/vis-vega": 2}, False),
    ("21-storage-photos-and-videos.json", 5, 4,
     {"curio.builtin/data-loading": 1, "curio.media/video-frames": 1,
      "curio.builtin/vis-simple": 2, "curio.builtin/vis-vega": 1}, False),
    ("22-storage-audio-recordings.json", 4, 3,
     {"curio.builtin/data-loading": 1, "curio.media/split-audio": 1,
      "curio.builtin/vis-simple": 1, "curio.builtin/vis-vega": 1}, False),
    ("23-storage-folder-of-different-files.json", 4, 3,
     {"curio.builtin/data-loading": 2, "curio.builtin/python-computation": 1,
      "curio.builtin/vis-vega": 1}, False),
    # Rasterize Buildings returns one raster, so no node picks it out (#819).
    # It and the Raster Calculator are Rasterization's (curio.rasterization@1).
    ("24-scout-shadow-model-chicago-loop.json", 7, 7,
     {"curio.builtin/data-loading": 1, "curio.rasterization/rasterize-buildings": 1,
      "model.scout.deep-umbra/accumulated-shadow": 1,
      "curio.rasterization/raster-calculator": 1, "curio.builtin/autk-grammar": 3}, False),
    # #576: one Spatial Join per operation, plus two over a point on an edge.
    ("25-spatial-join-operations.json", 25, 28,
     {"curio.builtin/data-loading": 6, "curio.builtin/python-computation": 1,
      "curio.builtin/spatial-join": 9, "curio.builtin/vis-vega": 7,
      "curio.builtin/vis-simple": 2}, False),
    # #819: one node fed by several others in every kind that takes several
    # inputs, one input a tuple from another Python node.
    ("26-several-inputs.json", 10, 14,
     {"curio.builtin/data-loading": 3, "curio.builtin/python-computation": 3,
      "curio.builtin/js-computation": 1,
      "curio.builtin/vis-vega": 1, "curio.builtin/autk-grammar": 1,
      "curio.builtin/data-pool": 1}, False),
    # PyTorch on the GPU: the Python Computation nodes run torch.
    ("27-pytorch-shape-classifier.json", 5, 4,
     {"curio.builtin/data-loading": 2, "curio.builtin/python-computation": 1,
      "curio.builtin/vis-simple": 1, "curio.builtin/vis-vega": 1}, False),
    ("28-pytorch-training-on-the-gpu.json", 4, 3,
     {"curio.builtin/data-loading": 1, "curio.builtin/python-computation": 1,
      "curio.builtin/vis-simple": 1, "curio.builtin/vis-vega": 1}, False),
    ("29-pytorch-street-photos.json", 4, 3,
     {"curio.builtin/data-loading": 1, "curio.builtin/python-computation": 1,
      "curio.builtin/vis-simple": 1, "curio.builtin/vis-vega": 1}, False),
    ("30-pytorch-sidewalk-clusters.json", 6, 5,
     {"curio.builtin/data-loading": 1, "curio.builtin/python-computation": 3,
      "curio.builtin/vis-vega": 1, "curio.builtin/autk-grammar": 1}, False),
    # SAM 3's Track Objects along the SideSeeing walk; Simple View's player
    # is linked to the swimlane and to the map by interaction edges.
    ("31-sideseeing-objects-along-a-walk.json", 8, 9,
     {"curio.builtin/data-loading": 2, "model.curio.sam3/track-objects": 1,
      "curio.builtin/vis-simple": 1, "curio.builtin/python-computation": 2,
      "curio.builtin/vis-vega": 1, "curio.builtin/autk-grammar": 1}, True),
    # A SAGE bucket read in place, with a dashboard: the Settings node's
    # widgets reach every node, its camera picking the collections the Records
    # and Snapshots loaders read, and no tile reads a selection.
    ("32-sage-idot-rail-crossings.json", 30, 56,
     {"curio.builtin/data-loading": 4, "curio.builtin/python-computation": 18,
      "curio.builtin/spatial-join": 1, "curio.builtin/vis-vega": 5,
      "curio.builtin/vis-simple": 1, "curio.builtin/autk-grammar": 1}, False),
    # SideSeeing: a walk's frames found in by SAM 3 and placed on it, and the
    # walk cut into blocks at the corners it passes, the blocks' player linked
    # to the map by time.
    ("33-sideseeing-frames-segments-blocks.json", 16, 19,
     {"curio.builtin/data-loading": 3, "curio.builtin/python-computation": 4,
      "curio.media/video-frames": 1, "model.curio.sam3/segment-images": 1,
      "curio.media/split-video": 1, "curio.builtin/autk-grammar": 2,
      "curio.builtin/vis-simple": 2, "curio.builtin/vis-vega": 2}, True),
    # An Autark heatmap of park access: its data node hands it to a map, which
    # draws it by its table's name, and to a Python step, with no interaction.
    ("34-autark-park-access-heatmap.json", 3, 2,
     {"curio.builtin/autk-grammar": 2, "curio.builtin/python-computation": 1}, False),
    # An Autark render pass: the loader's streets and buildings, in the meters
    # of their UTM zone, feed a node whose pass writes each street's share of
    # sky, which a map after it draws.
    ("35-autark-sky-seen-from-the-street.json", 3, 2,
     {"curio.builtin/autk-grammar": 3}, False),
    # Green share and summer heat in Niterói: its data node hands its layers
    # and a GeoTIFF to a map and to a Python step, whose cells a Vega-Lite
    # scatter plots, with no interaction.
    ("36-autark-green-share-summer-heat.json", 4, 3,
     {"curio.builtin/autk-grammar": 2, "curio.builtin/python-computation": 1,
      "curio.builtin/vis-vega": 1}, False),
    # Park area within reach and summer heat in Niterói: its data node hands
    # its layers, a GeoTIFF, a GeoJSON of parks and a heatmap summing their
    # area to a map and to a Python step, whose cells a Vega-Lite scatter
    # plots, with no interaction.
    ("37-autark-park-area-summer-heat.json", 4, 3,
     {"curio.builtin/autk-grammar": 2, "curio.builtin/python-computation": 1,
      "curio.builtin/vis-vega": 1}, False),
    # Back Bay or the Loop at the solstice: each area's loader, in a workspace of
    # its own, its Sun Steps and its Measure Shade, and one Autark node that
    # draws both areas in four views.
    ("38-autark-solstice-sun-two-cities.json", 7, 8,
     {"curio.builtin/autk-grammar": 3, "curio.shade/sun-steps": 2,
      "curio.shade/measure-shade": 2}, False),
    # Sidewalk problems in the Loop: a Python step cuts Project Sidewalk's
    # labels to the Loop, and an Autark data node bins them, as its input, into
    # a heatmap it hands to a map and to a Python step, with no interaction.
    ("39-autark-sidewalk-problems-heatmap.json", 5, 4,
     {"curio.builtin/data-loading": 1, "curio.builtin/python-computation": 2,
      "curio.builtin/autk-grammar": 2}, False),
    # The Loop's tallest buildings: a Python step keeps the buildings at its
    # slider's minimum height and feeds a Vega-Lite chart and an Autark map,
    # linked by one interaction edge on the buildings' id.
    ("40-loop-tallest-buildings-linked-views.json", 3, 3,
     {"curio.builtin/python-computation": 1, "curio.builtin/vis-vega": 1,
      "curio.builtin/autk-grammar": 1}, True),
    # The South Loop's sidewalks: an aerial photo's row feeds a map whose tiles
    # people select, Tile2Net draws the sidewalk network of those selected, and
    # its layers go to a map of what the model sees, four Python analyses, a
    # chart, two maps over the photo and a Data Export. The last map's plot is
    # linked to it inside the node's document, with no interaction edge.
    ("41-tile2net-south-loop-sidewalks.json", 13, 17,
     {"curio.builtin/data-loading": 1, "curio.builtin/autk-grammar": 5,
      "model.curio.tile2net/extract-sidewalks": 1, "curio.builtin/python-computation": 4,
      "curio.builtin/vis-vega": 1, "curio.builtin/data-export": 1}, False),
    # A review of the West Loop's sidewalks: Tile2Net's network and the screen
    # of its tiles go through three Python steps to a Map Editor, a map over
    # the photo and a plot of the tiles; the Map Editor and the plot are each
    # linked to the map, and the mended network goes to a Data Export.
    ("42-west-loop-sidewalk-review.json", 11, 16,
     {"curio.builtin/data-loading": 1, "model.curio.tile2net/extract-sidewalks": 1,
      "model.curio.tile2net/screen-tiles": 1, "curio.builtin/python-computation": 4,
      "curio.builtin/edit-features": 1, "curio.builtin/autk-grammar": 2,
      "curio.builtin/data-export": 1}, True),
    # The neural view field: the city loaded and shaped, the views loaded and
    # learned, and three questions, each a part under a note: what a building's
    # windows see, what one place sees, and where such a view can be had, which a
    # render pass then checks. Seven interaction edges link the plots of the
    # views, the places found, and the Map Editor of the area to its map.
    ("43-view-field-lower-manhattan.json", 34, 46,
     {"curio.builtin/note": 5, "curio.openstreetmap/openstreetmap-buildings": 1,
      "curio.builtin/data-loading": 1, "curio.view-field/train-view-field": 1,
      "curio.view-field/estimate-views": 2, "curio.view-field/find-views": 1,
      "curio.builtin/python-computation": 8, "curio.builtin/autk-grammar": 11,
      "curio.builtin/edit-features": 1, "curio.builtin/vis-vega": 3}, True),
    # A tower drawn in a Map Editor, the windows around it, and an impact pass
    # that looks out of each with it and without it, to a map and a linked chart.
    ("44-views-a-tower-takes.json", 13, 16,
     {"curio.builtin/note": 1, "curio.openstreetmap/openstreetmap-buildings": 1,
      "curio.builtin/python-computation": 4, "curio.builtin/autk-grammar": 5,
      "curio.builtin/edit-features": 1, "curio.builtin/vis-vega": 1}, True),
    # Where to build in Manhattan: a dataset of what is where, the streets' sky, a CSV
    # of one's own and OpenStreetMap's buildings go through eleven Python steps, which
    # score the neighborhoods, then the buildings of one, and set up what two towers
    # are measured by, each a Stack Blocks and an impact pass in a scenario. Seven maps
    # and tables, two of what each tower changes and four charts show it, and nine
    # links light one place in several views.
    ("46-manhattan-new-towers.json", 35, 59,
     {"curio.builtin/note": 1, "curio.openstreetmap/openstreetmap-buildings": 1,
      "curio.builtin/data-loading": 3, "curio.builtin/python-computation": 11,
      "curio.builtin/edit-features": 1, "curio.building-proposals/stack-blocks": 2,
      "curio.builtin/autk-grammar": 12, "curio.builtin/vis-vega": 4}, True),
    # The shade of seven towers on Central Park, in three scenarios: Measure
    # Shade once in each, two of them after a Map Editor with a map of its own and
    # one after Stack Blocks too, then for the walls and roofs and for each month,
    # and Shade Casters. Ten Python steps load, compare and weigh, and four maps,
    # three charts and a Simple View show it. Each Map Editor is linked to the map
    # it edits on, and a chart to the map of who casts the shade.
    ("47-central-park-tower-shadows.json", 35, 75,
     {"curio.builtin/note": 1, "curio.openstreetmap/openstreetmap-buildings": 1,
      "curio.builtin/python-computation": 10, "curio.builtin/edit-features": 3,
      "curio.building-proposals/stack-blocks": 1, "curio.shade/sun-steps": 2,
      "curio.shade/measure-shade": 5, "curio.shade/shade-casters": 1,
      "curio.builtin/autk-grammar": 7, "curio.builtin/vis-vega": 3,
      "curio.builtin/vis-simple": 1}, True),
    # Urban Pulse on two cities, a scenario each: its photos and its known
    # places loaded, Activity Grids and Find Pulses, the pulses named, a Map
    # Editor of the regions, one grid for the map, and the map. Similar Pulses
    # reads both, and three charts are linked to each other and to the maps.
    ("48-urban-pulse-city-rhythms.json", 23, 35,
     {"curio.builtin/data-loading": 4, "curio.activity-pulses/activity-grids": 2,
      "curio.activity-pulses/find-pulses": 2, "curio.activity-pulses/similar-pulses": 1,
      "curio.builtin/python-computation": 6, "curio.builtin/edit-features": 2,
      "curio.builtin/autk-grammar": 2, "curio.builtin/vis-vega": 3, "curio.builtin/note": 1}, True),
    # 160 runs of a weather model: what to load, the runs, and the region with its
    # Map Editor, its map, and its edge with the lens's sheet; what there is to
    # choose from, the settings and the time; for each of two maps its scheme and
    # two Ensemble Maps; their differences and the three maps; Ensemble Over Time,
    # a step for each of its three tables, and five charts. The Map Editor is
    # linked to its map.
    ("49-x-weather-heavy-rain.json", 28, 63,
     {"curio.builtin/note": 1, "curio.builtin/data-loading": 2, "curio.builtin/python-computation": 10,
      "curio.builtin/edit-features": 1, "curio.ensembles/ensemble-map": 4, "curio.ensembles/ensemble-over-time": 1,
      "curio.rasterization/raster-calculator": 2, "curio.builtin/autk-grammar": 2, "curio.builtin/vis-vega": 5}, True),
    # New York's taxi trips by their two ends: what to load, the menus' lists, two
    # nodes that say which trips and which place, the Map Editor of the queries
    # with its map, and a package's node that matches them; five Python steps count
    # them for five charts and two nodes of two maps, and an export writes them.
    # Five interaction edges link the Map Editor to its map, and two charts to both
    # maps of a node.
    ("51-taxivis-new-york-trips.json", 22, 33,
     {"curio.builtin/note": 1, "curio.builtin/data-loading": 2, "curio.builtin/python-computation": 8,
      "curio.builtin/edit-features": 1, "curio.trips/match-trips": 1, "curio.builtin/autk-grammar": 3,
      "curio.builtin/vis-vega": 5, "curio.builtin/data-export": 1}, True),
    # The lots of Downtown Brooklyn, year by year: a package's node links those
    # that cover the same ground, and nine Python steps work out what eight
    # charts and three maps draw. Seven interaction edges link the views: each
    # map and its chart, the lots' views, and the two charts to filter by.
    ("52-downtown-brooklyn-lots.json", 23, 33,
     {"curio.builtin/data-loading": 2, "curio.parcel-history/link-lots": 1,
      "curio.builtin/python-computation": 9, "curio.builtin/vis-vega": 8,
      "curio.builtin/autk-grammar": 3}, True),
    # Lunchtime sun, a case for each kind of place under a note: one Sun Steps and
    # the buildings go to six Shade nodes, five maps draw what they give, and
    # three charts are each linked to a map.
    ("54-lunchtime-sun.json", 30, 52,
     {"curio.builtin/note": 6, "curio.openstreetmap/openstreetmap-buildings": 1,
      "curio.builtin/data-loading": 3, "curio.shade/sun-steps": 1,
      "curio.builtin/python-computation": 5, "curio.shade/measure-shade": 5,
      "curio.shade/shade-casters": 1, "curio.builtin/autk-grammar": 5,
      "curio.builtin/vis-vega": 3}, True),
]


#: Examples whose flows meet in one node, and how many nodes take several data
#: inputs. Each such node reads its inputs in circle order (``in``, ``in_1``,
#: ...), so its edges must name every circle from the first, once each: a gap or
#: a repeat changes which input the node's ``[!! input_N !!]`` chips read.
FAN_IN_NODES = {
    "04-vega-lite-multi-flow-dashboard.json": 3,
    # Each scenario's Measure Shade (the city, the sun's steps) and its map (the
    # city, the measured roads), the Bars chart and the Sunlight change node.
    "06-back-bay-road-sunlight.json": 8,
    # Its Measure Shade: the city, and the sun's steps.
    "07-autark-gpu-shader.json": 1,
    "08-autark-spatial-join-regression.json": 1,
    "09-heterogeneous-data-linked-views.json": 2,
    # #576: a Spatial Join takes input_0 on "in" and input_1 on "in_1".
    "10-street-vision-cv-analysis.json": 2,
    "15-vega-lite-spec-forms-and-catalogs.json": 1,
    "20-storage-folder-of-csv-files.json": 1,
    "23-storage-folder-of-different-files.json": 1,
    "24-scout-shadow-model-chicago-loop.json": 1,
    "25-spatial-join-operations.json": 9,
    # #819: two Python nodes (one with three inputs), JS Computation,
    # Vega-Lite, Autark and Data Pool.
    "26-several-inputs.json": 6,
    # The network: the pictures on "in", its weights on "in_1".
    "27-pytorch-shape-classifier.json": 1,
    # Walk track: the walk on "in", the listing of its gps.csv on "in_1".
    "31-sideseeing-objects-along-a-walk.json": 1,
    # Settings and the month's records meet in Records of the day; Settings
    # and the day's records, snapshots and zones meet in the analysis nodes,
    # the Spatial Join, the occupancy chart and the map.
    "32-sage-idot-rail-crossings.json": 15,
    # The GPS fixes, the placed frames, the map, the cuts, Split Video's blocks
    # and the blocks' shares.
    "33-sideseeing-frames-segments-blocks.json": 6,
    # Each area's Measure Shade (the city, the sun's steps), and the node that
    # draws both areas.
    "38-autark-solstice-sun-two-cities.json": 3,
    # What the model sees over the photo, the comparison with OpenStreetMap's
    # lines and its map, and the network with its walk and its labels.
    "41-tile2net-south-loop-sidewalks.json": 4,
    # The screen of the photo and its sidewalks, the Map Editor of the network
    # and the tiles, and the map of what it holds, the photo and the areas.
    "42-west-loop-sidewalk-review.json": 3,
    # The city's shapes, of its layers and its buildings; the field and the
    # city's buildings with the windows, with one place, and with the ground to
    # search; the places found and the city, for the pass and two maps; the
    # facades; and the views held out with those found.
    "43-view-field-lower-manhattan.json": 9,
    # The city's shapes; the city as loaded and as drawn; the pass, of the
    # windows and of the two cities; and the map of the windows.
    "44-views-a-tower-takes.json": 4,
    # The buildings with the ground; what is measured in each neighborhood and each
    # building, their scores with the weights, and their maps; the density and its map;
    # the buildings of the neighborhood picked, and those around the landmark; the
    # cameras, what each tower takes, and the changes of both.
    "46-manhattan-new-towers.json": 15,
    # Each Shade node (the buildings, the sun's steps, its place) and each map
    # (the ground, the city, what was measured, the study area); the buildings that
    # stand on the area, the measure to show with that of the buildings, the study
    # area's shade and what changes there, their table, and the months and the
    # score with their weights.
    "47-central-park-tower-shadows.json": 19,
    # In each city the pulses and the places that name them, the activity and
    # the time chosen, and the map of both; Similar Pulses, and the rows of the
    # beats at the time chosen.
    "48-urban-pulse-city-rhythms.json": 8,
    # Each map's two Ensemble Maps, which take the runs, the settings, the scheme
    # and the time; the two differences and the maps; Ensemble Over Time, the three
    # steps that take its tables out, and the five charts.
    "49-x-weather-heavy-rain.json": 16,
    # The menus' lists (the trips, the places); which trips and which place, each
    # with those lists; the match of both; the counts by place, the ends and the
    # small maps with what is asked about, and the two maps that outline it.
    "51-taxivis-new-york-trips.json": 9,
    # The three nodes in view, of what the settings choose and of the lots of
    # one block, the filter and the lots to plot.
    "52-downtown-brooklyn-lots.json": 5,
    # Each Shade node takes the buildings, the sun's steps and its place, and each
    # map the ground around the park, what was measured and what stands around it;
    # the buildings, the streets and the benches kept near the park or in it, and
    # the chart of the buildings that shade it.
    "54-lunchtime-sun.json": 15,
}

#: The numbers kept for ports of papers on their way (docs/PORTING.md), which
#: land in any order. A port that lands takes its own out of here.
KEPT_FOR_PORTS = set(range(45, 54)) - {46, 47, 48, 49, 51, 52}


def test_examples_present():
    """Every NN-*.json under docs/examples/ is sequentially numbered, with no
    gap but the numbers kept for ports on their way, none of which is there."""
    paths = _example_json_paths()
    basenames = [os.path.basename(p) for p in paths]
    assert len(paths) >= 9, (
        f"Expected at least 9 example JSONs, found {len(paths)}: {basenames}"
    )
    prefixes = sorted(int(b[:2]) for b in basenames)
    assert prefixes == [n for n in range(1, len(prefixes) + len(KEPT_FOR_PORTS) + 1) if n not in KEPT_FOR_PORTS], (
        f"Example prefixes have gaps or duplicates, or one kept for a port has landed: {prefixes}"
    )


def test_no_dashboard_tile_covers_another():
    """The tiles a shipped dataflow pins lie beside each other, and none is under
    the least size, since the page opens such a tile at its own default, over
    its neighbors."""
    with open(os.path.join(REPO_ROOT, "utk_curio", "frontend", "urban-workflows", "src", "constants.ts"), encoding="utf-8") as fh:
        constants = fh.read()
    least = [int(re.search(rf"export const {name} = (\d+);", constants).group(1)) for name in ("MIN_NODE_WIDTH", "MIN_NODE_HEIGHT")]
    dashboards = 0
    for path in sorted(glob.glob(os.path.join(EXAMPLES_DIR, "*.json")) + glob.glob(os.path.join(EXAMPLES_DIR, "dataflows", "*.json"))):
        with open(path, encoding="utf-8") as fh:
            nodes = (json.load(fh).get("dataflow") or {}).get("nodes") or []
        place = ("dashboardX", "dashboardY", "dashboardWidth", "dashboardHeight")
        tiles = {node["id"]: [node[key] for key in place] for node in nodes if node.get("dashboardPinned") and all(key in node for key in place)}
        dashboards += bool(tiles)
        name = os.path.basename(path)
        small = [tile for tile, (_, _, width, height) in tiles.items() if width < least[0] or height < least[1]]
        assert not small, f"{name}: tiles under {least[0]} by {least[1]}: {small}"
        covered = [(one, other) for one, (x, y, width, height) in tiles.items() for other, (left, top, wide, high) in tiles.items()
                   if one < other and x < left + wide and left < x + width and y < top + high and top < y + height]
        assert not covered, f"{name}: tiles that cover each other: {covered}"
    assert dashboards >= 6, f"only {dashboards} shipped dataflows place their tiles"


def test_each_example_has_markdown_walkthrough():
    """Every XX-slug.json has a sibling XX-slug.md."""
    for json_path in _example_json_paths():
        md_path = json_path[:-5] + ".md"
        assert os.path.isfile(md_path), (
            f"Example {os.path.basename(json_path)} is missing its sibling "
            f"markdown walkthrough: {md_path}"
        )


def test_each_example_referenced_in_readme():
    """Every example's markdown link appears in docs/README.md's table."""
    readme_path = os.path.join(REPO_ROOT, "docs", "README.md")
    with open(readme_path, "r", encoding="utf-8") as f:
        readme = f.read()
    for json_path in _example_json_paths():
        slug = os.path.basename(json_path)[:-5]  # 01-vega-lite-...
        ref = f"examples/{slug}.md"
        assert ref in readme, (
            f"docs/README.md does not reference {ref!r} — the examples table "
            f"is out of sync with the JSONs in docs/examples/"
        )


def test_each_example_has_valid_dataflow_structure():
    """Every example parses into a WorkflowSpec with >0 nodes and unique IDs.

    Edges are not required: single-node autk-grammar examples (06-08, 11)
    are self-contained and have zero edges by design.
    """
    for json_path in _example_json_paths():
        spec = parse_workflow(json_path)
        basename = os.path.basename(json_path)
        assert spec.nodes_count > 0, f"{basename} has zero nodes"
        ids = [n.id for n in spec.nodes]
        assert len(ids) == len(set(ids)), (
            f"{basename} has duplicate node IDs: "
            f"{[i for i in ids if ids.count(i) > 1]}"
        )


@pytest.mark.parametrize(
    "basename,expected_nodes,expected_edges,min_type_counts,requires_interaction",
    EXAMPLE_INVARIANTS,
    ids=[inv[0] for inv in EXAMPLE_INVARIANTS],
)
def test_example_documented_invariants(
    basename, expected_nodes, expected_edges, min_type_counts, requires_interaction,
):
    """Each example must keep the structural invariants documented in
    docs/README.md and the per-example walkthrough (node count / edge count /
    presence of marquee node types like AUTK_GRAMMAR, DATA_POOL, VIS_VEGA).
    Where flows meet in one node, ``test_example_flows_meet_on_input_circles``
    checks the circles they arrive on."""
    path = os.path.join(EXAMPLES_DIR, basename)
    with open(path, "r", encoding="utf-8") as f:
        wf = json.load(f)
    nodes = wf["dataflow"]["nodes"]
    edges = wf["dataflow"]["edges"]

    assert len(nodes) == expected_nodes, (
        f"{basename}: expected {expected_nodes} nodes, got {len(nodes)}"
    )
    assert len(edges) == expected_edges, (
        f"{basename}: expected {expected_edges} edges, got {len(edges)}"
    )

    counts: dict[str, int] = {}
    for n in nodes:
        counts[n["type"]] = counts.get(n["type"], 0) + 1
    for node_type, min_count in min_type_counts.items():
        actual = counts.get(node_type, 0)
        assert actual >= min_count, (
            f"{basename}: expected >={min_count} {node_type} node(s), "
            f"got {actual}. Type histogram: {counts}"
        )

    if requires_interaction:
        interaction_count = sum(
            1 for e in edges if e.get("type") == "Interaction"
        )
        assert interaction_count >= 1, (
            f"{basename}: expected >=1 Interaction edge for cross-view "
            f"brushing, got 0. Edge types: "
            f"{sorted({e.get('type') or 'data' for e in edges})}"
        )


def _definitions(basename: str, node_id: str) -> dict[str, str]:
    """The top-level functions and classes of one node's code, as AST dumps by name."""
    with open(os.path.join(EXAMPLES_DIR, basename), encoding="utf-8") as handle:
        nodes = json.load(handle)["dataflow"]["nodes"]
    code = next(node["content"] for node in nodes if node["id"] == node_id)
    return {
        statement.name: ast.dump(statement)
        for statement in ast.parse(code).body
        if isinstance(statement, (ast.FunctionDef, ast.ClassDef))
    }


def test_examples_27_and_28_draw_one_kind_of_picture_for_one_network():
    """Example 28 trains example 27's network on pictures drawn as 27 draws
    them, and ``scripts/build_example_shape_classifier.py`` trains the weights 27
    ships with 27's own ``draw`` and ``TinyCNN``: one drawing and one network."""
    pictures_27 = _definitions("27-pytorch-shape-classifier.json", "shape-pictures")
    pictures_28 = _definitions("28-pytorch-training-on-the-gpu.json", "training-pictures")
    network_27 = _definitions("27-pytorch-shape-classifier.json", "shape-classifier")
    network_28 = _definitions("28-pytorch-training-on-the-gpu.json", "training-run")
    assert pictures_27["draw"] == pictures_28["draw"]
    assert pictures_27["as_data_uri"] == pictures_28["as_data_uri"]
    assert network_27["TinyCNN"] == network_28["TinyCNN"]
    assert network_27["pixels"] == network_28["pixels"]


def test_example_27s_weights_are_the_arrays_its_network_takes():
    """``docs/examples/data/shape-cnn.npz`` holds float32 arrays named as the
    network's ``state_dict`` names them, in its layers' shapes, and nothing
    ``np.load`` needs a pickle for."""
    import numpy as np

    weights = np.load(os.path.join(EXAMPLES_DIR, "data", "shape-cnn.npz"), allow_pickle=False)
    assert {name: weights[name].shape for name in weights.files} == {
        "features.0.weight": (16, 3, 3, 3), "features.0.bias": (16,),
        "features.2.weight": (32, 16, 3, 3), "features.2.bias": (32,),
        "features.4.weight": (32, 32, 3, 3), "features.4.bias": (32,),
        "features.6.weight": (32, 32, 3, 3), "features.6.bias": (32,),
        "classify.weight": (3, 32), "classify.bias": (3,),
    }
    assert {weights[name].dtype for name in weights.files} == {np.dtype("float32")}


#: The examples whose two views link directly (owner, 2026-10-21): one
#: interaction edge joins the two views, and no Data Pool sits between them.
DIRECT_LINKS = {
    "07-autark-gpu-shader.json": ("sh-plot", "sh-map"),
    "08-autark-spatial-join-regression.json": ("niteroi-plot", "niteroi-map"),
    "09-heterogeneous-data-linked-views.json": (
        "3334485c-50ad-4adf-9574-45f8a9704860",
        "6c4aa6a8-45eb-480e-bb3d-3fd54d13325b",
    ),
    "40-loop-tallest-buildings-linked-views.json": ("height-chart", "building-map"),
}


@pytest.mark.parametrize("basename", sorted(DIRECT_LINKS), ids=sorted(DIRECT_LINKS))
def test_two_views_link_directly_with_no_pool(basename):
    """An interaction edge carries selections, never data, so these examples
    link their two views with one edge between them, and feed both from the
    node that computes their rows."""
    with open(os.path.join(EXAMPLES_DIR, basename), "r", encoding="utf-8") as f:
        dataflow = json.load(f)["dataflow"]
    pools = [n["id"] for n in dataflow["nodes"] if n["type"].split("@")[0] == "curio.builtin/data-pool"]
    assert pools == [], f"{basename}: a Data Pool sits between its views: {pools}"
    links = [
        {e["source"], e["target"]} for e in dataflow["edges"] if e.get("type") == "Interaction"
    ]
    assert links == [set(DIRECT_LINKS[basename])], (
        f"{basename}: expected one interaction edge between {DIRECT_LINKS[basename]}, got {links}"
    )
    feeders = {
        view: {e["source"] for e in dataflow["edges"] if e.get("type") != "Interaction" and e["target"] == view}
        for view in DIRECT_LINKS[basename]
    }
    assert len(set.union(*feeders.values())) == 1 and all(len(f) == 1 for f in feeders.values()), (
        f"{basename}: both views are fed by one node, got {feeders}"
    )


def _circle_index(handle) -> int:
    if handle == "in":
        return 0
    match = re.fullmatch(r"in_(\d+)", str(handle))
    return int(match.group(1)) if match else -1


@pytest.mark.parametrize("basename,expected_fan_in", FAN_IN_NODES.items(), ids=list(FAN_IN_NODES))
def test_example_flows_meet_on_input_circles(basename, expected_fan_in):
    """Each node that takes several data edges takes them on its circles
    ``in``, ``in_1``, ... ``in_<k-1>``, one edge per circle, with no gap: the
    same order the canvas draws and the chips ``[!! input_N !!]`` read."""
    with open(os.path.join(EXAMPLES_DIR, basename), "r", encoding="utf-8") as f:
        wf = json.load(f)
    types = {n["id"]: n["type"] for n in wf["dataflow"]["nodes"]}
    handles: dict[str, list] = {}
    for e in wf["dataflow"]["edges"]:
        if e.get("type") == "Interaction":
            continue
        handles.setdefault(e["target"], []).append(e.get("targetHandle"))
    fan_in = {target: hs for target, hs in handles.items() if len(hs) > 1}

    assert len(fan_in) == expected_fan_in, (
        f"{basename}: expected {expected_fan_in} node(s) taking several inputs, "
        f"got {len(fan_in)}: { {t: (types.get(t), hs) for t, hs in fan_in.items()} }"
    )
    for target, hs in fan_in.items():
        circles = ["in"] + [f"in_{k}" for k in range(1, len(hs))]
        assert sorted(hs, key=_circle_index) == circles, (
            f"{basename}: node {target} ({types.get(target)}) takes its inputs on "
            f"{hs}, not once each on {circles}"
        )


#: Example 06's comparisons: the Bars chart of the scenarios' mean sunlight, a
#: Vega-Lite node, and the Python node that takes each road's sunlight change,
#: which read the scenarios' shadow studies, their Measure Shade nodes. Both keep
#: the ids of the Compare nodes they replaced.
WHATIF_CHART = "whatif-compare-chart"
WHATIF_CHANGE = "whatif-compare-difference"
WHATIF_STUDIES = ["whatif-baseline-compute", "whatif-modified-compute", "whatif-towers-compute"]
WHATIF_SUN = "whatif-sun"
VEGA_LITE_PACKAGE = os.path.join(REPO_ROOT, "packages", "curio.vega-lite@1")
SHADE_PACKAGE = os.path.join(REPO_ROOT, "packages", "curio.shade@1")
#: The hours examples 06, 07 and 38 count: 13 of the June solstice, from 7 AM by
#: the clock of the city, every 15 minutes.
SUN_HOURS = {"period": "June solstice", "hours": "By the clock", "start": "07:00", "length": 13, "step": 15}


#: A widget placed as a value in a document, outside quotes: not JSON until a run fills it.
_REFERENCE_VALUE = re.compile(r'(?<!")\[!! [^\]]*? !!\](?!")')


def _shade_template(template_id: str) -> tuple[dict, str]:
    """A template of the Shade package, and its source."""
    with open(os.path.join(SHADE_PACKAGE, "manifest.json"), "r", encoding="utf-8") as f:
        (template,) = [t for t in json.load(f)["templates"] if t["id"] == template_id]
    with open(os.path.join(SHADE_PACKAGE, template["source"]), "r", encoding="utf-8") as f:
        return template, f.read()


def _set_values(node: dict) -> dict:
    return {w["name"]: w.get("value", w["default"]) for w in node["metadata"]["widgets"]}


def _assert_lists_the_suns_steps(node: dict):
    """*node* is the package's Sun Steps, its code and its widgets the package's
    own, set to the hours the examples count."""
    template, source = _shade_template("sun-steps")
    assert (node["type"], node["content"]) == ("curio.shade/sun-steps", source)
    assert [{k: v for k, v in w.items() if k != "value"} for w in node["metadata"]["widgets"]] == template["widgets"]
    assert {name: _set_values(node)[name] for name in SUN_HOURS} == SUN_HOURS


def _measures_each_road(node: dict, drops: list) -> dict:
    """The one pass of *node*, the package's Measure Shade over a city that comes
    in on its first circle: the package's document, its buildings and its roads
    each named by their layer's tag, and *drops* what it does not hand on."""
    template, source = _shade_template("measure-shade")
    assert node["type"] == "curio.shade/measure-shade"
    head, _drops = source.split('  "data": [\n')
    for told, layer in (('"[!! input_0 !!]"', "table_osm_buildings"), ('"[!! input_2 !!]"', "table_osm_roads")):
        assert head.count(told) == 1
        head = head.replace(told, f'"[!! input_0:{layer} !!]"')
    assert node["content"].startswith(head + '  "data": [\n'), node["content"]
    written = _REFERENCE_VALUE.sub(lambda m: json.dumps(m.group(0)), node["content"])
    assert [(d["type"], d["dataRef"], d["after"]) for d in json.loads(written)["data"]] == [
        ("drop", ref, "compute") for ref in drops
    ]
    values = _set_values(node)
    assert (values["measure_on"], values["by"], values["measures"]) == ("along", "period", ["sun_minutes"]), values
    assert [{k: v for k, v in w.items() if k != "value"} for w in node["metadata"]["widgets"]] == template["widgets"]
    return values


def _assert_the_clock_comes_with_the_city(node: dict, zone: str):
    """*node*, the loader, loads one more source after the extract: a point that
    names the city's time zone. The first one sets the extent of the rest."""
    extract, place = json.loads(node["content"])["data"]
    assert (extract["type"], place["type"], place["outputTableName"]) == ("osm", "geojson", "place")
    (point,) = place["geojsonObject"]["features"]
    assert (point["geometry"]["type"], point["properties"]) == ("Point", {"time_zone": zone})


def test_example_06_is_three_scenarios_over_one_context():
    """Example 06 is a scenario study (#662). Baseline, Twice as tall and Two
    towers removed share the loader, the pool and the sun's steps as shared
    context. Each node of Twice as tall is a copy that names its Baseline twin
    and holds the same code, and the one value that differs is the shadow
    study's ``height_factor`` widget, 1 against 2, which its document scales the
    buildings' heights by. A shadow study is the Shade package's Measure Shade,
    which hands on the roads alone, each with its minutes. Two towers removed
    is an Edit Features node that removes two towers, 200 Clarendon and
    Raffles, by their ``building_id``, and the map of the buildings it feeds
    and edits on, linked to it by an interaction edge, before copies of
    Baseline's two nodes with factor 1.

    Outside them, no Compare Scenarios node is left. A Vega-Lite node, the
    Bars chart, charts the three shadow studies' mean sunlight, its circles in
    the order of the boxes; a Python node takes Twice as tall's sunlight minus
    Baseline's from their shadow studies, matching the roads by shape as
    Compare's Difference did; and an Autark map after it draws the change."""
    path = os.path.join(EXAMPLES_DIR, "06-back-bay-road-sunlight.json")
    with open(path, "r", encoding="utf-8") as f:
        flow = json.load(f)["dataflow"]
    nodes = {n["id"]: n for n in flow["nodes"]}
    baseline, twice, towers = flow["scenarios"]
    assert (baseline["name"], twice["name"], towers["name"]) == ("Baseline", "Twice as tall", "Two towers removed")
    assert not any(s.get("collapsed") for s in (baseline, twice, towers)), (
        "the shipped scenarios open expanded, so every node shows on the canvas"
    )
    outside = set(nodes) - set(baseline["nodes"]) - set(twice["nodes"]) - set(towers["nodes"])
    assert outside == {
        "whatif-data", "whatif-pool", WHATIF_SUN, WHATIF_CHART, WHATIF_CHANGE, "whatif-difference-map",
    }
    assert all(s["context"] == ["whatif-data", "whatif-pool", WHATIF_SUN] for s in (baseline, twice, towers))
    assert len(baseline["nodes"]) == len(twice["nodes"]) == 2
    for original, copy in zip(baseline["nodes"], twice["nodes"]):
        assert nodes[copy]["metadata"].get("copiedFrom") == [original], copy
        assert nodes[copy]["content"] == nodes[original]["content"], (
            f"{copy} holds other code than its twin {original}"
        )
    # Two towers removed: its Edit Features node and the map of its buildings,
    # then copies of Baseline's two.
    edit, buildings, *copies = towers["nodes"]
    assert copies == ["whatif-towers-compute", "whatif-towers-map"]
    for original, copy in zip(baseline["nodes"], copies):
        assert nodes[copy]["metadata"].get("copiedFrom") == [original], copy
        assert nodes[copy]["content"] == nodes[original]["content"], (
            f"{copy} holds other code than its twin {original}"
        )
    assert nodes[edit]["type"] == "curio.builtin/edit-features"
    # Its edits are in its code, the node's only state, and in no metadata key.
    assert "editFeatures" not in nodes[edit]["metadata"], nodes[edit]["metadata"]
    assert '{"op": "remove", "ids": [29623484, 29628154]},' in nodes[edit]["content"]
    assert '], key="building_id", layer="table_osm_buildings")' in nodes[edit]["content"]
    feeds = sorted(
        (edge["source"], edge["target"]) for edge in flow["edges"]
        if edit in (edge["source"], edge["target"]) and edge.get("type") != "Interaction"
    )
    assert feeds == [("whatif-pool", edit), (edit, buildings), (edit, "whatif-towers-compute"), (edit, "whatif-towers-map")], (
        "Two towers removed reads the pool, the context the others read, through its Edit Features node, "
        "which feeds the shadow study, the map of its roads and the map of its buildings"
    )
    # The map it feeds is the one it edits on: the dataflow's one interaction
    # edge joins the two, from dot to dot, for selections both ways. The map
    # picks on the buildings by their building_id, and nothing reads it.
    links = [(e["source"], e["target"], e.get("sourceHandle"), e.get("targetHandle"))
             for e in flow["edges"] if e.get("type") == "Interaction"]
    assert links == [(edit, buildings, "in/out", "in/out")], links
    assert nodes[buildings]["type"] == "curio.builtin/autk-grammar"
    # As large as the scenario's other map.
    assert [nodes[n].get(k) for n in (buildings, "whatif-towers-map") for k in ("width", "height")] == [759, 640] * 2
    (layer,) = json.loads(nodes[buildings]["content"])["map"]["layerRefs"]
    assert (layer["dataRef"], layer.get("isPick"), layer.get("selectFields")) == (
        "table_osm_buildings", True, ["building_id"],
    ), layer
    assert not [e for e in flow["edges"] if e["source"] == buildings], "a node reads the buildings map"

    # No Compare Scenarios node is left; the packages the dataflow declares are
    # the Shade package, whose nodes measure the sunlight, and the Vega-Lite
    # package, whose Bars the chart is.
    assert not [n["id"] for n in flow["nodes"] if n["type"].split("@")[0] == "curio.builtin/compare-scenarios"]
    assert flow["packages"] == ["curio.shade@1", "curio.vega-lite@1"]
    # The loader brings the city's clock, and one Sun Steps lists the sun over it
    # for every scenario.
    _assert_the_clock_comes_with_the_city(nodes["whatif-data"], "America/New_York")
    _assert_lists_the_suns_steps(nodes[WHATIF_SUN])

    def feeds_of(node_id):
        into = [(_circle_index(e.get("targetHandle")), e["source"]) for e in flow["edges"]
                if e["target"] == node_id and e.get("type") != "Interaction"]
        return [source for _circle, source in sorted(into)]

    assert feeds_of(WHATIF_SUN) == ["whatif-data"]
    # Each scenario's shadow study measures the sun along every road of the city
    # it is handed, the pool's or the Map Editor node's, and hands on the roads
    # alone: a chart reads one table per circle. Its map draws them over the
    # same city.
    box_of = {node_id: box["id"] for box in (baseline, twice, towers) for node_id in box["nodes"]}
    factors = []
    for study, drawn, city in zip(WHATIF_STUDIES, ("whatif-baseline-map", "whatif-modified-map", "whatif-towers-map"),
                                  ("whatif-pool", "whatif-pool", edit)):
        values = _measures_each_road(nodes[study], ["input_0", "input_1"])
        factors.append(values["height_factor"])
        assert feeds_of(study) == [city, WHATIF_SUN], study
        assert feeds_of(drawn) == [city, study], drawn
        layers = json.loads(nodes[drawn]["content"])["map"]["layerRefs"]
        assert [layer["dataRef"] for layer in layers] == [
            "table_osm_surface", "table_osm_parks", "table_osm_water", "table_osm_buildings", "shade"]
        assert (layers[-1]["getFnv"], layers[-1]["isPick"], layers[-1]["title"]) == ("sun_minutes", True, "Sunlight (minutes)")
    assert factors == [1, 2, 1]
    # The chart: the Vega-Lite package's Bars, its spec its template's own, its
    # widgets set as the Compare node's bar drew it: each scenario's mean
    # sunlight, the Y axis titled as Compare titled it. Its circles take the
    # three shadow studies in the order of the boxes, and it stores no label of
    # its own: each bar takes its name and color from its input's box.
    with open(os.path.join(VEGA_LITE_PACKAGE, "manifest.json"), "r", encoding="utf-8") as f:
        (template,) = [t for t in json.load(f)["templates"] if t["id"] == "bars"]
    with open(os.path.join(VEGA_LITE_PACKAGE, template["source"]), "r", encoding="utf-8") as f:
        starter = f.read()
    chart = nodes[WHATIF_CHART]
    assert (chart["type"], chart["title"]) == ("curio.vega-lite/bars", "Mean sunlight")
    assert chart["content"] == starter
    assert set(chart["metadata"]) == {"keywords", "widgets"}, chart["metadata"]
    widgets = chart["metadata"]["widgets"]
    assert [{k: v for k, v in w.items() if k != "value"} for w in widgets] == template["widgets"]
    assert {w["name"]: w.get("value", w["default"]) for w in widgets} == {
        "y": "sun_minutes", "combine": "mean", "y_title": "mean of sunlight",
    }
    into_chart = sorted(
        (_circle_index(e.get("targetHandle")), e["source"]) for e in flow["edges"] if e["target"] == WHATIF_CHART
    )
    assert into_chart == list(enumerate(WHATIF_STUDIES)), into_chart
    assert [box_of[source] for _circle, source in into_chart] == [box["id"] for box in flow["scenarios"]]
    # The change: a Python node over Baseline's shadow study and Twice as
    # tall's, in that order, each one table of the roads. It draws no map
    # of its own: an Autark map after it colors each road by its sunlight
    # change, on a diverging scale centered on no change, under the grammar's
    # title.
    change = nodes[WHATIF_CHANGE]
    assert (change["type"], change["title"]) == ("curio.builtin/python-computation", "Sunlight change")
    assert {e.get("targetHandle"): e["source"] for e in flow["edges"] if e["target"] == WHATIF_CHANGE} == {
        "in": WHATIF_STUDIES[0], "in_1": WHATIF_STUDIES[1],
    }
    assert "before = input_0\n" in change["content"]
    assert "after = input_1\n" in change["content"]
    into_map = [(e["source"], e.get("sourceHandle"), e.get("targetHandle"))
                for e in flow["edges"] if e["target"] == "whatif-difference-map"]
    assert into_map == [(WHATIF_CHANGE, "out", "in")]
    difference_map = nodes["whatif-difference-map"]
    assert difference_map["type"] == "curio.builtin/autk-grammar"
    assert json.loads(difference_map["content"]) == {"map": {"layerRefs": [{
        "dataRef": "[!! input_0 !!]",
        "getFnv": "sun_minutes",
        "getFnvType": "quantitative",
        "colorMapInterpolator": "interpolateRdYlBu",
        "colorMapRange": [-360, 360],
        "title": "Sunlight change (minutes)",
    }]}}


#: Autark's diverging schemes whose middle is a color, pale yellow, rather than
#: white or gray: a road that does not change stays visible on the map.
DIVERGING_WITH_A_COLORED_MIDDLE = {"interpolateRdYlBu", "interpolateRdYlGn", "interpolateSpectral"}


def test_example_06_maps_the_sunlight_change_on_a_diverging_scale_centered_on_no_change():
    """Example 06's map after its Sunlight change node colors each road's
    sunlight change on a diverging scheme whose middle color stays visible, over a range
    symmetric about 0: a road that does not change takes the middle color, a
    loss one side and a gain the other, each the same color for the same
    minutes. The roads are a vector layer, which autk-grammar colors from the
    range's low to its high and for which it reads no ``colorMapCenter``, so
    the symmetric range alone centers the scale. Valid for the grammar."""
    from utk_curio.backend.app.agents.domain import document_validation

    path = os.path.join(EXAMPLES_DIR, "06-back-bay-road-sunlight.json")
    with open(path, "r", encoding="utf-8") as f:
        nodes = {n["id"]: n for n in json.load(f)["dataflow"]["nodes"]}
    content = nodes["whatif-difference-map"]["content"]
    (layer,) = json.loads(content)["map"]["layerRefs"]
    assert layer["getFnv"] == "sun_minutes" and layer["getFnvType"] == "quantitative", layer
    assert layer.get("colorMapInterpolator") in DIVERGING_WITH_A_COLORED_MIDDLE, layer
    low, high = layer.get("colorMapRange") or (None, None)
    assert low is not None and low == -high < 0, layer
    assert "colorMapCenter" not in layer, f"a roads layer ignores colorMapCenter: {layer}"
    named = content.replace("[!! input_0 !!]", "input_0")
    assert document_validation.validate(
        "curio.builtin/autk-grammar", named,
    ) == {"status": document_validation.STATUS_VALID}


def test_example_07_measures_the_sun_along_the_loops_roads():
    """Example 07's headline functionality is the Shade package on a city that
    comes in on one circle: Sun Steps lists the sun over the place the loader's
    clock names, and Measure Shade measures every road's minutes of sun and hands
    them on beside the layers the map draws. The histogram counts the same
    minutes."""
    path = os.path.join(EXAMPLES_DIR, "07-autark-gpu-shader.json")
    with open(path, "r", encoding="utf-8") as f:
        flow = json.load(f)["dataflow"]
    nodes = {n["id"]: n for n in flow["nodes"]}
    assert flow["packages"] == ["curio.shade@1"]
    _assert_the_clock_comes_with_the_city(nodes["sh-data"], "America/Chicago")
    _assert_lists_the_suns_steps(nodes["sh-sun"])
    values = _measures_each_road(nodes["sh-compute"], ["[!! input_0:table_osm_roads !!]", "[!! input_0:place !!]", "input_1"])
    assert values["height_factor"] == 1
    feeds = [(e["source"], e["target"], e.get("targetHandle") or "in") for e in flow["edges"] if e.get("type") != "Interaction"]
    assert feeds == [
        ("sh-data", "sh-sun", "in"), ("sh-data", "sh-compute", "in"), ("sh-sun", "sh-compute", "in_1"),
        ("sh-compute", "sh-map", "in"), ("sh-compute", "sh-plot", "in"),
    ]
    layers = json.loads(nodes["sh-map"]["content"])["map"]["layerRefs"]
    assert [layer["dataRef"] for layer in layers] == [
        "table_osm_surface", "table_osm_parks", "table_osm_water", "table_osm_buildings", "shade"]
    assert layers[-1]["getFnv"] == "sun_minutes" and layers[-1]["isPick"] is True
    plot = json.loads(nodes["sh-plot"]["content"])["plot"]
    assert (plot["dataRef"], plot["axis"], plot["events"]) == ("shade", ["sun_minutes", "@transform"], ["brushX"])


def test_example_38_measures_two_areas_with_the_same_nodes():
    """Example 38 asks which of two areas gets more sun, so it measures both the
    same way. An area, its clock and its workspace stand in its loading node
    alone: the two Sun Steps and the two Measure Shade differ in nothing but what
    feeds them. One node draws both, each area's map and histogram in its
    workspace, on one color range, with each histogram linked to its own map."""
    path = os.path.join(EXAMPLES_DIR, "38-autark-solstice-sun-two-cities.json")
    with open(path, "r", encoding="utf-8") as f:
        flow = json.load(f)["dataflow"]
    nodes = {n["id"]: n for n in flow["nodes"]}
    assert flow["packages"] == ["curio.shade@1"]
    for area, zone, workspace in (("back-bay", "America/New_York", "boston"), ("loop", "America/Chicago", "chicago")):
        loader = nodes[f"{area}-data"]
        _assert_the_clock_comes_with_the_city(loader, zone)
        assert [source["workspace"] for source in json.loads(loader["content"])["data"]] == [workspace, workspace]
        _assert_lists_the_suns_steps(nodes[f"{area}-sun"])
        values = _measures_each_road(nodes[f"{area}-shade"], ["[!! input_0:table_osm_roads !!]", "[!! input_0:place !!]", "input_1"])
        assert values["height_factor"] == 1
    for step in ("sun", "shade"):
        one, other = ({k: v for k, v in nodes[f"{area}-{step}"].items() if k not in ("id", "x", "y")} for area in ("back-bay", "loop"))
        assert one == other, step
    assert [(e["source"], e["target"], e.get("targetHandle") or "in") for e in flow["edges"]] == [
        ("back-bay-data", "back-bay-sun", "in"), ("back-bay-data", "back-bay-shade", "in"),
        ("back-bay-sun", "back-bay-shade", "in_1"), ("back-bay-shade", "two-cities-sun", "in"),
        ("loop-data", "loop-sun", "in"), ("loop-data", "loop-shade", "in"),
        ("loop-sun", "loop-shade", "in_1"), ("loop-shade", "two-cities-sun", "in_1"),
    ]
    drawn = json.loads(nodes["two-cities-sun"]["content"])
    assert list(drawn) == ["layout", "map", "plot", "links"]
    assert drawn["layout"] == {"type": "grid", "columns": 2, "gap": 8}
    city = ["table_osm_surface", "table_osm_parks", "table_osm_water", "table_osm_buildings", "shade"]
    for view in drawn["map"]:
        assert [layer["dataRef"] for layer in view["layerRefs"]] == city
        roads = view["layerRefs"][-1]
        assert (roads["getFnv"], roads["colorMapRange"], roads["isPick"]) == ("sun_minutes", [0, 780], True)
    for plot in drawn["plot"]:
        assert (plot["dataRef"], plot["axis"], plot["events"]) == ("shade", ["sun_minutes", "@transform"], ["brushX"])
    assert [(view["id"], view["workspace"]) for view in drawn["map"] + drawn["plot"]] == [
        ("back_bay", "boston"), ("loop", "chicago"), ("back_bay_sun", "boston"), ("loop_sun", "chicago"),
    ]
    assert drawn["links"] == [{"source": "back_bay_sun", "target": "back_bay"}, {"source": "loop_sun", "target": "loop"}]


@pytest.mark.parametrize("basename, wanted", [
    ("autark-grammar-wgsl-pass.json", '"doy": 172'),
    ("autark-grammar-wgsl-widget.json", '"height_factor": [!! height_factor !!]'),
    ("autark-grammar-two-workspaces.json", '"outputTableName": "loop_road_sun"'),
])
def test_the_wgsl_test_dataflows_drive_compute_gpgpu(basename, wanted):
    """Three test dataflows run a WGSL shader via the autk-grammar's ``compute``
    block, which examples 07, 06 and 38 held before they took the Shade package's
    nodes. Assert each holds one step with a ``wgslFunction`` and its uniform, or
    the table its second pass writes, so an accidental removal of a GPU step is
    caught, and that each says that it tests the grammar."""
    with open(os.path.join(EXAMPLES_DIR, "dataflows", basename), "r", encoding="utf-8") as f:
        flow = json.load(f)["dataflow"]
    (step,) = [
        n for n in flow["nodes"]
        if n["type"] == "curio.builtin/autk-grammar"
        and "wgslFunction" in n.get("content", "")
    ]
    assert wanted in step["content"], step["content"][:400]
    assert flow["name"].startswith("Autark grammar: ") and "not shade" in flow["description"]


#: The only ``docs/examples/data`` files that legitimately stay put. The OSM
#: extracts are consumed by autk-grammar ``pbfFileUrl`` specs, which take a URL
#: the *browser* fetches from the unauthenticated ``/file/`` route, not a Python
#: path a loader can resolve by dataset id -- and ``.pbf`` is not even a catalog
#: format. The Niteroi raster belongs to the same Autark example. Example 27's
#: network weights are a ``.npz`` its node reads with ``np.load``: neither a
#: catalog format nor a Model Catalog model, whose models run without torch.
#: ImageTest/ is a directory the image fixture globs, and the remaining entries
#: serve only the legacy ``docs/examples/dataflows`` fixtures.
_DATA_DIR_ALLOWLIST = (
    "back_bay.osm.pbf",
    # Central Park south of 79th Street, with what can shade it (example 47).
    "central_park_south.osm.pbf",
    "chicago_loop.osm.pbf",
    "lower_mnt.osm.pbf",
    # The borough, for example 46 and the dataflow that makes its streets.
    "manhattan.osm.pbf",
    "niteroi.osm.pbf",
    # The streets of the SideSeeing walk (datasets/data.sideseeing.west-loop-walk@1).
    "west_loop.osm.pbf",
    "niteroi_lst_verao_2001_2024.tif",
    # Niterói's parks with their areas, a GeoJSON an autk-grammar
    # geojsonFileUrl reads through /file/ as the extracts are read
    # (scripts/build_example_niteroi_parks.py builds it from niteroi.osm.pbf).
    "niteroi_parks.geojson",
    "shape-cnn.npz",
    "ImageTest",
    "access_score.geojson",
    "nyc_zip.geojson",
    "test.data",
    "<your-polygons>.geojson",
)

_DATA_DIR_REF = re.compile(r"docs/examples/data/([A-Za-z0-9_.<>/-]*)")


@pytest.mark.parametrize("basename", [inv[0] for inv in EXAMPLE_INVARIANTS])
def test_examples_read_their_data_from_the_catalog(basename):
    """Every tabular/raster/vector input resolves by dataset id, not by path.

    A literal ``docs/examples/data/x.csv`` in an example node reads a file the
    Data Catalog does not know, and outside a repo checkout only if the pip
    package ships it, which it does only for the files the shipped dataflows
    read. Portability is the whole point of moving these into the Data
    Catalog, and a single un-migrated node is enough to make an example
    machine-specific again.

    The ``.md`` is checked alongside the ``.json`` because a stale prose
    reference is invisible to ``test_example_docs_parity`` -- that only compares
    fenced code blocks, so a walkthrough can happily document a path its node no
    longer uses.
    """
    for path in (
        os.path.join(EXAMPLES_DIR, basename),
        os.path.join(EXAMPLES_DIR, basename[:-5] + ".md"),
    ):
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        stragglers = sorted({
            match.group(1)
            for match in _DATA_DIR_REF.finditer(text)
            if match.group(1) and not match.group(1).startswith(_DATA_DIR_ALLOWLIST)
        })
        assert not stragglers, (
            f"{os.path.basename(path)} still reads {stragglers} by path. Use "
            f'curio_data_path("<id>") against the Data Catalog '
            f"(datasets/), or add the file to _DATA_DIR_ALLOWLIST with a reason "
            f"if it genuinely cannot move."
        )


def test_examples_that_load_catalog_data_declare_it_in_the_spec():
    """A ``curio_load_data``, ``curio_data_path`` or ``curio_load_collection``
    call and a ``dataflow.datasets`` ref go together.

    The call alone is enough to *execute* -- ``resolve_execution_paths`` hardcodes
    ``include_hub=True`` -- so an example missing its ref runs fine and simply
    shows an empty Data palette with nothing marked as in-dataflow. The ref is
    also what ``datasets/seed.py`` reads to decide what to provision, so without
    it the dataset is never copied into the user's store either.

    Each node's code is read as a run writes it (``node_run_code``): a call
    that reads a Data widget, ``curio_load_data([!! data !!])``, loads the id
    the widget holds, or each choice of one an input picks.
    """
    from utk_curio.backend.app.execution.code_references import node_run_code

    for path in _example_json_paths():
        with open(path, encoding="utf-8") as handle:
            spec = json.load(handle)
        dataflow = spec["dataflow"]
        used = set()
        for node in dataflow["nodes"]:
            used.update(
                re.findall(
                    r"""curio_(?:load_data|data_path|load_collection)\(\s*["']([^"']+)["']\s*\)""",
                    node_run_code(node),
                )
            )
        declared = {
            ref.get("datasetId")
            for ref in (dataflow.get("datasets") or [])
        }
        missing = sorted(used - declared)
        assert not missing, (
            f"{os.path.basename(path)} loads {missing} but does not declare "
            f"them in dataflow.datasets; add a ref so the dataset is actually "
            f"added to the dataflow and gets provisioned into the user store"
        )
        # The reverse direction too: a ref nothing reads is dead weight that the
        # seeder would still copy on every boot.
        unused = sorted(declared - used)
        assert not unused, (
            f"{os.path.basename(path)} declares {unused} in dataflow.datasets "
            f"but no node reads them"
        )


def test_declared_dataset_refs_have_the_shape_the_backend_writes():
    """Hand-written refs must match ``mutations.py::_ref_from_item``.

    These are authored by hand rather than produced by an install, so nothing
    else stops them drifting from the six-key folder-ref form the UI writes.
    ``origin`` is ``imported`` because a project install *is* a user-store copy
    rather than a hub row, and ``consumerNodeIds`` stays empty because
    ``base_item`` documents that it must not be used as a count.
    """
    expected_keys = {
        "datasetId",
        "dirName",
        "origin",
        "producerNodeId",
        "consumerNodeIds",
        "installedAt",
    }
    for path in _example_json_paths():
        with open(path, encoding="utf-8") as handle:
            spec = json.load(handle)
        for ref in spec["dataflow"].get("datasets") or []:
            name = os.path.basename(path)
            assert set(ref) == expected_keys, f"{name}: {sorted(ref)}"
            assert ref["dirName"] == f"{ref['datasetId']}@1", f"{name}: {ref}"
            assert ref["origin"] == "imported", f"{name}: {ref['origin']}"
            assert ref["consumerNodeIds"] == [], f"{name}: {ref}"
            assert ref["producerNodeId"] is None, f"{name}: {ref}"
            assert ref["installedAt"], f"{name}: missing installedAt"


#: URL prefixes an example node may legitimately reference. Vega-Lite specs
#: carry their ``$schema`` URL, which the renderer never fetches.
_EXTERNAL_URL_ALLOWLIST = (
    "https://vega.github.io/schema/",
    # The credit in the SCOUT packages' template docstrings, which example 24's
    # package nodes carry unchanged; nothing is fetched from it.
    "https://github.com/urban-toolkit/scout",
)

_EXTERNAL_URL = re.compile(r"""https?://[^\s"'\)\]]+""")


def test_example_nodes_do_not_fetch_external_urls():
    """No example node reads its data from a live third-party URL (#276).

    Example 10 fetched Chicago's neighborhood boundaries from a Socrata id that
    the portal later retired, so a curated example failed on its first node with
    a 404 on a fresh install. Open-data portals rename and retire resources; a
    layer an example depends on belongs in ``datasets/`` as a catalog entry,
    loaded with ``curio_data_path``. Anything else here needs an allowlist
    entry with a reason.
    """
    for path in _example_json_paths():
        with open(path, encoding="utf-8") as handle:
            spec = json.load(handle)
        for node in spec["dataflow"]["nodes"]:
            urls = sorted({
                url
                for url in _EXTERNAL_URL.findall(node.get("content") or "")
                if not url.startswith(_EXTERNAL_URL_ALLOWLIST)
            })
            assert not urls, (
                f"{os.path.basename(path)} node {node.get('id')} fetches "
                f"{urls}. Vendor the data under datasets/ and load it with "
                f'curio_data_path("<id>"), or allowlist the prefix with a '
                f"reason in _EXTERNAL_URL_ALLOWLIST."
            )


def test_examples_declared_datasets_exist_in_the_catalog():
    """Every ``dataflow.datasets`` ref points at a shipped catalog directory.

    The parity test above proves the ref matches the node; this proves the ref
    matches the repository. A ref to a directory that is not committed passes
    every structural check and then fails at run time, when the seeder has
    nothing to provision and ``curio_data_path`` cannot resolve.
    """
    datasets_dir = os.path.join(REPO_ROOT, "datasets")
    for path in _example_json_paths():
        with open(path, encoding="utf-8") as handle:
            spec = json.load(handle)
        for ref in spec["dataflow"].get("datasets") or []:
            root = os.path.join(datasets_dir, ref["dirName"])
            manifest_path = os.path.join(root, "manifest.json")
            assert os.path.isfile(manifest_path), (
                f"{os.path.basename(path)} declares {ref['dirName']} but "
                f"{manifest_path} does not exist"
            )
            with open(manifest_path, encoding="utf-8") as handle:
                manifest = json.load(handle)
            assert manifest["id"] == ref["datasetId"], (
                f"{ref['dirName']}/manifest.json id {manifest['id']!r} != "
                f"ref datasetId {ref['datasetId']!r}"
            )
            data_file = os.path.join(root, manifest["dataFile"])
            assert os.path.isfile(data_file), (
                f"{ref['dirName']} manifest names {manifest['dataFile']} but "
                f"the file is missing"
            )
