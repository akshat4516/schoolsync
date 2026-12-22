"""python -m app"""
import uvicorn

from app.config import Settings
from app.main import create_app

if __name__ == "__main__":
    settings = Settings()
    # Our middleware logs each request, so uvicorn's own access log is off.
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_config=None, access_log=False)
