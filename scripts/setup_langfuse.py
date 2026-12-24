"""
Passwords and keys for the local Langfuse, and the settings that switch tracing on.

    uv run python scripts/setup_langfuse.py

Writes two git-ignored files: observability/.env for the containers, and the
LANGFUSE_* lines of the project's own .env. Nothing is printed but the file
names. Running it again changes nothing: a value that exists is kept, because
new passwords would lock the containers out of the data they already hold.
"""

import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB_PORT = "3100"


def read(path: Path) -> dict[str, str]:
    """KEY=value lines; quotes, blanks and comments aside."""
    if not path.is_file():
        return {}

    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    pairs = (line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))

    return {key.strip(): value.strip().strip("\"'") for key, value in pairs}


def add_missing(path: Path, wanted: dict[str, str], title: str) -> list[str]:
    """Fills in what is absent or empty, touching no other line. Returns the names it set."""
    present = read(path)
    missing = {key: value for key, value in wanted.items() if not present.get(key)}
    if not missing:
        return []

    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    # an empty "KEY=" further up would win or lose depending on who reads the file
    kept = [line for line in text.splitlines() if line.split("=", 1)[0].strip() not in missing]
    added = [f"{key}={value}" for key, value in missing.items()]
    separator = [""] if kept else []

    path.touch(mode=0o600)
    path.write_text("\n".join([*kept, *separator, f"# {title}", *added]) + "\n", encoding="utf-8")

    return list(missing)


def main(root: Path = ROOT) -> None:
    containers = root / "observability" / ".env"
    add_missing(
        containers,
        {
            "LANGFUSE_VERSION": "4.70.1",
            "CLICKHOUSE_VERSION": "25.12",
            "WEB_PORT": WEB_PORT,
            "LOGIN_EMAIL": "admin@legal-review.local",
            "LOGIN_PASSWORD": secrets.token_urlsafe(15),
            "PROJECT_PUBLIC_KEY": f"pk-lf-{secrets.token_hex(16)}",
            "PROJECT_SECRET_KEY": f"sk-lf-{secrets.token_hex(16)}",
            "NEXTAUTH_SECRET": secrets.token_hex(32),
            "SALT": secrets.token_hex(16),
            "ENCRYPTION_KEY": secrets.token_hex(32),
            "POSTGRES_PASSWORD": secrets.token_hex(16),
            "CLICKHOUSE_PASSWORD": secrets.token_hex(16),
            "REDIS_PASSWORD": secrets.token_hex(16),
            "MINIO_PASSWORD": secrets.token_hex(16),
        },
        "local Langfuse, written by scripts/setup_langfuse.py",
    )
    values = read(containers)
    changed = add_missing(
        root / ".env",
        {
            "LANGFUSE_ENABLED": "true",
            "LANGFUSE_HOST": f"http://127.0.0.1:{values['WEB_PORT']}",
            "LANGFUSE_PUBLIC_KEY": values["PROJECT_PUBLIC_KEY"],
            "LANGFUSE_SECRET_KEY": values["PROJECT_SECRET_KEY"],
        },
        "tracing, written by scripts/setup_langfuse.py",
    )

    print(f"passwords and the login: {containers}")
    print(f"set in .env: {', '.join(changed) or 'nothing, it was already there'}")
    print("start it: docker compose -f observability/docker-compose.yml up -d")


if __name__ == "__main__":
    main()
