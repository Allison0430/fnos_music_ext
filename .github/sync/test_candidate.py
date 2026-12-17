"""Local Git objects only. Do not update the working tree, branches or tags."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from candidate import candidate, git, guard, require
import subprocess

base = "bf9339bd4a1002a92bea7b3dabe3f10659eed0d7"
head = "32585fc462cd61688e57f2d0b70fbe1c55bdce63"
os.environ.update(GIT_AUTHOR_NAME="Simulation", GIT_AUTHOR_EMAIL="test@example.invalid",
                  GIT_COMMITTER_NAME="Simulation", GIT_COMMITTER_EMAIL="test@example.invalid")


def rejected(call, expected):
    try:
        call()
    except SystemExit as exc:
        require(expected in str(exc), str(exc))
        return
    raise AssertionError("Expected refusal: " + expected)


def fake(parent, edits):
    with TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        def local(*args, data=None):
            return subprocess.check_output(["git", *args], env=env, input=data).decode().strip()
        local("read-tree", parent)
        for path, data in edits.items():
            blob = local("hash-object", "-w", "--stdin", data=data)
            local("update-index", "--add", "--cacheinfo", "100644", blob, path)
        return local("commit-tree", local("write-tree"), "-p", parent, "-m", "Local simulation")


require(candidate(head, base, "v3.4.0") == (git("rev-parse", head + "^{tree}").decode().strip(), False),
        "Duplicate release")
rejected(lambda: candidate("b2dcc3621a174988584e2ef05bd7bdfad650a9df", base, "v3.4.0"), "conflict")
tip = fake(base, {"VERSION": b"3.4.1-1\n", "docs/simulation.md": b"sample\n"})
tree, changed = candidate(head, tip, "v3.4.1")
require(changed and git("diff", "--name-only", head, tree).splitlines() ==
        [b"VERSION", b"docs/simulation.md"], "Unexpected changes")
rejected(lambda: candidate(head, tip, "v3.4.1-beta"), "stable tag")
altered = fake(head, {"proxy/sidebar_order.py": b"# simulated removal\n"})
rejected(lambda: guard(base, head, altered), "Custom lines changed")
workflow = fake(tip, {".github/workflows/example.yml": b"invalid\n"})
rejected(lambda: candidate(head, workflow, "v3.4.1"), "automation")
# Keep fork notes separate so a release can replace the upstream manifest cleanly.
stable = "56419bb7b2efaf6797957e1a302792bf0ecbe8af"
notes_path = "docs/fork-music-compatibility.md"
fork = fake(stable, {notes_path: b"Fork compatibility history\n"})
manifest = git("show", stable + ":FNMUSIC_COMPAT.json")
next_manifest = manifest.replace(b"3.4.1-0", b"3.4.2-0").replace(b"2026-12-17", b"2026-12-18")
require(next_manifest != manifest, "Expected upstream compatibility change")
next_stable = fake(stable, {"VERSION": b"3.4.2-0\n", "FNMUSIC_COMPAT.json": next_manifest})
tree, changed = candidate(fork, next_stable, "v3.4.2")
require(changed and git("show", tree + ":FNMUSIC_COMPAT.json") == next_manifest,
        "Upstream compatibility update did not merge")
require(git("show", tree + ":" + notes_path) == b"Fork compatibility history\n",
        "Fork compatibility notes were lost")
print("PASS: duplicate, historical conflict, clean merge, prerelease, custom loss, workflow change, separate compatibility notes")
