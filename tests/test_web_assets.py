"""The page is assembled from parts (web/view/, web/live/); check the assembly and that the scripts parse."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from garmin_planner import web
from garmin_planner.web import assemble

WEB = Path(web.__file__).parent
SHELLS = ("plan_view.html", "live.js")
NODE = shutil.which("node")


def includes(shell: str) -> list[str]:
    text = (WEB / shell).read_text(encoding="utf-8")
    return [a or b for a, b in re.findall(r"/\*@include ([\w./-]+)\*/|<!--@include ([\w./-]+)-->", text)]


def test_every_part_is_included_exactly_once():
    used = [p for s in SHELLS for p in includes(s)]
    assert len(used) == len(set(used)), "a part is included twice"
    on_disk = {p.relative_to(WEB).as_posix() for d in ("view", "live") for p in (WEB / d).rglob("*") if p.is_file()}
    assert on_disk == set(used), f"parts not included: {on_disk - set(used)}; missing: {set(used) - on_disk}"


@pytest.mark.parametrize("shell", SHELLS)
def test_assembled_page_has_no_include_lines_left(shell):
    out = assemble(shell)
    assert "@include" not in out
    assert len(out.splitlines()) > 10 * len((WEB / shell).read_text(encoding="utf-8").splitlines())


def test_missing_part_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "_read", lambda rel: "a\n/*@include live/nope.js*/\nb\n" if rel == "x.js"
                        else (_ for _ in ()).throw(FileNotFoundError(rel)))
    with pytest.raises(FileNotFoundError, match="x.js includes live/nope.js"):
        assemble("x.js")


def _check_js(tmp_path: Path, name: str, code: str) -> None:
    f = tmp_path / name
    f.write_text(code, encoding="utf-8")
    r = subprocess.run([NODE, "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_scripts_parse(tmp_path):
    _check_js(tmp_path, "live.js", assemble("live.js"))
    page = assemble("plan_view.html")
    scripts = re.findall(r"<script>(.*?)</script>", page, re.S)  # the view's code (not the JSON data block)
    assert scripts
    for i, code in enumerate(scripts):
        _check_js(tmp_path, f"view{i}.js", code)


@pytest.mark.parametrize("shell,indent", [("live.js", 4), ("plan_view.html", 2)])
def test_parts_do_not_declare_the_same_name_twice(shell, indent):
    # All parts of a shell share one scope. A second `function x` would silently replace the first
    # (a second const/let is a syntax error, which test_scripts_parse catches).
    pad = " " * indent
    names = re.findall(rf"^{pad}(?:async )?function (\w+)|^{pad}(?:const|let) (\w+)", assemble(shell), re.M)
    seen = [a or b for a, b in names]
    dupes = {n for n in seen if seen.count(n) > 1}
    assert not dupes, f"declared more than once in {shell}: {sorted(dupes)}"
