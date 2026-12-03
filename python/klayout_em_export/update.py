"""Check for Updates: is a newer release of the plug-in out?

The newest release is the latest GitHub release (its tag, vX.Y.Z) of the original repo: a release is tagged there and
then registered in KLayout's Salt Mine, which the package manager offers. The changes come from doc/CHANGES.md at
that tag. Nothing is installed here: a Salt Mine install updates through KLayout's package manager, and a development
checkout (a git clone linked into KLayout's salt folder) with git, never through the package manager, which deletes
the linked clone. KLayout removes .git when it installs a package, so .git in the package folder means a checkout.

Standard library only (urllib), no pya: runs in KLayout's Python and in plain Python for the tests. The request sends
nothing but the plug-in's name and version (User-Agent).
"""
import json
import os
import re
import urllib.request

from . import __version__

REPO = "VolkerMuehlhaus/klayout_em_export"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
CHANGES_URL = f"https://raw.githubusercontent.com/{REPO}/{{tag}}/doc/CHANGES.md"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
TIMEOUT = 10        # seconds per request: the check runs when asked, the user waits for it
CHANGES_LIMIT = 3000    # characters of change log shown


def parse_version(text):
    """(0, 5, 0) from '0.5.0' or 'v0.5.0', else None."""
    m = re.match(r"v?(\d+(?:\.\d+)*)$", (text or "").strip())
    return tuple(int(part) for part in m.group(1).split(".")) if m else None


def package_root():
    """The plug-in's package folder (grain.xml, python/, ...)."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def is_checkout(root=None):
    """Whether the plug-in runs from a git checkout (a development link) rather than a Salt Mine install."""
    return os.path.exists(os.path.join(root or package_root(), ".git"))


def _get(url, fetch=None):
    if fetch is not None:
        return fetch(url)
    request = urllib.request.Request(url, headers={"User-Agent": f"klayout_em_export/{__version__}",
                                                   "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read().decode("utf-8")


def changes_between(text, installed, latest):
    """The sections of a CHANGES.md text for the versions after installed up to latest (tuples), newest first:
    '## 0.6.0 (date)' headings; 'Next version' and older sections are left out."""
    out, keep = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            m = re.match(r"## v?(\d+(?:\.\d+)*)\b", line)
            version = parse_version(m.group(1)) if m else None
            keep = version is not None and installed < version <= latest
        elif line.startswith("# "):
            keep = False
        if keep:
            out.append(line)
    return "\n".join(out).strip()


class UpdateCheck:
    def __init__(self):
        self.installed = __version__
        self.latest = None          # version of the latest release, '0.6.0'
        self.tag = None             # its tag, 'v0.6.0'
        self.url = RELEASES_PAGE    # its release page
        self.changes = ""           # CHANGES.md sections after the installed version, up to the latest
        self.error = None           # why the check failed (no network, ...)
        self.checkout = is_checkout()

    @property
    def newer(self):
        """A newer release than the installed version exists."""
        a, b = parse_version(self.latest), parse_version(self.installed)
        return a is not None and b is not None and a > b

    @property
    def ahead(self):
        """The installed version is newer than the latest release (a development version)."""
        a, b = parse_version(self.latest), parse_version(self.installed)
        return a is not None and b is not None and b > a


def check(fetch=None):
    """UpdateCheck with the latest release; fetch(url) -> text replaces the network (tests)."""
    result = UpdateCheck()
    try:
        release = json.loads(_get(LATEST_URL, fetch))
        result.tag = release.get("tag_name")
        result.latest = (result.tag or "").lstrip("v") or None
        result.url = release.get("html_url") or RELEASES_PAGE
        if parse_version(result.latest) is None:
            result.error = f"the latest release has no version tag ({result.tag!r})"
            return result
    except Exception as e:      # noqa: BLE001 - no network, proxy, GitHub limits: say so, never fail
        result.error = f"{type(e).__name__}: {e}"
        return result
    if result.newer:
        try:
            text = changes_between(_get(CHANGES_URL.format(tag=result.tag), fetch),
                                   parse_version(result.installed), parse_version(result.latest))
            result.changes = text if len(text) <= CHANGES_LIMIT else text[:CHANGES_LIMIT].rsplit("\n", 1)[0] + "\n..."
        except Exception:       # noqa: BLE001 - the change log is extra: the release page has it
            pass
    return result


def plain(text):
    """Markdown of the change log as plain text for a message box: paragraphs unwrapped, no bold, links that are a
    sentence of their own ([Reference](...) after a full stop) left out, other links as their text."""
    lines, hard = [], True
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or hard or stripped.startswith(("#", "- ", "* ")) or not lines or not lines[-1]:
            lines.append(stripped)
        else:
            lines[-1] += " " + stripped
        hard = not stripped or line.endswith("  ") or stripped.startswith("#")
    out = []
    for line in lines:
        line = re.sub(r"(?<=[.!?:])(\s*(and\s+)?\[[^\]]+\]\([^)]+\),?)+$", "", line)
        out.append(re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line).replace("**", ""))
    return "\n".join(out).strip()


def how_to_update(result):
    """What to do to update, in one or two short sentences."""
    if result.checkout:
        return ("Development checkout: update it with git, not with the package manager (it would delete the "
                "checkout).")
    return "Update in Tools > Manage Packages, tab Update Packages, then restart KLayout."
