from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import logs
from app.api import problems
from app.api.middleware import TenantGate
from app.api.routes import router
from app.config import Settings
from app.db.pool import create_pool
from app.worker import Worker


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    logs.configure(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.pool = create_pool(settings.database_url, settings.pool_size)
        app.state.pool.open(wait=True)
        app.state.worker = Worker(settings.database_url, settings.worker_threads, settings.replaced_build_grace_seconds)
        app.state.worker.start()
        yield
        app.state.worker.stop()
        app.state.pool.close()

    app = FastAPI(title="SchoolSync", version="1.0.0", lifespan=lifespan)
    problems.register(app)
    app.include_router(router)
    app.add_middleware(TenantGate, api_keys=settings.load_api_keys())
    return app
