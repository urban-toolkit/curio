"""The settings of an ensemble of WRF runs, from one document in which each run is a line.

- ``ensemble``: each run in full from its line, and what WRF would refuse of it;
- ``domains``: the domains that WRF runs on, from boxes on a map;
- ``namelists``: a run as WRF's two settings files;
- ``settings.json``: every setting that WRF lists for itself;
- ``run-wrf.py``: the script of a run on a cluster, which a node never runs.
"""
from .ensemble import set_up

__all__ = ["set_up"]
