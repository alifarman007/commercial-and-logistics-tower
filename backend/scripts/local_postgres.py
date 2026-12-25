"""Run PostgreSQL for this project natively on Windows: no Docker, no installer, no admin rights.

    uv run python scripts/local_postgres.py setup    download once, create the database, start it
    uv run python scripts/local_postgres.py start    start it again, e.g. after a reboot
    uv run python scripts/local_postgres.py stop
    uv run python scripts/local_postgres.py status

Everything lives in ``backend/.local/postgres``. User, password, port and database name are taken
from DATABASE_URL, so there is one place to configure them. If you already have a PostgreSQL
server, point DATABASE_URL at it and ignore this script.
"""

import argparse
import asyncio
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

import asyncpg
from sqlalchemy.engine import URL, make_url

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.config import BACKEND_DIR, get_settings

ARCHIVE = "postgresql-18.7-4-windows-x64-binaries.zip"
DOWNLOAD_URL = f"https://get.enterprisedb.com/postgresql/{ARCHIVE}"
SHA256 = "c9bf7cec5fc3943bd89a3212db22d23394b1b14fa021432395bd1cbd05e77347"
# The archive also holds pgAdmin, docs and headers: 900 MB that a server does not need.
NEEDED = ("pgsql/bin/", "pgsql/lib/", "pgsql/share/")

HOME = BACKEND_DIR / ".local" / "postgres"
BIN = HOME / "pgsql" / "bin"
DATA = HOME / "data"
LOG = HOME / "server.log"
SUPERUSER = "postgres"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", choices=("setup", "start", "stop", "status"))
    command = parser.parse_args().command
    if sys.platform != "win32":
        sys.exit("This script is for Windows. Use your system's PostgreSQL and set DATABASE_URL.")
    url = make_url(get_settings().database_url)
    if url.host not in ("localhost", "127.0.0.1"):
        sys.exit(f"DATABASE_URL points to {url.host}, not to this computer. Nothing to do.")
    {"setup": setup, "start": start, "stop": stop, "status": status}[command](url)


def setup(url: URL) -> None:
    install_binaries()
    create_cluster()
    start(url)
    asyncio.run(create_role_and_databases(url))
    print(f"PostgreSQL is ready: database '{url.database}' on port {url.port or 5432}")


def install_binaries() -> None:
    if (BIN / "postgres.exe").exists():
        return
    archive = BACKEND_DIR / ".local" / "downloads" / ARCHIVE
    if not archive.exists():
        archive.parent.mkdir(parents=True, exist_ok=True)
        print("Downloading PostgreSQL 18.7 (390 MB, once)...")
        partial = archive.with_suffix(".part")
        urllib.request.urlretrieve(DOWNLOAD_URL, partial)
        partial.replace(archive)
    with archive.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if digest != SHA256:
        archive.unlink()
        sys.exit("The downloaded archive is damaged and was removed. Run setup again.")
    print("Unpacking...")
    unpacked = HOME / "unpacking"
    for leftover in (unpacked, HOME / "pgsql"):  # from a setup that was interrupted
        shutil.rmtree(leftover, ignore_errors=True)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(unpacked, [name for name in bundle.namelist() if name.startswith(NEEDED)])
    # Moved into place in one step, so half an installation is never mistaken for a whole one.
    (unpacked / "pgsql").replace(HOME / "pgsql")
    unpacked.rmdir()


def create_cluster() -> None:
    if (DATA / "PG_VERSION").exists():
        return
    # The superuser password is random and kept beside the data; the app never uses that account.
    password_file = HOME / "superuser-password.txt"
    password_file.write_text(os.urandom(24).hex(), encoding="ascii")
    run(
        BIN / "initdb.exe",
        *("-D", DATA, "-U", SUPERUSER, "-A", "scram-sha-256", f"--pwfile={password_file}"),
        # C.UTF-8 behaves the same on every machine and stores every language.
        *("-E", "UTF8", "--locale-provider=builtin", "--builtin-locale=C.UTF-8", "--locale=C"),
    )


def start(url: URL) -> None:
    if not (DATA / "PG_VERSION").exists():
        sys.exit("PostgreSQL is not set up yet. Run: uv run python scripts/local_postgres.py setup")
    if is_running():
        print("PostgreSQL is already running")
        return
    options = f"-p {url.port or 5432} -c listen_addresses=127.0.0.1"
    run(BIN / "pg_ctl.exe", "start", "-w", "-D", DATA, "-l", LOG, "-o", options)
    print(f"PostgreSQL started on port {url.port or 5432}")


def stop(_: URL) -> None:
    if is_running():
        run(BIN / "pg_ctl.exe", "stop", "-w", "-m", "fast", "-D", DATA)
        print("PostgreSQL stopped")
    else:
        print("PostgreSQL is not running")


def status(_: URL) -> None:
    print("running" if is_running() else "stopped")


def is_running() -> bool:
    if not (BIN / "pg_ctl.exe").exists():
        return False
    return subprocess.run([BIN / "pg_ctl.exe", "status", "-D", DATA], capture_output=True).returncode == 0


def run(*command: str | Path) -> None:
    """Run a PostgreSQL tool and stop with its own words if it fails.

    Output goes to a file, not a pipe: the server started by pg_ctl inherits the handle and would
    keep a pipe open forever.
    """
    with tempfile.TemporaryFile() as output:
        code = subprocess.run([str(part) for part in command], stdout=output, stderr=output).returncode
        if code:
            output.seek(0)
            sys.exit(f"{Path(command[0]).name} failed:\n{output.read().decode(errors='replace')}\nLog: {LOG}")


async def create_role_and_databases(url: URL) -> None:
    """Create the application's account, its database, and a separate database for the tests."""
    connection = await asyncpg.connect(
        host="127.0.0.1",
        port=url.port or 5432,
        user=SUPERUSER,
        password=(HOME / "superuser-password.txt").read_text(encoding="ascii"),
        database="postgres",
    )
    try:
        quote = "SELECT quote_ident($1), quote_literal($2)"
        role, password = await connection.fetchrow(quote, url.username, url.password or "")
        exists = await connection.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", url.username)
        await connection.execute(f"{'ALTER' if exists else 'CREATE'} ROLE {role} LOGIN PASSWORD {password}")
        for name in (url.database, f"{url.database}_test"):
            if not await connection.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", name):
                database = await connection.fetchval("SELECT quote_ident($1)", name)
                await connection.execute(f"CREATE DATABASE {database} OWNER {role}")
    finally:
        await connection.close()


if __name__ == "__main__":
    main()
