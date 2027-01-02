"""What hour.py takes for the largest domains that the server takes: seconds, peak address space and peak memory. On a runner, with the
image wrf-tests, under the limits of the service's container. It is no part of the server.

    measure.py <the service's code, in the place of the image's own, or nothing>
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ME = f"{os.getuid()}:{os.getgid()}"
CODE = ["-v", f"{Path(sys.argv[1]).resolve()}:/app:ro"] if len(sys.argv) > 1 else []
MAKE = """
import sys
sys.path.insert(0, "/checkout/tests")
from datetime import datetime
import model_output
levels, rows, columns = map(int, sys.argv[1:])
for number in (0, 1):
    model_output.write(f"/made/{number}.nc", time=datetime(2022, 3, 31, number), hour=number, west=-60, south=-35, cell=9000, rows=rows, columns=columns, levels=levels)
"""
PEAKS = """
import runpy, sys, time
def said(what, began):
    lines = dict(line.split(":", 1) for line in open("/proc/self/status"))
    print(f"{what}: {time.monotonic() - began:.1f} s, address space {int(lines['VmPeak'].split()[0]) * 1024 / 1e6:.0f} MB, memory {int(lines['VmHWM'].split()[0]) * 1024 / 1e6:.0f} MB", flush=True)
"""
ALONE = PEAKS + """
began = time.monotonic()
import netCDF4, metpy.calc, metpy.interpolate, xarray, xwrf, pyproj, rasterio
said("   the libraries alone", began)
"""
WHOLE = PEAKS + """
began = time.monotonic()
sys.argv = ["/app/hour.py", *sys.argv[1:]]
runpy.run_path("/app/hour.py", run_name="__main__")
said("   " + sys.argv[1], began)
"""


def service(made, code, *words):
    return subprocess.run(["docker", "run", "--rm", "--init", "--network", "none", "--user", ME, "--read-only", "--tmpfs", "/tmp:size=256m,mode=1777",
                           "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--memory", "2g", "--memory-swap", "2g", "--pids-limit", "512",
                           *CODE, "-v", f"{made}:/made", "wrf-tests", "python3", "-I", "-c", code, *map(str, words)], capture_output=True, text=True)


print(subprocess.run(["nproc"], capture_output=True, text=True).stdout.strip(), "processors")
wrong = 0
for levels, rows, columns in ((45, 226, 226), (10, 479, 479), (150, 123, 123), (12, 11, 14)):
    made = Path(tempfile.mkdtemp())
    began = time.monotonic()
    done = subprocess.run(["docker", "run", "--rm", "--network", "none", "--user", ME, "-v", f"{made}:/made", "wrf-tests", "python3", "-c", MAKE, *map(str, (levels, rows, columns))],
                          capture_output=True, text=True)
    sizes = [path.stat().st_size / 1e6 for path in sorted(made.glob("*.nc"))]
    print(f"{levels} levels of {rows} by {columns}: {levels * rows * columns:,} cells, files of {sizes[0] if sizes else 0:.0f} MB, made in {time.monotonic() - began:.0f} s", done.stderr[-600:])
    for name, code, words in (("libraries", ALONE, ()), ("hour", WHOLE, ("/made/1.nc", "/made/0.nc", "/made/small.tif"))):
        done = service(made, code, *words)
        print(done.stdout.rstrip() or f"   {name}: ended with {done.returncode}", done.stderr[-900:])
        wrong += done.returncode != 0
    shutil.rmtree(made)
sys.exit(f"{wrong} did not go through" if wrong else 0)
