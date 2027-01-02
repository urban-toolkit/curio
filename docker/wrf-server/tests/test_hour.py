"""An hour of the model's output as a small GeoTIFF: its values, its place, its time and its bands."""
import math
import subprocess
import sys
from datetime import datetime

import hour
import model_output
import numpy as np
import pytest
import rasterio
from rasterio.warp import transform_bounds

MIDNIGHT = datetime(2022, 3, 31)


def read(folder, *files, hours=1):
    """The GeoTIFF that the process of the service makes of the model's files: that of the hour, and the one *hours* before it."""
    out = folder / "small.part"
    done = subprocess.run([sys.executable, "-I", "/app/hour.py", *map(str, files), str(hours), str(out)], capture_output=True, text=True, timeout=120)
    return out if done.returncode == 0 else done.stderr


@pytest.fixture
def files(tmp_path):
    """Two files of a domain of 14 by 11 cells of 6 km, an hour apart."""
    for number in (0, 1):
        model_output.write(tmp_path / f"{number}.nc", time=MIDNIGHT.replace(hour=number), hour=number, west=-45, south=-24, cell=6000, rows=11, columns=14)
    return tmp_path


def test_the_bands_hold_the_values_at_their_levels_of_pressure(files):
    with rasterio.open(read(files, files / "1.nc", files / "0.nc")) as small:
        bands = dict(zip(small.descriptions, small.read()))
        units = [small.tags(number)["unit"] for number in range(1, small.count + 1)]

    assert dict(zip(bands, units)) == hour.BANDS
    assert list(hour.BANDS) == ["rain", "temperature", "temperature_850", "temperature_700", "temperature_500", "humidity_850", "humidity_700",
                                "wind_east_850", "wind_north_850", "wind_east_300", "wind_north_300", "upward_wind_500"]
    for level in (850, 700, 500):
        assert bands[f"temperature_{level}"][:, 1:] == pytest.approx(model_output.temperature(level * 100) - 273.15, abs=0.01)
    for level in (850, 700):  # MetPy's formula for saturated air and the file's own are within half a percent of each other
        assert bands[f"humidity_{level}"][:, 1:] == pytest.approx(model_output.humidity(level * 100), rel=0.005)
    for level in (850, 300):
        east, north = model_output.wind(level * 100)
        assert bands[f"wind_east_{level}"][:, 1:] == pytest.approx(east, abs=0.001) and bands[f"wind_north_{level}"][:, 1:] == pytest.approx(north, abs=0.001)
    assert bands["upward_wind_500"][:, 1:] == pytest.approx(model_output.rise(50000), abs=0.0001)
    assert bands["temperature"][:, 1:] == pytest.approx(model_output.temperature(model_output.GROUND) - 273.15, abs=0.01)


def test_a_level_below_the_ground_has_no_value(files):
    with rasterio.open(read(files, files / "1.nc", files / "0.nc")) as small:
        bands = dict(zip(small.descriptions, small.read()))
        assert np.isnan(small.nodata)

    for name, band in bands.items():  # the ground of the western column is at 800 hPa
        assert np.isnan(band[:, 0]).all() == name.endswith("_850"), name
        assert not np.isnan(band[:, 1:]).any(), name


def test_rain_is_that_of_the_hour_and_the_first_hour_has_none(files):
    model_output.write(files / "3.nc", time=MIDNIGHT.replace(hour=3), hour=3, west=-45, south=-24, cell=6000, rows=11, columns=14)
    for now, before, hours, fallen in (("3.nc", "1.nc", 1, 2), ("3.nc", "1.nc", 2, 1), ("1.nc", "-", 1, 0), ("1.nc", "3.nc", 1, 0)):  # never under 0
        with rasterio.open(read(files, files / now, files / before if before != "-" else before, hours=hours)) as small:
            assert small.read(1) == pytest.approx(model_output.rain(fallen, 11, 14), abs=1e-4)


def test_the_cells_lie_where_the_package_says_that_the_domain_is(tmp_path):
    sys.path.insert(0, "/package/sources")
    from wrf_settings.domains import middle, placed

    boxes = [[-50, -27.5, -38, -17], [-47.2, -25, -40.6, -20.3], [-44.6, -23.6, -41.6, -21.9]]
    for domain in placed(boxes, 18000):
        west, south, _east, _north = domain.outline
        model_output.write(tmp_path / "now.nc", time=MIDNIGHT, hour=0, west=west, south=south, cell=domain.resolution, rows=domain.cells[1],
                           columns=domain.cells[0], true_at=middle(boxes[0])[1])
        with rasterio.open(read(tmp_path, tmp_path / "now.nc", "-")) as small:
            assert small.crs.to_epsg() == 3857 and small.tags()["time"] == "2022-03-31T00:00Z"
            assert (small.width, small.height) == domain.cells
            assert transform_bounds(small.crs, 4326, *small.bounds) == pytest.approx(domain.outline, abs=1e-4)
            assert small.read(1)[0, -1] == small.read(1)[-1, -1]


def test_a_domain_across_the_line_of_180_degrees_is_in_one_piece(tmp_path):
    model_output.write(tmp_path / "now.nc", time=MIDNIGHT, hour=0, west=179.5, south=-18, cell=9000, rows=11, columns=14, true_at=-17.5)
    with rasterio.open(read(tmp_path, tmp_path / "now.nc", "-")) as small:
        wide = 14 * 9000 / math.cos(math.radians(17.5))  # on the map of the web, where a length grows away from the equator
        assert small.width == 14 and small.bounds.right - small.bounds.left == pytest.approx(wide, rel=0.005)


def test_a_file_that_is_none_of_the_model_s_gives_nothing_and_says_why(tmp_path):
    (tmp_path / "now.nc").write_text("dev.example.org 555555")
    said = read(tmp_path, tmp_path / "now.nc", "-")

    assert isinstance(said, str) and "555555" not in said
    assert not (tmp_path / "small.part").exists()


def test_the_process_has_a_limit_on_its_memory(files):
    code = "import sys; sys.path.insert(0, '/app'); import hour; hour.fields_of = lambda *_: bytearray(2 * 10 ** 9); hour.main()"
    done = subprocess.run([sys.executable, "-c", code, str(files / "1.nc"), "-", "1", "out"], capture_output=True, text=True)
    assert done.returncode and "MemoryError" in done.stderr
