"""Takes one guard out at a time and runs the tests that are about it, each of which has to fail then. On a runner, with the
image wrf-tests: guards.py. It is no part of the server: it shows once that the tests see what they are for."""
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
GUARDS = [
    # rule, what is taken out, file, its text, what stands there then, the tests
    (4, "the look at the caller's address", "service/server.py", "        return self.desk.allows(client_address[0]) and self.connections.acquire(blocking=False)\n",
     "        return self.connections.acquire(blocking=False)\n", "another_address_is_closed"),
    (4, "the handshake in the connection's own thread", "service/server.py",
     "    def finish_request(self, request, client_address):\n        channel = self.tls.wrap_socket(request, server_side=True, do_handshake_on_connect=False)\n",
     "    def get_request(self):\n        request, address = super().get_request()\n        return self.tls.wrap_socket(request, server_side=True), address\n\n"
     "    def finish_request(self, request, client_address):\n        channel = request\n", "twenty_connections"),
    (4, "the end of a connection's time", "service/server.py", "            if end < now:\n", "            if False:\n", "twenty_connections or a_byte_now_and_then"),
    (4, "the key", "service/server.py", "        return found if kind == \"Bearer\" else None\n", "        return found or \"dev.example.org\"\n", "without_a_right_key"),
    (4, "the word Bearer", "service/server.py", "        return found if kind == \"Bearer\" else None\n", "        return found\n", "without_a_right_key or each_curio_is_known"),
    (4, "the wait after a wrong key", "service/server.py", "            time.sleep(WRONG_KEY_WAITS)\n", "", "without_a_right_key"),
    (5, "the refusal of time_control", "service/document.py", "    if section == \"time_control\":\n", "    if section == \"none\":\n", "names_a_program_a_file or refused_in_words"),
    (5, "the refusal of a text as a setting", "service/document.py", "        if isinstance(one, str):\n", "        if False:\n", "names_a_program_a_file or refused_in_words"),
    (5, "the package's rules for a document", "service/document.py", "    mistakes = _mistakes(document)\n", "    mistakes = []\n", "names_a_program_a_file or refused_in_words"),
    (5, "writing a settings file beside a link and not through it", "service/work.py", "            new.unlink(missing_ok=True)\n            with new.open(\"x\", encoding=\"utf-8\") as out:",
     "            with new.open(\"w\", encoding=\"utf-8\") as out:", "link_in_the_place_of_a_settings_file"),
    (5, "not following a link in the place of a log", "service/work.py", "os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK", "os.O_RDONLY | os.O_NONBLOCK", "no_link_that_the_model"),
    (5, "the look at where a run's folder leads", "service/work.py", "        if folder.resolve() != folder:\n", "        if False:\n", "no_link_that_the_model"),
    (5, "the look at the id that the server names", "wrf", "    if not re.fullmatch(r\"[0-9a-f]{16}\", run):\n", "    if False:\n", "an_id_that_is_none"),
    (5, "the look at the job's number", "wrf", "    job = re.fullmatch(r\"([0-9]{1,9})\\n\", jobs.stdout)\n", "    job = re.match(r\"(.*)\", jobs.stdout)\n", "no_number_of_one_job"),
    (5, "the terminal's guard", "wrf", "    return \"\".join(letter if letter.isprintable() or letter == \"\\n\" else \" \" for letter in str(text))\n", "    return str(text)\n", "no_control_character"),
    (8, "the look at a file's digest as it is given", "service/server.py", "        return content if hashlib.sha256(content).hexdigest() == digest else None\n", "        return content\n", "not_what_its_digest_says"),
    (8, "the cleaning of what a log says", "service/work.py", "    text = \" \".join(\"\".join(letter if letter.isprintable() else \" \" for letter in text).split())\n", "", "what_a_log_says"),
    (8, "the cut of what a log says", "service/work.py", "    if len(text) <= most:\n        return text\n    first", "    return text\n    first", "what_a_log_says"),
    (8, "the limit of an answer", "service/server.py", "        if len(content) > MOST_ANSWERED and not isinstance(what, bytes):\n", "        if False:\n", "answer_that_would_be_too_long"),
    (8, "the limit of a request", "service/server.py", "        if length <= MOST_ASKED:\n", "        if True:\n", "a_request_that_is_too_large"),
    (8, "the care for a request that nests deep", "service/server.py", "    except RecursionError:\n", "    except ZeroDivisionError:\n", "what_is_no_request"),
    (8, "giving only files that an answer named", "service/server.py", "        found = self.store.file(digest)\n        if found is None:\n            return None\n",
     "        found = self.store.file(digest)\n        if found is None:\n            return next((one.read_bytes() for one in self.place.rglob(\"*\") if one.is_file() and hashlib.sha256(one.read_bytes()).hexdigest() == digest), None)\n", "no_file_but_one"),
    (9, "the count of a document's settings", "service/document.py", "    if count > MOST_SETTINGS:\n", "    if False:\n", "eleven_thousand"),
    (9, "the count, and the look at each setting's name", "service/document.py", "    refuse_early(document, self.known)\n", "    pass\n", "eleven_thousand"),
    (9, "the count of all that a document holds", "service/document.py", "    if _parts_of(document) > MOST_PARTS:\n", "    if False:\n", "fifty_thousand_boxes"),
    (9, "the end of a check after its time", "service/document.py", "capture_output=True, timeout=self.seconds)", "capture_output=True)", "check_that_does_not_end"),
    (9, "keeping what came of a document", "service/document.py", "            self.kept[digest] = made\n", "            pass\n", "check_that_does_not_end or last_200"),
    (9, "the memory of a check", "service/document.py", "    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))\n", "", "too_much_memory"),
    (9, "the memory of an hour", "service/hour.py", "    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))\n", "", "limit_on_its_memory"),
    (9, "the 20 runs of one person", "service/store.py", "        if mine >= MOST_OF_ONE:\n", "        if False:\n", "of_21_runs"),
    (9, "letting old runs go before counting", "service/store.py", "            _let_go(db)\n            for line in made[\"lines\"]:\n", "            for line in made[\"lines\"]:\n", "15_runs_share or changed_line_leaves"),
    (9, "the 200 runs in all", "service/store.py", "        if everybodys >= MOST_OF_ALL:\n", "        if False:\n", "200_runs_wait"),
    (9, "the disk for a new run", "service/store.py", "        if disk_is_low:\n", "        if False:\n", "almost_full_disk"),
    (9, "the disk for a start", "service/work.py", "        if left < LEAST:\n", "        if False:\n", "too_little_disk"),
    (9, "the disk for a file of a forecast", "service/work.py", "        if self.free() < LEAST + FORECAST_FILE:\n", "        if False:\n", "disk_that_fills"),
    (9, "stopping a run on a full disk", "service/work.py", "        if self.free() < LEAST:\n", "        if False:\n", "folder_that_grows"),
    (9, "taking away first what ended runs left", "service/work.py", "self._clear(run) if run[\"ended\"] < now - KEEP_MODEL_FILES or self.free() < CLEAR_BELOW else None", "None", "folder_that_grows or after_a_week"),
    (9, "the requests that are worked on at once", "service/server.py", "        if not self.server.at_work.acquire(timeout=5):\n", "        if not self.server.at_work.acquire(timeout=5) and False:\n", "worked_on_at_once"),
    (9, "how many runs one person points at", "service/store.py", "(*who, *who, MOST_POINTERS))", "(*who, *who, 10 ** 9))", "points_at_so_many"),
    (4, "the newest TLS alone", "service/server.py", "    tls.minimum_version = ssl.TLSVersion.TLSv1_3\n", "", "newest_tls"),
    (9, "the count of a document's runs", "service/document.py", "    if len(runs) > MOST_RUNS:\n", "    if False:\n", "refused_in_words"),
    (9, "the count of the values of its settings", "service/document.py", "    if values > MOST_VALUES:\n", "    if False:\n", "refused_in_words"),
    (9, "the length of a number", "service/document.py", "        if isinstance(one, (int, float)) and len(repr(one)) > LONGEST_VALUE:\n", "        if False:\n", "refused_in_words"),
    (9, "the most cells of a run", "service/document.py", "        if cells > MOST_CELLS:\n", "        if False:\n", "refused_in_words"),
    (9, "the most files of a document", "service/document.py", "    if files > MOST_FILES:\n", "    if False:\n", "refused_in_words"),
    (9, "the most bytes of a document", "service/document.py", "    if size > MOST_BYTES:\n", "    if False:\n", "refused_in_words"),
    (9, "the care for a check that was killed", "service/document.py", "        if done.returncode < 0:\n", "        if False:\n", "check_that_was_killed"),
    (9, "another try after a while", "service/document.py", "            if made is None or time.monotonic() > made.get(\"until\", math.inf):\n", "            if made is None:\n", "busy_machine"),
]

without, seen = [], 0
for number, (rule, what, file, old, new, tests) in enumerate(GUARDS, start=1):
    place = Path(f"mutants/{number}").resolve()
    shutil.copytree(HERE, place)
    text = (place / file).read_text(encoding="utf-8")
    if text.count(old) != 1:
        sys.exit(f"{what}: its text stands {text.count(old)} times in {file}")
    (place / file).write_text(text.replace(old, new), encoding="utf-8")
    for path in [place, *place.rglob("*")]:
        path.chmod(0o755 if path.is_dir() or path.name == "wrf" else 0o644)
    done = subprocess.run(["docker", "run", "--rm", "--init", "--network", "none", "--user", "1234:1234", "--tmpfs", "/tmp:size=1g,mode=1777,exec", "--memory", "2g",
                           "-v", f"{place}/service:/app:ro", "-v", f"{place}:/checkout:ro", "wrf-tests",
                           "timeout", "-s", "KILL", "150", "python3", "-m", "pytest", "-p", "no:cacheprovider", "-q", "--tb=line", "/checkout/tests", "-k", tests], capture_output=True, text=True)
    red = [line for line in done.stdout.splitlines() if line.startswith("FAILED")]
    fails = done.returncode == 1 and bool(red) or done.returncode == 137
    seen += fails
    print(f"{'red  ' if fails else 'GREEN'}  rule {rule}  without {what}: {len(red)} of the tests fail" + (" (it did not end)" if done.returncode == 137 else ""), flush=True)
    for line in red[:2]:
        print("         ", line[:230], flush=True)
    if not fails:
        without.append(what)
        print(done.stdout[-1500:], done.stderr[-500:])
print(f"\n{seen} of {len(GUARDS)} guards are seen by their tests.")
sys.exit("Not seen: " + "; ".join(without) if without else 0)
