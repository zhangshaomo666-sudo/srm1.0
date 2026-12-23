"""Independent FastAPI application factory; no import or database link to CRM."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from backend.api.routes import router
from backend.core.config import Settings, get_settings
from backend.core.database import create_db_engine, create_tables, make_session_factory


def create_app(settings: Settings | None = None):
    settings = settings or get_settings()
    engine = create_db_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(app):
        create_tables(engine)
        yield
        engine.dispose()

    app = FastAPI(title="独立供应商管理 SRM", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    @app.exception_handler(IntegrityError)
    async def constraint_conflict(_request: Request, _error: IntegrityError):
        # Never expose SQL, request data, or a conflicting private record.
        return JSONResponse(status_code=409, content={"detail": "数据冲突或关联约束不满足，请核对后重试"})

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "srm"}

    app.include_router(router)
    return app


app = create_app()
