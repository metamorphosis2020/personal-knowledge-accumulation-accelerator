"""Create a local Compose environment with independently generated secrets."""
import argparse
import os
import secrets
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=8788, type=int, help="HTTP port on the local host")
    arguments = parser.parse_args()
    if not 1 <= arguments.port <= 65535:
        parser.error("port must be between 1 and 65535")
    path = Path(__file__).resolve().parents[1] / ".env"
    settings = {
        "POSTGRES_PASSWORD": secrets.token_urlsafe(32),
        "SECRET_KEY": secrets.token_urlsafe(48),
        "APP_PASSWORD": secrets.token_urlsafe(24),
        "HOST_PORT": arguments.port,
    }
    try:
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as output:
            output.writelines(f"{name}={value}\n" for name, value in settings.items())
    except FileExistsError:
        parser.exit(1, "A local .env already exists. Its contents were kept.\n")
    print("Created a private .env. Read APP_PASSWORD locally for the initial admin login.")


if __name__ == "__main__":
    main()
