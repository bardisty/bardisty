"""Refresh the three latest public releases in the profile README."""

import html
import json
import os
from pathlib import Path
import re
from urllib.parse import quote
from urllib.request import Request, urlopen


README = Path(__file__).resolve().parents[1] / "README.md"
START = "<!-- releases:start -->"
END = "<!-- releases:end -->"
COUNT = 3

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
        repo["full_name"] for repo in pages("users/bardisty/repos")
        if not (repo["private"] or repo["fork"] or repo["archived"])
        and repo["full_name"] != "bardisty/bardisty"
    }
    if not repos:
        raise ValueError("No public repositories returned")
    repos.add("ymmv-fyi/ymmv")
    releases = []
    for repo in sorted(repos):
        for release in pages(f"repos/{repo}/releases"):
            if not release["draft"] and not release["prerelease"] and release["published_at"]:
                releases.append((repo, release))
    if len(releases) < COUNT:
        raise ValueError("Too few published releases to refresh the profile")
    # GitHub returns UTC timestamps. Tag order can differ from publication order.
    releases.sort(key=lambda item: item[1]["published_at"], reverse=True)
    return releases[:COUNT]


def summary(release, name):
    tag = release["tag_name"]
    title = (release["name"] or "").strip()
    for prefix in (name, tag, tag.removeprefix("v")):
        if title.casefold().startswith(prefix.casefold()):
            title = title[len(prefix):].lstrip(" :,-\u2013\u2014\u00b7")
    if title:
        return title
    # A version-only title can still have a useful first sentence in its notes.
    for line in (release.get("body") or "").splitlines():
        line = line.strip().removeprefix("- ").removeprefix("* ").strip("* ")
        if not line or line.startswith(("#", "<", "!", "[")) or "https://" in line:
            continue
        return re.split(r"\.(?:\s|$)", line.replace("**", ""), maxsplit=1)[0]
    return ""


def plain(text):
    text = re.sub(r"\s*[\u2014\u00b7|]\s*", ", ", text)
    text = html.escape(" ".join(text.split()), quote=False)
    return re.sub(r"([\\\[\]*_\x60~])", r"\\\1", text)


def entry(repo, release):
    tag = release["tag_name"]
    name = NAMES.get(repo, repo.split("/")[1])
    url = f"https://github.com/{repo}/releases/tag/{quote(tag, safe='')}"
    link = f"- [{plain(name)} {plain(tag)}]({url})"
    note = SUMMARIES.get((repo, tag)) or summary(release, name)
    if len(note) > 80:
        note = note[:80].rsplit(" ", 1)[0].rstrip(" ,.") + "…"
    return link + f"<br>\n  {plain(note)}" if note else link


def update(path=README):
    original = path.read_bytes().decode("utf-8")
    if original.count(START) != 1 or original.count(END) != 1 or original.index(END) < original.index(START):
        raise ValueError("Expected one ordered pair of release markers")
    before, _, rest = original.partition(START)
    _, _, after = rest.partition(END)
    block = "\n".join([START, *(entry(*item) for item in latest()), END])
    if "\r\n" in original:
        block = block.replace("\n", "\r\n")
    updated = before + block + after
    if updated != original:
        path.write_bytes(updated.encode("utf-8"))
        print("Updated the release list.")
    else:
        print("The release list is up to date.")


if __name__ == "__main__":
    update()
