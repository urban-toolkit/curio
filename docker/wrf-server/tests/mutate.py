"""Takes one guard of the queue out of the checkout, for a run of containers.py that has to say NO then: mutate.py <number>"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
GUARDS = {
    "folder": ("the look at the job's own folder as it starts", "queue/job.sh", """if [ "$(pwd -P)" != "$FOLDER" ]; then\n""", "if false; then\n"),
    "script": ("the script that the image holds", "queue/job.sh", "exec python3 -I /setup/run_wrf.py\n", "[ ! -e run_wrf.py ] || python3 run_wrf.py\nexec python3 -I /setup/run_wrf.py\n"),
    "internal": ("the internal network", "docker-compose.yml", "    internal: true\n    driver_opts: { com.docker.network.bridge.gateway_mode_ipv4: isolated }\n", "    internal: false\n"),
    "isolated": ("the isolated gateway", "docker-compose.yml", "    driver_opts: { com.docker.network.bridge.gateway_mode_ipv4: isolated }\n", ""),
    "look": ("the isolated gateway, and the look of up.sh", "docker-compose.yml", "    driver_opts: { com.docker.network.bridge.gateway_mode_ipv4: isolated }\n", ""),
    "hold": ("the hold", "queue/door.py", """slurm("sbatch", "--hold", """, """slurm("sbatch", """),
    "verbs": ("the door's narrow words", "queue/door.py", """    if verb in ("submit", "stop") and ID.fullmatch(run):\n        submit(run) if verb == "submit" else stop(run)\n""",
              """    if verb == "release":\n        slurm("scontrol", "release", f"jobname={run}")\n    elif verb in ("submit", "stop"):\n        submit(run) if verb == "submit" else stop(run)\n"""),
}
what, file, old, new = GUARDS[sys.argv[1]]
text = (HERE / file).read_text(encoding="utf-8")
if text.count(old) != 1:
    sys.exit(f"{what}: its text stands {text.count(old)} times in {file}")
(HERE / file).write_text(text.replace(old, new), encoding="utf-8")
if sys.argv[1] == "look":
    up = (HERE / "up.sh").read_text(encoding="utf-8")
    old = "  if docker exec wrf-queue timeout 3 bash"
    assert up.count(old) == 1
    (HERE / "up.sh").write_text(up.replace(old, "  if false && docker exec wrf-queue timeout 3 bash"), encoding="utf-8")
print("without", what)
