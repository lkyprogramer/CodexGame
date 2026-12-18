#!/usr/bin/env python3
"""Verify or publish the portable subset of the Inkling research corpus."""
import argparse
from fnmatch import fnmatchcase
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

PACKAGE = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(root, patterns):
    files = {}
    used = set()

    def include(path, expected=None):
        if not path.resolve().is_relative_to(root) or not path.is_file():
            raise ValueError(f"Missing or outside corpus: {path}")
        key = path.relative_to(root)
        actual = digest(path)
        if expected is not None and actual != expected:
            raise ValueError(f"{key}: SHA-256 differs from its source manifest")
        files[key] = actual

    index = root / "papers/arxiv_index.json"
    include(index)
    paper_ids = {p["id"].split("v")[0] for p in read(index)}
    batches = sorted(p for p in (root / "snapshots").iterdir() if p.is_dir())
    if not batches:
        raise ValueError("Corpus contains no snapshots")
    for batch in batches:
        index = batch / "manifest.json"
        if not index.exists():
            index = batch / "receipt.json"
        include(index)
        data = read(index)
        receipts = data.get("receipts")
        if isinstance(receipts, list) and receipts:
            for entry in receipts:
                include(batch / entry["file"], entry["sha256"])
            for entry in data.get("attachments", []):
                path = batch / entry["file"]
                matched = {p for p in patterns if fnmatchcase(path.relative_to(root).as_posix(), p)}
                if path.parent == batch or matched:
                    include(path, entry["sha256"])
                    used.update(matched)
        elif isinstance(receipts, dict) and receipts:
            # The first batch records its receipt paths relative to the full corpus root.
            for entry in receipts.values():
                include(root / entry["path"], entry["sha256"])
        elif data.get("files_sha256"):
            for name, expected in data["files_sha256"].items():
                include(batch / name, expected)
        else:
            raise ValueError(f"{index}: expected a nonempty receipt list or file digest map")

        for paper in data.get("papers", []):
            if paper["id"].split("v")[0] not in paper_ids:
                raise ValueError(f"Paper missing from arXiv index: {paper['id']}")
            path = root / paper["path"] / "source-info.json"
            include(path, paper.get("metadata_sha256"))
            if read(path)["id"] != paper["id"]:
                raise ValueError(f"{path}: paper version mismatch")
        for model in data.get("rtaq_models_metadata_only", []):
            path = root / model["local_metadata"]
            include(path)
            metadata = read(path)
            if (model["repo"], model["revision"]) != (metadata["id"], metadata["revision"]):
                raise ValueError(f"{path}: model revision mismatch")
            include(path.parent / "manifest.json", metadata["downloaded"]["manifest.json"]["sha256"])

        # A new receipt at the top level must be registered before publication.
        for candidate in batch.glob("*.json"):
            if candidate.relative_to(root) not in files:
                raise ValueError(f"Unregistered receipt: {candidate}")
    if patterns - used:
        raise ValueError(f"Replay input patterns absent from manifests: {sorted(patterns - used)}")
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, default=PACKAGE, help="Lab package to verify or update")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sync-from", type=Path, metavar="CORPUS", help="copy registered evidence from the local archive")
    mode.add_argument("--compare-with", type=Path, metavar="CORPUS", help="detect new batches or changed source bytes")
    args = parser.parse_args()
    package = args.package.resolve()
    dest = package / "research/corpus"
    patterns = {line.strip() for line in (dest / "replay-inputs.txt").read_text().splitlines()
                if line.strip() and not line.lstrip().startswith("#")}
    source = args.sync_from or args.compare_with
    expected = None
    if source:
        source = source.resolve()
        expected = inventory(source, patterns)
        if args.sync_from:
            for rel, checksum in expected.items():
                target = dest / rel
                if not target.resolve().is_relative_to(dest):
                    raise ValueError(f"Destination outside publication directory: {rel}")
                if not target.is_file() or digest(target) != checksum:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source / rel, target)

    published = inventory(dest, patterns)
    if expected is not None and expected != published:
        diff = sorted(str(k) for k in expected.keys() | published.keys() if expected.get(k) != published.get(k))
        raise ValueError(f"Local corpus and publication differ: {diff}")
    for folder in ("papers", "snapshots"):
        for path in (dest / folder).rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts and path.relative_to(dest) not in published:
                raise ValueError(f"Unexpected file outside the published inventory: {path}")
    # The portable Lab can also be extracted on its own, without the two parent reports.
    for report in package.parent.glob("Inkling_4090_*.md"):
        for target in re.findall(r"\]\(([^)\s]+)\)", report.read_text()):
            if target.startswith(("https://", "http://", "#")):
                continue
            path = target.split("#", 1)[0]
            if "inkling-4090-research-corpus/" in path:
                raise ValueError(f"{report.name}: receipt link escapes the report repository: {path}")
            if "/research/corpus/" in path and not (report.parent / path).exists():
                raise ValueError(f"{report.name}: missing published evidence: {path}")
    print(f"PASS: {len(published)} corpus files, {sum(1 for p in (dest/'snapshots').iterdir() if p.is_dir())} snapshots")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(str(exc))
