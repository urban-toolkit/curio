from weather_routing import calculate_weather_route

# The forecast: a group of NetCDF files, one per variable.
weather = curio_load_data([!! forecast !!])
model = curio_load_model("model.scout.weather-gnn")
return calculate_weather_route(
    [!! input_0:table_osm_roads !!],
    weather,
    model,
    [!! origin !!],
    [!! destination !!],
    mode=[!! mode !!],
    K=int([!! K !!]),
    time_=[!! time !!],
    rain=[!! rain !!],
    wind=[!! wind !!],
)
