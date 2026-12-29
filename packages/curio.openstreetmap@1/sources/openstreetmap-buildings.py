"""OpenStreetMap Buildings.

Returns the buildings of an OpenStreetMap extract, an .osm.pbf file, with a
row for each piece of a building: `building_id`, one for each building;
`osm_type` and `osm_id`, what OpenStreetMap draws the piece as; `name`;
`height` and `min_height`, in meters above the ground; and `height_from`,
`mapped` or `levels`. A height OpenStreetMap does not give is left empty.

The Widgets tab sets the path of the extract and, for less than all of it, a
box: its west, south, east and north in degrees.
"""

from openstreetmap_buildings import read_buildings

return read_buildings([!! extract !!], bounds=[!! bounds !!])
