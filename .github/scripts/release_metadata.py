"""Generate the stable update feed and install notes for a verified Git revision."""

import argparse
import re
import tomllib
from datetime import UTC, datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
REPO = "ragnarok22/hermes-brainbro"
STABLE_VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    manifest = yaml.safe_load((ROOT / "plugin.yaml").read_text(encoding="utf-8"))
    version = project["version"]
    if not re.fullmatch(STABLE_VERSION, version):
        raise SystemExit("Only stable semantic versions are supported.")
    if args.tag != f"v{version}" or manifest["version"] != version:
        raise SystemExit("Tag, project and manifest versions must match.")
    floor = re.fullmatch(rf">=({STABLE_VERSION})", manifest.get("requires_hermes", ""))
    if not floor:
        raise SystemExit("Expected plugin.yaml requires_hermes to be a minimum stable version.")
    if (
        manifest.get("update_url")
        != f"https://github.com/{REPO}/releases/latest/download/latest.yml"
    ):
        raise SystemExit("Unexpected stable update feed URL.")
    if not re.fullmatch(r"[0-9a-f]{40}", args.sha):
        raise SystemExit("Expected a full lowercase Git commit SHA.")

    args.output.mkdir(parents=True, exist_ok=True)
    feed = {
        "version": version,
        "released": datetime.now(UTC).isoformat(),
        "min_hermes": floor[1],
        "artifacts": {"git": args.sha},
        "notes_url": f"https://github.com/{REPO}/releases/tag/{args.tag}",
    }
    (args.output / "latest.yml").write_text(yaml.safe_dump(feed, sort_keys=False), encoding="utf-8")
    docs = f"https://github.com/{REPO}/blob/{args.sha}"
    notes = f"""## Installation with your agent

Copy and paste into Hermes:

```text
Install the latest stable Hermes BrainBro with update checks. Ask before applying updates. Follow https://raw.githubusercontent.com/{REPO}/{args.sha}/INSTRUCTION.md
```

## Tracked Git installation

Add `-p my-profile` after `hermes` for a named profile. Check
`hermes plugins auto-update` and leave automatic installation off to
review each release.

For a new install, check the [stable feed]({manifest["update_url"]}) and
`git ls-remote https://github.com/{REPO}.git HEAD`. If both point to
`{args.sha}` ({args.tag}), run:

```sh
hermes plugins install {REPO} --no-enable
hermes plugins check-updates --json
```

Verify `current` and `latest` match that commit before running
`hermes plugins enable brainbro`. If the branch has moved ahead, use the
[verified tag instructions]({docs}/INSTRUCTION.md#install-from-a-release-tag).

## Already tracking releases?

Run `hermes plugins check-updates --json` and [review the proposed update]({docs}/README.md#updates)
before running `hermes plugins update brainbro`.
Restart the plugin host and verify in a fresh agent session.

## Already pinned?

Hermes skips checks for Git installs made with `--ref`.
[Switch to tracked updates]({docs}/INSTRUCTION.md#switch-from-a-pin-to-tracked-updates)
or keep the pin and explicitly move it to this release:

```sh
hermes plugins install {REPO} --force --ref {args.sha}
```

[Setup and Desktop instructions]({docs}/README.md) ·
[Changelog]({docs}/CHANGELOG.md)
"""
    (args.output / "release-notes.md").write_text(notes, encoding="utf-8")


if __name__ == "__main__":
    main()
