"""One finished hour of one domain of a run, as a small GeoTIFF: a process of its own, with a limit of its own on memory.

    hour.py <the model's file of the hour> <its file of the output before, or -> <the hours between the two> <the GeoTIFF>

xwrf reads the model's file, and MetPy computes. The model's map and EPSG:3857 are both Mercator, so each cell stays a
cell. A level of pressure that lies below the ground has no value there. Rain is that of one hour: what fell between the two
files, divided by the hours between them.
"""
import resource
import sys
import warnings
from pathlib import Path

#: The most memory that this process may ask for, in bytes.
MEMORY = 1_200_000_000
#: The bands of the GeoTIFF, each with its unit.
BANDS = {
    "rain": "mm", "temperature": "degC", "temperature_850": "degC", "temperature_700": "degC", "temperature_500": "degC",
    "humidity_850": "%", "humidity_700": "%", "wind_east_850": "m/s", "wind_north_850": "m/s", "wind_east_300": "m/s",
    "wind_north_300": "m/s", "upward_wind_500": "m/s",
}
LEVELS = (850, 700, 500, 300)
READ = ["Times", "XLAT", "XLONG", "P", "PB", "T", "QVAPOR", "U", "V", "W", "T2"]


def rain_since_the_start(path):
    """All the rain of each cell up to this file's hour, in mm."""
    import netCDF4

    with netCDF4.Dataset(path) as file:
        file.set_auto_mask(False)
        fallen = file["RAINC"][0] + file["RAINNC"][0]
        bucket = getattr(file, "BUCKET_MM", -1)
        if bucket > 0:  # the model then counts full buckets, and starts again at 0 after each
            fallen = fallen + bucket * (file["I_RAINC"][0] + file["I_RAINNC"][0])
    return fallen


def fields_of(path, before, hours):
    """Each band of :data:`BANDS` by its name, the first row in the south, with the hour and the middles of the cells."""
    import metpy.calc as mpcalc
    import numpy as np
    import xarray as xr
    import xwrf  # noqa: F401 - it adds .xwrf to a dataset
    from metpy.interpolate import interpolate_1d
    from metpy.units import units

    with xr.open_dataset(path, engine="netcdf4") as file:
        ds = file[READ].xwrf.postprocess().xwrf.destagger().isel(Time=0).load()
    p = ds["air_pressure"].values * units.Pa
    t = mpcalc.temperature_from_potential_temperature(p, ds["air_potential_temperature"].values * units.kelvin)
    vapor = np.maximum(ds["QVAPOR"].values, 0) * units("kg/kg")
    # The model's own definition of humidity: the vapor over the specific humidity of saturated air.
    humidity = np.clip(vapor / mpcalc.specific_humidity_from_mixing_ratio(mpcalc.saturation_mixing_ratio(p, t)), 0, 1)
    columns = {"temperature": t.to("degC").magnitude, "humidity": humidity.to("percent").magnitude, "wind_east": ds["U"].values,
               "wind_north": ds["V"].values, "upward_wind": ds["W"].values}
    at_levels = interpolate_1d(np.array(LEVELS) * units.hPa, p, *columns.values(), axis=0)
    fallen = rain_since_the_start(path)
    out = {"rain": np.zeros_like(fallen) if before is None else np.maximum(fallen - rain_since_the_start(before), 0) / hours,
           "temperature": ds["T2"].values - 273.15}
    for name, values in zip(columns, at_levels):
        out.update({f"{name}_{level}": values[index] for index, level in enumerate(LEVELS) if f"{name}_{level}" in BANDS})
    return out, ds["Time"].values, ds["XLONG"].values, ds["XLAT"].values


def placed(lon, lat):
    """Where the cells lie in EPSG:3857, from the longitudes of a row and the latitudes of a column."""
    import numpy as np
    from pyproj import Transformer
    from rasterio.transform import from_origin

    to_map = Transformer.from_crs(4326, 3857, always_xy=True)
    x = to_map.transform(lon, np.zeros_like(lon))[0]
    x = np.unwrap(x, period=2 * to_map.transform(180, 0)[0])  # a domain can cross the line of 180 degrees
    y = to_map.transform(np.zeros_like(lat), lat)[1]
    east, north = (x[-1] - x[0]) / (len(x) - 1), (y[-1] - y[0]) / (len(y) - 1)
    if max(np.abs(np.diff(x) / east - 1).max(), np.abs(np.diff(y) / north - 1).max()) > 0.05:
        raise ValueError("the cells are not even on a Mercator map")
    return from_origin(x[0] - east / 2, y[-1] + north / 2, east, north)


def write(path, fields, time, transform):
    import numpy as np
    import rasterio

    rows, columns = fields["rain"].shape
    with rasterio.open(path, "w", driver="GTiff", width=columns, height=rows, count=len(BANDS), dtype="float32", crs="EPSG:3857",
                       transform=transform, nodata=np.nan, compress="deflate", predictor=3, interleave="band") as file:
        file.update_tags(time=f"{np.datetime_as_string(time, unit='m')}Z")
        for number, (name, unit) in enumerate(BANDS.items(), start=1):
            file.write(fields[name][::-1].astype("float32"), number)
            file.set_band_description(number, name)
            file.update_tags(number, unit=unit)


def main():
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    Path("/proc/self/oom_score_adj").write_text("1000")  # when the container's memory runs out, this process goes, and not the server
    warnings.filterwarnings("ignore")
    now, before, hours, out = sys.argv[1:]
    fields, time, lon, lat = fields_of(now, None if before == "-" else before, int(hours))
    write(out, fields, time, placed(lon[0].astype(float), lat[:, 0].astype(float)))


if __name__ == "__main__":
    main()
