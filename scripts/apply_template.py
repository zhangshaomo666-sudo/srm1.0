"""Validate or install a product template against an explicitly selected SQLite file."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.core.database import create_db_engine
from backend.core.product import DEFAULT_TEMPLATE, read_template, unique_json
from backend.core.template_install import install_template


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DEFAULT_TEMPLATE, help="YAML/JSON template")
    parser.add_argument("--database", type=Path, required=True, help="Explicit SQLite file (existing or new)")
    parser.add_argument("--dry-run", action="store_true", help="Validate schema and mapping, then roll back")
    parser.add_argument("--stage-map", default="{}", metavar="JSON", help="JSON object or path to a UTF-8 JSON file")
    args = parser.parse_args()
    engine = None
    try:
        product = read_template(args.file)
        raw = args.stage_map if args.stage_map.lstrip().startswith("{") else Path(args.stage_map).read_text(encoding="utf-8-sig")
        stage_map = json.loads(raw, object_pairs_hook=unique_json)
        if not isinstance(stage_map, dict) or not all(isinstance(key, str) and isinstance(value, str) for key, value in stage_map.items()):
            raise ValueError("--stage-map 必须为阶段代码到阶段代码的 JSON 对象")
        # A dry run against a missing database must not create a file.
        url = "sqlite:///:memory:" if args.dry_run and not args.database.exists() else f"sqlite:///{args.database.resolve().as_posix()}"
        engine = create_db_engine(url)
        result = install_template(engine, product, stage_map, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (ValueError, OSError) as error:
        parser.exit(2, f"{error}\n")
    except Exception as error:
        parser.exit(2, f"无法应用模板（{type(error).__name__}），事务已回滚。\n")
    finally:
        if engine:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
