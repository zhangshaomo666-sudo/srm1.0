"""Build the portable HTTP skill from an explicit, reviewed file manifest."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "skill"
REQUIRED_FILES = ("SKILL.md", "srm_query.py", "config.example.json")
OPTIONAL_FILES = ("references/cli.md",)


def build_package(output_dir: Path | str | None = None) -> Path:
    """Atomically write a deterministic ZIP; never include local configuration."""
    destination = Path(output_dir).resolve() if output_dir is not None else ROOT / "dist"
    manifest = list(REQUIRED_FILES)
    for relative in REQUIRED_FILES:
        if not (SKILL_DIR / relative).is_file():
            raise FileNotFoundError(f"Missing skill file: {relative}")
    manifest.extend(relative for relative in OPTIONAL_FILES if (SKILL_DIR / relative).is_file())
    for relative in manifest:
        source = SKILL_DIR / relative
        if source.is_symlink() or not source.resolve().is_relative_to(SKILL_DIR.resolve()):
            raise ValueError(f"Skill source must be a local regular file: {relative}")
    compile((SKILL_DIR / "srm_query.py").read_text(encoding="utf-8"), "srm_query.py", "exec")

    destination.mkdir(parents=True, exist_ok=True)
    archive_path = destination / "srm-skill.zip"
    descriptor, temporary_name = tempfile.mkstemp(prefix=".srm-skill-", suffix=".zip", dir=destination)
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            for relative in manifest:
                entry = ZipInfo(f"srm-skill/{relative}", date_time=(2026, 1, 1, 0, 0, 0))
                entry.compress_type = ZIP_DEFLATED
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                archive.writestr(entry, (SKILL_DIR / relative).read_bytes(), compresslevel=9)
        with ZipFile(temporary) as archive:
            damaged = archive.testzip()
            if damaged:
                raise ValueError(f"ZIP integrity check failed: {damaged}")
        os.replace(temporary, archive_path)
    finally:
        temporary.unlink(missing_ok=True)
    return archive_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Package the independent SRM HTTP skill")
    parser.add_argument("--output-dir", type=Path, help="Default: project dist/ directory")
    args = parser.parse_args()
    archive = build_package(args.output_dir)
    print(f"Built: {archive}")
    print(f"SHA256: {hashlib.sha256(archive.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
