#!/usr/bin/env python

import argparse
import json
import logging
import os
import subprocess
from functools import cache
from pathlib import Path

import requests

logger = logging.getLogger("update-linux-surface")


METADATA = Path(__file__).parent / "surface-kernel/linux-surface.json"


def configure_logging():
    format_ = '%(asctime)s %(levelname)-8.8s [%(name)s:%(lineno)s] %(message)s'
    formatter = logging.Formatter(format_)
    handler = logging.StreamHandler()
    handler.setFormatter(formatter)
    handler.setLevel(logging.INFO)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def prefetch_git(owner, repo, ref):
    url = f"https://github.com/{owner}/{repo}"
    result = subprocess.run(
        ["nix", "run", "nixpkgs#nix-prefetch-git", "--", url, "--rev", ref],
        check=True,
        stdout=subprocess.PIPE,
    )
    return json.loads(result.stdout.decode("utf-8"))


def parse_args():
    parser = argparse.ArgumentParser()
    parser.set_defaults(
        func=lambda *args: parser.error("No command selected"),
    )
    subparsers = parser.add_subparsers()
    ci = subparsers.add_parser(
        "ci",
        help="Update all sources according to their current upstreams",
    )
    ci.set_defaults(
        func=update_ci,
        owner=None,
        repo=None,
        ref=None,
    )

    release = subparsers.add_parser(
        "update-release",
        help="Update the linux-surface kernel patch source for a specific release",
    )
    release.set_defaults(func=update_release)
    release.add_argument(
        "--owner",
        help="Override the repository owner to update from",
    )
    release.add_argument(
        "--repo",
        help="Override the repository name to update from",
    )
    release.add_argument(
        "--ref",
        help="Override the ref to update from",
    )
    release.add_argument(
        "release",
        help="Linux kernel release (e.g. 6.18 or 7.3, etc)",
    )

    reset = subparsers.add_parser(
        "reset",
        help="Reset all patch sources to upstream linux-surface master",
    )
    reset.set_defaults(
        func=update_reset,
        owner="linux-surface",
        repo="linux-surface",
        ref="refs/heads/master",
    )

    return parser.parse_args()


def update_kernel(ns, meta):
    owner = ns.owner or meta["owner"]
    repo = ns.repo or meta["repo"]
    ref = ns.ref or meta["upstream-fetch-ref"]
    current_rev = meta["rev"]
    current_hash = meta["hash"]
    if not ref.startswith("refs/"):
        ref = f"refs/heads/{ref}"

    update = prefetch_git(owner, repo, ref)
    new_rev = update["rev"]
    new_hash = update["hash"]

    if new_rev == current_rev and new_hash == current_hash:
        logger.info("No changes to %s/%s %s", owner, repo, ref)
        return meta
    elif new_rev != current_rev and new_hash == current_hash:
        logger.error("%s/%s %s: Revision changed without a hash change",
                     owner, repo, ref)
        exit(1)
    elif new_rev == current_rev and new_hash != current_hash:
        logger.error("%s/%s %s: Hash changed without a revision change",
                     owner, repo, ref)
        exit(1)

    return {
        "upstream-fetch-ref": ref,
        "owner": owner,
        "repo": repo,
        "rev": new_rev,
        "hash": new_hash,
    }


def write_metadata(old_value, new_value):
    if old_value != new_value:
        tmp = METADATA.with_suffix('.json.tmp')
        tmp.write_text(f"{json.dumps(new_value, indent=2)}\n")
        tmp.rename(METADATA)
    else:
        logger.info("No changes detected")


def kernel_releases():
    return json.loads(Path("kernels.json").read_text())["versions"]


@cache
def files_in_diff(owner, repo, old_rev, new_rev):
    api_root = f"https://api.github.com/repos/{owner}/{repo}"
    api_url = f"{api_root}/compare/{old_rev}...{new_rev}"

    headers = {"Accept": "application/vnd.github+json"}

    token = os.getenv("GITHUB_TOKEN")
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"

    resp = requests.get(api_url, headers=headers)
    resp.raise_for_status()

    data = resp.json()
    return [file["filename"] for file in data["files"]]


def revisions_changed(old_meta, new_meta, release):
    if (
            old_meta["owner"] != new_meta["owner"] or
            old_meta["repo"] != new_meta["repo"]
    ):
        return True

    owner = old_meta["owner"]
    repo = old_meta["repo"]
    old_rev = old_meta["rev"]
    new_rev = new_meta["rev"]
    return any(f.startswith(f"patches/{release}/")
               for f in files_in_diff(owner, repo, old_rev, new_rev))


def check_patches_changed(old_metadata, new_metadata):
    release_numbers = set(kernel_releases())

    old_pinned_releases = set(old_metadata.keys()) - {"base"}
    new_pinned_releases = set(new_metadata.keys()) - {"base"}
    pinned_releases = old_pinned_releases | new_pinned_releases

    if any(
            revisions_changed(
                old_metadata["base"],
                new_metadata["base"],
                release,
            )
            for release in (release_numbers - pinned_releases)
    ):
        return True

    changed_pinned_releases = old_pinned_releases.intersection(
        new_pinned_releases)

    if changed_pinned_releases != pinned_releases:
        return True

    if any(
            revisions_changed(
                old_metadata[release],
                new_metadata[release],
                release,
            )
            for release in changed_pinned_releases
    ):
        return True

    return False


def update_ci(ns, metadata):
    new_metadata = {
        version: update_kernel(ns, meta)
        for version, meta in metadata.items()
    }

    if check_patches_changed(metadata, new_metadata):
        write_metadata(metadata, new_metadata)
    else:
        logger.info("Patches have not changed between revisions")


def sort_releases(*releases):
    _releases = set(releases) - {"base"}
    return ["base"] + [r[-1] for r in sorted(([int(i) for i in r.split(".")], r) for r in _releases)]


def update_release(ns, metadata):
    if ns.release in metadata:
        new_metadata = {
            version: update_kernel(ns, meta) if version == ns.release else meta
            for version, meta in metadata.items()
        }
    else:
        releases = sort_releases(ns.release, *metadata.keys())
        new_metadata = {
            version: update_kernel(ns, metadata["base"])
            if version == ns.release else metadata[version]
            for version in releases
        }
    write_metadata(metadata, new_metadata)


def update_reset(ns, metadata):
    new_metadata = {
        "base": update_kernel(ns, metadata["base"]),
    }
    write_metadata(metadata, new_metadata)


def main():
    configure_logging()
    ns = parse_args()
    metadata = json.loads(METADATA.read_text())
    ns.func(ns, metadata)


if __name__ == '__main__':
    main()
