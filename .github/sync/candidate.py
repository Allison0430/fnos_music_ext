"""Compute a release merge without executing code from the upstream tree."""
from collections import Counter
from pathlib import Path
import os
import re
import subprocess
import sys


def git(*args):
    return subprocess.check_output(["git", *args])


def require(value, message):
    if not value:
        raise SystemExit(message)


def version(ref):
    raw = git("show", ref + ":VERSION").decode().strip()
    require(re.fullmatch(r"\d+\.\d+\.\d+(?:-\d+)?", raw), "Unexpected VERSION")
    return raw.split("-")[0]


def guard(base, head, tree):
    # Check every line added by this fork to production code and regression tests.
    paths = git("diff", "--name-only", "--no-renames", "-z", base, head, "--",
                "proxy", "webui-service", "packaging", ".env.example", ".gitignore")
    for name in paths.split(b"\0"):
        if not name:
            continue
        path = name.decode()
        if not git("diff", "--name-only", head, tree, "--", path):
            continue
        old = git("show", head + ":" + path).splitlines()
        new = git("show", tree + ":" + path).splitlines()
        before = (git("show", base + ":" + path).splitlines()
                  if git("ls-tree", base, "--", path) else [])
        needed = Counter(old) - Counter(before)
        lost = (Counter(old) - Counter(new)).keys() & needed.keys()
        require(not any(line.strip() for line in lost), "Custom lines changed: " + path)
    require(not git("diff", "--name-only", head, tree, "--", ".github", "fnpack.json",
                    ".gitmodules", ".gitattributes"), "Review automation or index changes")


def candidate(head, tip, tag):
    require(re.fullmatch(r"v\d+\.\d+\.\d+", tag), "Not a stable tag")
    require(git("show", tip + ":RELEASE_CHANNEL").strip() == b"stable", "Not stable")
    require("v" + version(tip) == tag, "Tag and VERSION differ")
    base = git("merge-base", head, tip).decode().strip()
    if base == tip:
        return git("rev-parse", head + "^{tree}").decode().strip(), False
    require(tuple(map(int, version(tip).split("."))) > tuple(map(int, version(head).split("."))),
            "Not a newer release")
    result = subprocess.run(["git", "merge-tree", "--write-tree", "--name-only", head, tip],
                            stdout=subprocess.PIPE, check=False)
    if result.returncode:
        print(result.stdout.decode(errors="replace").split("\n\n")[0][:2000])
        raise SystemExit("Merge conflict or merge failure. Main unchanged.")
    tree = result.stdout.decode().splitlines()[0]
    require(re.fullmatch("[0-9a-f]{40}", tree), "Invalid merge result")
    require(version(tree) == version(tip), "Unexpected merged version")
    guard(base, head, tree)
    return tree, True


if __name__ == "__main__":
    tag = sys.argv[1]
    require(re.fullmatch(r"v\d+\.\d+\.\d+", tag), "Unexpected tag")
    url = "https://github.com/javycoder/fnos_music_ext.git"
    git("fetch", "--no-tags", url, "refs/tags/" + tag + ":refs/sync/stable",
        "refs/heads/main:refs/sync/main")
    tip = git("rev-parse", "refs/sync/stable^{commit}").decode().strip()
    git("merge-base", "--is-ancestor", tip, "refs/sync/main")
    head = git("rev-parse", "HEAD").decode().strip()
    tree, changed = candidate(head, tip, tag)
    print(tag, tip, tree, "new" if changed else "already included")
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as out:
        print(f"tree={tree}\ntip={tip}\nchanged={str(changed).lower()}", file=out)
