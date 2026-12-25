"""Start everything with one command: PostgreSQL, database migrations, API and worker.

uv run python scripts/dev.py [--host 127.0.0.1] [--port 8000] [--reload]
"""

import argparse
import sys
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
import local_postgres

from app.core.config import BACKEND_DIR, get_settings


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to allow other computers")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true", help="restart when the code changes")
    options = parser.parse_args()

    settings = get_settings()
    if options.host not in ("127.0.0.1", "localhost") and not settings.api_key:
        print("Warning: anyone on the network can read and delete documents. Set API_KEY in backend/.env.")
    if local_postgres.DATA.exists() and not local_postgres.is_running():
        local_postgres.start(make_url(settings.database_url))
    migrations = Config(BACKEND_DIR / "alembic.ini")
    command.upgrade(migrations, "head")

    print(f"API documentation: http://127.0.0.1:{options.port}/docs")
    uvicorn.run(
        "app.main:app",
        host=options.host,
        port=options.port,
        reload=options.reload,
        reload_dirs=[str(BACKEND_DIR / "app")] if options.reload else None,
        app_dir=str(BACKEND_DIR),
    )


if __name__ == "__main__":
    main()
