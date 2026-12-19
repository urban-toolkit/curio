# Street View Panorama

Inspect a street-level location alongside a Sidewalk Stewards workflow. The node is optional. Leave the browser key blank to inspect inputs offline. Configuring a key enables Google Maps requests for the selected coordinates, including points supplied by input nodes. Do not enable it for an offline study. Use a browser-restricted Maps JavaScript API key only. The browser loads Google’s script with this key. The node keeps it out of saved projects and camera messages. Reload the page to end the session.

Use **Enter coordinates** for a manual WGS84 longitude and latitude. The data input also accepts a point as JSON, a GeoJSON Point or a single point feature. A native Map Editor layer named `street_view_locations` supplies the last committed point. Use **Return to requested location** after navigating away. The location details compare the requested point and confirmed camera position.

For a native Autark selection, supply numeric `longitude` and `latitude` properties on a selectable layer with `isPick` enabled and `selectFields` set to `["longitude", "latitude"]`. Join the two top interaction handles. Select one location and click **View selected point**. Multiple selected rows, indices and tiles without explicit coordinates cannot supply a unique point.

Direct **Pick on map** and camera markers are available only in working copies that expose a compatible live map bridge. Set the node content to `{"mapNodeId":"map","mapMarkerStyle":"stewards"}` with the linked map ID. On stock Curio, use one of the point inputs above. This package does not require any changes to Curio or Autark.

The old Street View Fetcher depended on removed backend routes and is omitted. Use Curio's Discovery Catalog for stored Street View imagery. Install the package in a separate project if your current project still needs Fetcher.
