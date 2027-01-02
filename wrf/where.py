"""The lines of WRF's code that the backtraces of a run name: where.py <run's folder>. It reads the code in the container wrf."""
import collections
import re
import subprocess
import sys
from pathlib import Path

seen = collections.Counter()
for log in sorted(Path(sys.argv[1]).glob("rsl.error.*")):
    text = log.read_text(errors="replace")
    signal = re.search(r"Program received signal .*", text)
    frames = re.findall(r"#\d+ .*? in (\S+)\n\s+at (\S+?):(\d+)", text)
    if signal:
        print(log.name, "|", signal.group(), "|", " < ".join(f"{name}:{line}" for name, _file, line in frames[:5]))
    for frame in frames[:4]:
        seen[frame] += 1
for (name, file, line), times in seen.most_common(10):
    first = max(1, int(line) - 14)
    print(f"\n--- {name}, {file}:{line}, in {times} processes")
    at = subprocess.run(["docker", "exec", "wrf", "find", "/opt/debug/WRF", "-name", Path(file).name], capture_output=True, text=True).stdout.split()
    if at:
        told = subprocess.run(["docker", "exec", "wrf", "sed", "-n", f"{first},{int(line) + 6}p", at[0]], capture_output=True, text=True).stdout
        print("\n".join(f"{first + number:6d}{'>' if first + number == int(line) else ' '} {words}" for number, words in enumerate(told.splitlines())))
