"""Refresh the profile README from GitHub and the public YMMV profile."""

import argparse
import html
import json
import os
from pathlib import Path
import re
from urllib.parse import quote
from urllib.request import Request, urlopen


README = Path(__file__).resolve().parents[1] / "README.md"
COUNT = 3
SETUP_KEYS = ("editor", "ai-tool", "terminal", "shell", "version-manager", "browser", "font", "os")

NAMES = {
    "bardisty/comfyui-filmcomp": "FilmComp",
    "bardisty/comfyui-minimax-h3-pro": "MiniMax H3 Pro",
    "bardisty/comfyui-open-h3-regenerate-2k": "Open H3 Regenerate 2K",
    "bardisty/comfyui-photo-finish": "Photo Finish",
    "bardisty/comfyui-topaz-api": "Topaz API",
    "ymmv-fyi/ymmv": "YMMV",
}

# Optional one-liners for releases whose titles need a little editing.
SUMMARIES = {
    ("bardisty/comfyui-minimax-h3-pro", "v0.11.0"): "Fix garbled video on GPUs with limited memory",
    ("bardisty/comfyui-open-h3-regenerate-2k", "v0.1.2"): "Faster decoding for long videos",
    ("bardisty/comfyui-filmcomp", "v0.10.0"): "Finish a shot in one node",
    ("bardisty/comfyui-topaz-api", "v0.3.0"): "Estimate credits and recover jobs",
}


def pages(endpoint):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "bardisty-profile"}
    if token := os.getenv("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    page = 1
    while True:
        url = f"https://api.github.com/{endpoint}?per_page=100&page={page}"
        with urlopen(Request(url, headers=headers), timeout=20) as response:
            items = json.load(response)
        if not isinstance(items, list):
            raise ValueError(f"Unexpected response from {endpoint}")
        yield from items
        if len(items) < 100:
            return
        page += 1


def latest():
    repos = {
        repo["full_name"]: repo.get("description") for repo in pages("users/bardisty/repos")
        if not (repo["private"] or repo["fork"] or repo["archived"])
        and repo["full_name"] != "bardisty/bardisty"
    }
    if not repos:
        raise ValueError("No public repositories returned")
    repos["ymmv-fyi/ymmv"] = "Publish and compare developer setups from the command line"
    releases = []
    for repo in sorted(repos):
        for release in pages(f"repos/{repo}/releases"):
            if not release["draft"] and not release["prerelease"] and release["published_at"]:
                releases.append((repo, release, repos[repo]))
    if len(releases) < COUNT:
        raise ValueError("Too few published releases to refresh the profile")
    # GitHub returns UTC timestamps. Tag order can differ from publication order.
    releases.sort(key=lambda item: item[1]["published_at"], reverse=True)
    return releases[:COUNT]


def notes_summary(body):
    """Prefer product changes over maintenance in GitHub-generated notes."""
    fallback = ""
    body = re.sub(r"<!--.*?-->|\x60{3}.*?\x60{3}", "", body, flags=re.S)
    for line in body.splitlines():
        line = line.strip().removeprefix("- ").removeprefix("* ").strip("* ")
        if not line or line.startswith(("#", "<", "!", "[")):
            continue
        line = re.sub(r"\s+by @\S+ in https?://\S+$", "", line)
        if re.search(r"https?://|^@\S+|^full changelog", line, re.I):
            continue
        line = line.replace("**", "").replace("\x60", "")
        line = re.split(r"\.(?:\s|$)", line, maxsplit=1)[0]
        prefix, sep, change = line.partition(": ")
        if sep and re.fullmatch(r"[a-z][\w(), -]*!?", prefix):
            kind = prefix.split("(")[0]
            if kind in ("ci", "deps", "test", "tests", "docs", "chore", "build"):
                if kind == "deps" or prefix.startswith("chore(deps"):
                    fallback = "Dependency updates"
                elif not fallback:
                    fallback = "Documentation updates" if kind == "docs" else "Project maintenance"
                continue
            if kind == "pricing" and change.startswith("add "):
                return "Pricing for " + change[4:]
            line = change.strip()
        if line:
            return line[0].upper() + line[1:]
    return fallback


def summary(release, name):
    tag = release["tag_name"]
    title = (release["name"] or "").strip()
    for prefix in (name, tag, tag.removeprefix("v")):
        if title.casefold().startswith(prefix.casefold()):
            title = title[len(prefix):].lstrip(" :,-\u2013\u2014\u00b7")
    if title:
        return title
    return notes_summary(release.get("body") or "")


def normalize(text):
    text = re.sub(r"\s*[\u2014\u00b7|]\s*", ", ", text)
    return " ".join(text.split())


def plain(text):
    text = html.escape(normalize(text), quote=False)
    return re.sub(r"([\\\[\]*_\x60~])", r"\\\1", text)


def entry(repo, release, description=None):
    tag = release["tag_name"]
    name = NAMES.get(repo, repo.split("/")[1])
    url = f"https://github.com/{repo}/releases/tag/{quote(tag, safe='')}"
    link = f"- [{plain(name)} {plain(tag)}]({url})"
    note = (
        SUMMARIES.get((repo, tag))
        or summary(release, name)
        or (description or "").strip()
        or "See release details"
    )
    if len(note) > 80:
        note = note[:80].rsplit(" ", 1)[0].rstrip(" ,.") + "…"
    return link + f"<br>\n  {plain(note)}"


def releases():
    return "\n".join(entry(*item) for item in latest())


def code_span(value):
    """Keep tool names literal, including any embedded Markdown."""
    value = normalize(value)
    fence = "`" * (1 + max((len(run) for run in re.findall(r"`+", value)), default=0))
    if value.startswith("`") or value.endswith("`"):
        value = f" {value} "
    return f"{fence}{value}{fence}"


def setup():
    request = Request(
        "https://ymmv.fyi/api/v1/u/bardisty",
        headers={"Accept": "application/json", "User-Agent": "bardisty-profile"},
    )
    with urlopen(request, timeout=20) as response:
        profile = json.load(response)
    if (
        not isinstance(profile, dict)
        or profile.get("schema_version") != 1
        or str(profile.get("handle")).casefold() != "bardisty"
        or not isinstance(profile.get("entries"), list)
    ):
        raise ValueError("Unexpected YMMV profile or schema")

    tools = {}
    for item in profile["entries"]:
        if not isinstance(item, dict) or not isinstance(item.get("key"), str):
            raise ValueError("Malformed YMMV entry")
        key = item["key"]
        if key in SETUP_KEYS:
            value = item.get("value")
            if not isinstance(value, str) or not value.strip() or key in tools:
                raise ValueError(f"Invalid or duplicate YMMV entry for {key}")
            tools[key] = code_span(value)
    if not tools:
        raise ValueError("No selected tools in the YMMV profile")
    labels = " ".join(tools[key] for key in SETUP_KEYS if key in tools)
    return f"**Currently using** {labels}\u2002[Full setup](https://ymmv.fyi/bardisty)"


SECTIONS = {"releases": releases, "setup": setup}


def update(path=README, section=None):
    original = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in original else "\n"
    # Require complete, non-overlapping blocks before replacing any content.
    pattern = r"^<!-- (releases|setup):(start|end) -->(?:\r?\n|\Z)"
    markers = list(re.finditer(pattern, original, re.M))
    expected = [(name, edge) for name in SECTIONS for edge in ("start", "end")]
    if [marker.groups() for marker in markers] != expected:
        raise ValueError("Expected one ordered pair of markers for each profile section")
    updated = original
    # Work backwards so the original offsets stay valid when updating both.
    for start, end in reversed(list(zip(markers[::2], markers[1::2]))):
        name = start.group(1)
        if section is not None and name != section:
            continue
        content = SECTIONS[name]().replace("\n", newline)
        updated = updated[:start.end()] + content + newline + updated[end.start():]
    if updated != original:
        path.write_bytes(updated.encode("utf-8"))
        print("Updated the profile README.")
    else:
        print("The profile README is up to date.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("section", nargs="?", choices=SECTIONS)
    update(section=parser.parse_args().section)
