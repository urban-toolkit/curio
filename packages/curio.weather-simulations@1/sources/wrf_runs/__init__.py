"""What a server sends back of an ensemble of WRF runs, for a table, maps and charts.

- ``runs``: how far each run is, and all that it has finished;
- ``hours``: the finished hours of one run as a raster for each variable.
"""
from .runs import runs_of

__all__ = ["runs_of"]
