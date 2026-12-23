"""The commands of docs/CLI.md, typed as the guide gives them, on a whole stack.

They make a dataflow of the guide's two files, run it and print what a node
returned. Then the code of a node is changed in its file, sent and run, and
the dataflow is pulled into a second folder, which holds the new code.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from urllib.parse import urlsplit

import pytest

import utk_curio.main as launcher

from .utils import REPO_ROOT

pytestmark = pytest.mark.no_accounts


def test_the_guides_commands_build_run_and_change_a_dataflow(current_server, monkeypatch, capsys, tmp_path):
    guide = Path(REPO_ROOT, "docs", "CLI.md").read_text(encoding="utf-8")
    roofs, largest = re.findall(r"```python\n(.*?)```", guide, re.DOTALL)
    build, change, pull = re.findall(r"```bash\n(.*?)```", guide, re.DOTALL)
    monkeypatch.chdir(tmp_path)
    Path("roofs.py").write_text(roofs, encoding="utf-8")
    Path("largest.py").write_text(largest, encoding="utf-8")

    def typed(commands: str) -> str:
        """What *commands* print, a command a line, each of which must end well."""
        for line in commands.splitlines():
            monkeypatch.setattr("sys.argv", [*shlex.split(line), "--backend-port", str(urlsplit(current_server).port)])
            with pytest.raises(SystemExit) as end:
                launcher.main()
            assert not end.value.code, f"{line}: {end.value.code}\n{capsys.readouterr().out}"
        return capsys.readouterr().out

    said = typed(build)
    assert "Green roofs: done\nLargest roofs: done\n10 rows\n" in said
    assert said.count('"VEGETATED_SQFT"') == 10

    Path("roofs", "largest-roofs.py").write_text(largest.replace("10", "3"), encoding="utf-8")
    assert "Pushed:\n  Largest roofs: code\n" in typed(change)
    assert typed('curio dataflow output roofs "Largest roofs"').startswith("3 rows\n")

    typed(pull)
    assert Path("again", "largest-roofs.py").read_text(encoding="utf-8") == largest.replace("10", "3")
