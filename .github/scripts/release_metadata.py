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
    notes = f"""## Installation with your agent

Copy and paste into Hermes:

```text
Install Hermes BrainBro following https://raw.githubusercontent.com/{REPO}/{args.sha}/INSTRUCTION.md
```

## Manual installation

```sh
hermes plugins install {REPO} --ref {args.sha}
hermes plugins enable brainbro
```

Add `-p my-profile` after `hermes` to target a named profile.
Follow [INSTRUCTION.md](https://github.com/{REPO}/blob/{args.sha}/INSTRUCTION.md)
for configuration and verified activation.

## Upgrade or roll back a pinned install

```sh
hermes plugins install {REPO} --force --ref {args.sha}
```

Pinned installs remain pinned. Tracked Git installs with a trusted update feed
can use the native Hermes update commands. Restart the gateway or plugin host
after updating, and validate a fresh agent session before changing memory modes.

[Setup and Desktop instructions](https://github.com/{REPO}/blob/{args.sha}/README.md) ·
[Changelog](https://github.com/{REPO}/blob/{args.sha}/CHANGELOG.md)
"""
    (args.output / "release-notes.md").write_text(notes, encoding="utf-8")


if __name__ == "__main__":
    main()
