"""Serve deterministic browser fixtures from a disposable SRM database.

Run from any directory with the repository's Python environment. This process
never reads or writes backend/srm.db and deliberately refuses production port
8001. Stop with Ctrl+C to dispose the engine and remove the temporary database.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import uvicorn

from backend.core.config import Settings
from backend.core.database import create_tables
from backend.app import create_app
from backend.seed_data import seed_database
from backend.core.product import read_template
from backend.core.template_install import install_template


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8002, help="Disposable backend port (default: 8002)")
    parser.add_argument("--general-template", action="store_true", help="Apply the enterprise template to the seeded fixture")
    args = parser.parse_args()
    if args.port == 8001 or not 1 <= args.port <= 65535:
        parser.error("Use a valid test port other than the real SRM service's 8001.")
    with TemporaryDirectory(prefix="srm-browser-test-") as temporary:
        database = Path(temporary) / "browser.db"
        settings = Settings(
            host="127.0.0.1", port=args.port,
            database_url=f"sqlite:///{database.as_posix()}", demo_auth_enabled=True,
            uploads_dir=Path(temporary) / "uploads", _env_file=None,
        )
        app = create_app(settings)
        @app.middleware("http")
        async def mark_disposable_database(request, call_next):
            response = await call_next(request)
            response.headers["X-SRM-Test-Database"] = "ephemeral"
            return response

        create_tables(app.state.engine)
        with app.state.session_factory() as session:
            seed_database(session)
        if args.general_template:
            product = read_template(ROOT / "templates" / "general_srm.yaml")
            product.features.enable_qualification_tracking = False
            product.features.enable_export = False
            product.features.enable_attachments = False
            install_template(app.state.engine, product, {
                "资质初审": "初步接洽", "打样评测": "评估询价", "商务议价": "评估询价",
                "合格准入": "合作准入", "观察整改": "评估询价", "冻结停用": "暂停合作",
            })
        print(f"Disposable SRM browser fixtures: http://127.0.0.1:{args.port}", flush=True)
        print("7 personnel + 1 read-only Skill identity / 150 suppliers / 450 items / 600 followups. Ctrl+C removes the temporary database.", flush=True)
        try:
            uvicorn.run(app, host=settings.host, port=settings.port, access_log=False)
        finally:
            app.state.engine.dispose()


if __name__ == "__main__":
    main()
