# Plain Python test (also runs in KLayout batch mode): Check for Updates (update.py) without the network: the
# GitHub answers are replaced by a fake fetch. Newer, same and older releases, the change log sections shown, a
# failed request, and how to update for a development checkout and a Salt Mine install.
#   python tests/test_update.py
import json
import os
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "python"))
from klayout_em_export import __version__, update      # noqa: E402

failed = []


def check(ok, text):
    print("ok   " if ok else "FAIL ", text)
    if not ok:
        failed.append(text)


def bump(version, step):
    parts = list(update.parse_version(version))
    parts[1] += step
    if parts[1] < 0:
        parts[0], parts[1] = parts[0] - 1, 9
    return ".".join(map(str, parts))


NEWER, OLDER = bump(__version__, 1), bump(__version__, -1)
CHANGES = f"""# What's new

## Highlights

- something (0.1.0)

## Next version (not released yet)

### New

**Not released.**

## {NEWER} (1 January 2027)

### New

**A new thing.**
Text with a [link](REFERENCE.md).

## {__version__} (29 November 2026)

**Installed already.**
"""


def fake(tag, fail=False):
    def fetch(url):
        if fail:
            raise OSError("no network")
        if url == update.LATEST_URL:
            return json.dumps({"tag_name": tag, "html_url": f"https://github.com/{update.REPO}/releases/tag/{tag}"})
        if url == update.CHANGES_URL.format(tag=tag):
            return CHANGES
        raise AssertionError(f"unexpected URL {url}")
    return fetch


check(update.parse_version("v0.5.0") == (0, 5, 0) and update.parse_version("0.10.2") == (0, 10, 2)
      and update.parse_version("latest") is None, "parse_version")

r = update.check(fake(f"v{NEWER}"))
check(r.error is None and r.newer and not r.ahead and r.latest == NEWER and r.tag == f"v{NEWER}",
      f"newer release found: {r.latest} (installed {r.installed})")
check("A new thing" in r.changes and "Installed already" not in r.changes and "Not released" not in r.changes,
      "change log: only the sections after the installed version, up to the release")
check(update.plain(r.changes).count("**") == 0 and "Text with a link." in update.plain(r.changes),
      "plain text: no bold, links as their text")
check(r.url.endswith(f"/releases/tag/v{NEWER}"), f"release page: {r.url}")

r = update.check(fake(f"v{__version__}"))
check(r.error is None and not r.newer and not r.ahead and r.changes == "", "same version: up to date")

r = update.check(fake(f"v{OLDER}"))
check(r.error is None and not r.newer and r.ahead, f"installed {__version__} ahead of the release {OLDER}")

r = update.check(fake("nightly"))
check(r.error is not None and not r.newer, f"a tag without a version: {r.error}")

r = update.check(fake("", fail=True))
check(r.error is not None and "no network" in r.error and not r.newer, f"no network: {r.error}")

r = update.check(fake(f"v{NEWER}"))
check(update.is_checkout(ROOT) == os.path.exists(os.path.join(ROOT, ".git")), "a git checkout is recognized")
r.checkout = True
check("git" in update.how_to_update(r) and "package manager" in update.how_to_update(r),
      "checkout: update with git, not the package manager")
r.checkout = False
check("Manage Packages" in update.how_to_update(r), "Salt Mine install: the package manager")

print("FAILED:" if failed else "all passed", len(failed))
sys.exit(1 if failed else 0)
