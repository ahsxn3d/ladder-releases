#!/usr/bin/env python3
"""Re-apply the one-screen Ladder Lite download design on top of an updated
upstream lite/index.html, keeping that file's asset URLs, version and checksums.

Usage (from the repo root, /workspace/ladder-releases-ui):

    python3 apply.py lite/index.html
    python3 apply.py --upstream lite/index.html -t lite-ui/template.html -o lite/index.html

After lite-v1.0.2 (or any later Lite release) lands on origin/main:

    cd /workspace/ladder-releases-ui
    git checkout -- lite/index.html          # drop the local design only
    git pull --ff-only origin main           # pick up the new links/checksums
    python3 apply.py lite/index.html         # rewrite lite/index.html with this design
    # Do not push until Trade Desk confirms 1.0.2 is out.

This script never commits or pushes. It never reads or writes GH_TOKEN.
It does not touch index.html (full-app page), icon.png, or release assets.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_TEMPLATE = ROOT / "lite-ui" / "template.html"
DEFAULT_OUT = ROOT / "lite" / "index.html"

PLACEHOLDERS = (
    "VERSION",
    "VERSION_LABEL",
    "RELEASE_TAG",
    "RELEASE_URL",
    "PC_ZIP_URL",
    "PC_ZIP_NAME",
    "PC_ZIP_SHA",
    "PC_ZIP_META",
    "PC_ZIP_SIZE",
    "APK_URL",
    "APK_NAME",
    "APK_SHA",
    "APK_META",
    "APK_SIZE",
    "SHA256SUMS_URL",
)

DOWNLOAD_RE = re.compile(
    r"https://github\.com/ahsxn3d/ladder-releases/releases/download/"
    r"(?P<tag>lite-v[^/\"'\s]+)/(?P<name>[^/\"'\s]+)"
)
TAG_PAGE_RE = re.compile(
    r"https://github\.com/ahsxn3d/ladder-releases/releases/tag/(?P<tag>lite-v[^/\"'\s]+)"
)
SHA_RE = re.compile(r"\b([a-fA-F0-9]{64})\b")
META_RE = re.compile(
    r"Version\s+(?P<ver>[^\s<·]+)(?:\s*[·•]\s*(?P<size>\d+(?:\.\d+)?\s*(?:MB|KB)))?",
    re.I,
)
SIZE_RE = re.compile(r"\b(\d+(?:\.\d+)?\s*(?:MB|KB))\b", re.I)
VERSION_LABEL_RE = re.compile(r"\bLadder Lite(?:\s*[·•]\s*|\s+)(v?\d+\.\d+\.\d+[^\s<]*)", re.I)
JSON_BLOCK_RE = re.compile(
    r'<script[^>]*id=["\']release-meta["\'][^>]*>(.*?)</script>',
    re.I | re.S,
)
ATTR_RE = {
    "pc_zip_url": re.compile(r'id=["\']pc-zip-btn["\'][^>]*href=["\']([^"\']+)["\']', re.I),
    "apk_url": re.compile(r'id=["\']apk-btn["\'][^>]*href=["\']([^"\']+)["\']', re.I),
    "sha256sums_url": re.compile(r'id=["\']sha-sums["\'][^>]*href=["\']([^"\']+)["\']', re.I),
    "release_url": re.compile(r'id=["\']release-link["\'][^>]*href=["\']([^"\']+)["\']', re.I),
}
TEXT_ID_RE = {
    "version_label": "lite-version",
    "pc_zip_name": "pc-zip-name",
    "pc_zip_sha": "pc-zip-sha",
    "pc_zip_meta": "pc-zip-meta",
    "pc_zip_size": "pc-zip-size",
    "apk_name": "apk-name",
    "apk_sha": "apk-sha",
    "apk_meta": "apk-meta",
    "apk_size": "apk-size",
}


def _text_by_id(html: str, elem_id: str) -> str | None:
    m = re.search(
        rf'id=["\']{re.escape(elem_id)}["\'][^>]*>([^<]*)<',
        html,
        re.I,
    )
    if m:
        val = re.sub(r"\s+", " ", m.group(1)).strip()
        return val or None
    return None


def _href_by_id(html: str, elem_id: str) -> str | None:
    m = re.search(
        rf'id=["\']{re.escape(elem_id)}["\'][^>]*href=["\']([^"\']+)["\']',
        html,
        re.I,
    )
    if m:
        return m.group(1)
    m = re.search(
        rf'href=["\']([^"\']+)["\'][^>]*id=["\']{re.escape(elem_id)}["\']',
        html,
        re.I,
    )
    return m.group(1) if m else None


def _near_hash(html: str, token: str) -> str | None:
    idx = html.find(token)
    if idx < 0:
        return None
    window = html[max(0, idx - 400) : idx + len(token) + 800]
    found = SHA_RE.findall(window)
    return found[0].lower() if found else None


def _near_meta(html: str, token: str) -> tuple[str | None, str | None]:
    idx = html.find(token)
    if idx < 0:
        return None, None
    window = html[idx : idx + 900]
    m = META_RE.search(window)
    if m:
        return m.group("ver"), (m.group("size") or None)
    s = SIZE_RE.search(window)
    return None, (s.group(1) if s else None)


def _version_from_tag(tag: str) -> str:
    return re.sub(r"^lite-v", "", tag or "", flags=re.I)


def extract(html: str) -> dict:
    data: dict[str, str] = {}

    block = JSON_BLOCK_RE.search(html)
    if block:
        raw = block.group(1).strip()
        # Ignore an unfilled template JSON (still has {{...}}).
        if raw and "{{" not in raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    for k, v in parsed.items():
                        if isinstance(v, str) and v and "{{" not in v:
                            data[k] = v
            except json.JSONDecodeError:
                pass

    for key, rx in ATTR_RE.items():
        if key not in data:
            m = rx.search(html) or None
            if not m:
                # id may come after href
                alt = {
                    "pc_zip_url": "pc-zip-btn",
                    "apk_url": "apk-btn",
                    "sha256sums_url": "sha-sums",
                    "release_url": "release-link",
                }[key]
                href = _href_by_id(html, alt)
                if href:
                    data[key] = href
            else:
                data[key] = m.group(1)

    for key, elem_id in TEXT_ID_RE.items():
        if key not in data:
            val = _text_by_id(html, elem_id)
            if val and "{{" not in val:
                data[key] = val

    assets: dict[str, dict[str, str]] = {}
    for m in DOWNLOAD_RE.finditer(html):
        name, tag = m.group("name"), m.group("tag")
        url = m.group(0)
        kind = None
        if name.lower() == "sha256sums.txt":
            kind = "sums"
        elif name.lower().endswith(".zip"):
            kind = "zip"
        elif name.lower().endswith(".apk"):
            kind = "apk"
        if not kind:
            continue
        assets[kind] = {"url": url, "name": name, "tag": tag}

    if "pc_zip_url" not in data and "zip" in assets:
        data["pc_zip_url"] = assets["zip"]["url"]
    if "pc_zip_name" not in data and "zip" in assets:
        data["pc_zip_name"] = assets["zip"]["name"]
    if "apk_url" not in data and "apk" in assets:
        data["apk_url"] = assets["apk"]["url"]
    if "apk_name" not in data and "apk" in assets:
        data["apk_name"] = assets["apk"]["name"]
    if "sha256sums_url" not in data and "sums" in assets:
        data["sha256sums_url"] = assets["sums"]["url"]

    tag = data.get("release_tag")
    if not tag:
        for src in (
            assets.get("zip", {}).get("tag"),
            assets.get("apk", {}).get("tag"),
            assets.get("sums", {}).get("tag"),
        ):
            if src:
                tag = src
                break
        if not tag:
            m = TAG_PAGE_RE.search(html)
            if m:
                tag = m.group("tag")
        if not tag and data.get("release_url"):
            m = TAG_PAGE_RE.search(data["release_url"])
            if m:
                tag = m.group("tag")
    if tag:
        data["release_tag"] = tag
        data.setdefault("release_url", f"https://github.com/ahsxn3d/ladder-releases/releases/tag/{tag}")

    version = data.get("version")
    if not version:
        if tag:
            version = _version_from_tag(tag)
        elif data.get("version_label"):
            version = data["version_label"].lstrip("vV")
        else:
            m = VERSION_LABEL_RE.search(html)
            if m:
                version = m.group(1).lstrip("vV")
    if version:
        data["version"] = version
        data.setdefault("version_label", f"v{version.lstrip('vV')}")

    if "pc_zip_sha" not in data and data.get("pc_zip_name"):
        sha = _near_hash(html, data["pc_zip_name"]) or _near_hash(html, data.get("pc_zip_url", ""))
        if sha:
            data["pc_zip_sha"] = sha
    if "apk_sha" not in data and data.get("apk_name"):
        sha = _near_hash(html, data["apk_name"]) or _near_hash(html, data.get("apk_url", ""))
        if sha:
            data["apk_sha"] = sha
    if "pc_zip_sha" not in data or "apk_sha" not in data:
        # Last resort: hashes in document order on the current official page
        # (PC zip first, APK second). Skip any already assigned.
        shas = [s.lower() for s in SHA_RE.findall(html)]
        unused = [s for s in shas if s not in {data.get("pc_zip_sha"), data.get("apk_sha")}]
        if "pc_zip_sha" not in data and unused:
            data["pc_zip_sha"] = unused.pop(0)
        if "apk_sha" not in data and unused:
            data["apk_sha"] = unused.pop(0)

    if data.get("pc_zip_name") and ("pc_zip_meta" not in data or "pc_zip_size" not in data):
        ver, size = _near_meta(html, data["pc_zip_name"])
        if size:
            data.setdefault("pc_zip_size", size)
        if data.get("pc_zip_meta") is None or "pc_zip_meta" not in data:
            label_ver = ver or data.get("version") or ""
            size = data.get("pc_zip_size")
            if label_ver and size:
                data["pc_zip_meta"] = f"Version {label_ver} · {size}"
            elif size:
                data["pc_zip_meta"] = size
    if data.get("apk_name") and ("apk_meta" not in data or "apk_size" not in data):
        ver, size = _near_meta(html, data["apk_name"])
        if size:
            data.setdefault("apk_size", size)
        if "apk_meta" not in data:
            label_ver = ver or ""
            size = data.get("apk_size")
            if label_ver and size:
                data["apk_meta"] = f"Version {label_ver} · {size}"
            elif size:
                data["apk_meta"] = size

    # Split size out of meta if needed.
    if "pc_zip_size" not in data and data.get("pc_zip_meta"):
        m = SIZE_RE.search(data["pc_zip_meta"])
        if m:
            data["pc_zip_size"] = m.group(1)
    if "apk_size" not in data and data.get("apk_meta"):
        m = SIZE_RE.search(data["apk_meta"])
        if m:
            data["apk_size"] = m.group(1)

    return data


REQUIRED = (
    "version",
    "version_label",
    "release_tag",
    "release_url",
    "pc_zip_url",
    "pc_zip_name",
    "pc_zip_sha",
    "pc_zip_meta",
    "apk_url",
    "apk_name",
    "apk_sha",
    "apk_meta",
    "sha256sums_url",
)


def apply_template(template: str, data: dict) -> str:
    missing = [k for k in REQUIRED if not data.get(k)]
    if missing:
        raise SystemExit(
            "apply.py could not find these values in the upstream page: "
            + ", ".join(missing)
        )
    # Optional sizes default to empty (they already live in *_meta).
    data.setdefault("pc_zip_size", "")
    data.setdefault("apk_size", "")

    out = template
    # Longer keys first so VERSION does not eat VERSION_LABEL.
    for key in sorted(PLACEHOLDERS, key=len, reverse=True):
        out = out.replace("{{" + key + "}}", data[key.lower()])
    leftover = re.findall(r"\{\{[A-Z0-9_]+\}\}", out)
    if leftover:
        raise SystemExit("Unfilled placeholders remain: " + ", ".join(sorted(set(leftover))))
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("upstream", nargs="?", default=str(DEFAULT_OUT), help="Upstream lite/index.html (default: lite/index.html)")
    p.add_argument("-t", "--template", default=str(DEFAULT_TEMPLATE), help="Design template (default: lite-ui/template.html)")
    p.add_argument("-o", "--out", default=str(DEFAULT_OUT), help="Output path (default: lite/index.html)")
    p.add_argument("--dump", action="store_true", help="Print extracted values and exit")
    args = p.parse_args(argv)

    upstream = Path(args.upstream)
    template_path = Path(args.template)
    out_path = Path(args.out)

    if not upstream.is_file():
        raise SystemExit(f"Upstream page not found: {upstream}")
    if not template_path.is_file():
        raise SystemExit(f"Template not found: {template_path}")

    html = upstream.read_text(encoding="utf-8")
    data = extract(html)
    if args.dump:
        json.dump(data, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    # Read the full upstream first so in-place updates (same path) are safe.
    rendered = apply_template(template_path.read_text(encoding="utf-8"), data)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(rendered, encoding="utf-8")
    print(f"Wrote {out_path}  ({data.get('version_label')}  {data.get('release_tag')})")
    print(f"  PC  {data.get('pc_zip_name')}  {data.get('pc_zip_meta')}")
    print(f"  APK {data.get('apk_name')}  {data.get('apk_meta')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
