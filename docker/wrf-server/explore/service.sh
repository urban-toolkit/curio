#!/bin/bash
# What a first look at the service's image has to settle: every version that pip takes, and how much memory an hour and a
# check of a document ask for.
set -uo pipefail
docker run --rm wrf-service pip freeze
docker run --rm wrf-service sh -c 'openssl version; which openssl; df -h / | tail -1; id'
docker image ls
cat > probe.py << 'END'
import resource, subprocess, sys, time
sys.path.insert(0, "/checkout/tests")
from datetime import datetime
import model_output
for rows, columns, levels in ((96, 153, 44), (258, 258, 45), (540, 555, 10)):
    for h in (0, 1):
        model_output.write(f"/tmp/{h}.nc", time=datetime(2022, 3, 31, h), hour=h, west=-45, south=-24, cell=6000, rows=rows, columns=columns, levels=levels)
    for limit in (900, 1200, 1500, 2000):
        text = open("/app/hour.py").read().replace("MEMORY = 1_500_000_000", f"MEMORY = {limit}_000_000")
        text = text.replace("    write(out, fields, time, placed", "    import resource as r; print(open('/proc/self/status').read().split('VmPeak:')[1].split('\\n')[0], open('/proc/self/status').read().split('VmHWM:')[1].split('\\n')[0])\n    write(out, fields, time, placed")
        open("/tmp/hour.py", "w").write(text)
        began = time.perf_counter()
        done = subprocess.run([sys.executable, "-I", "/tmp/hour.py", "/tmp/1.nc", "/tmp/0.nc", "/tmp/out.tif"], capture_output=True, text=True)
        print(rows, columns, levels, "limit", limit, "ended with", done.returncode, f"in {time.perf_counter() - began:.1f} s", done.stdout.strip(), done.stderr.strip().split("\n")[-1][:200])
END
docker run --rm -v "$PWD/probe.py:/probe.py:ro" wrf-tests python3 /probe.py
cat > check.py << 'END'
import resource, sys, time
began = time.perf_counter()
sys.path.insert(0, "/package/sources")
from wrf_settings import set_up
import jsonschema
print(f"the package is here in {time.perf_counter() - began:.2f} s", [line for line in open("/proc/self/status") if line.startswith(("VmPeak", "VmHWM"))])
END
docker run --rm -v "$PWD/check.py:/check.py:ro" wrf-service python3 -I /check.py
