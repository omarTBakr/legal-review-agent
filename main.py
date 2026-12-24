"""Entrypoint for the API: `uv run main.py`, or `uvicorn main:app`.

Kept at the project root so the working directory lands on sys.path; the
application itself is presentation/app.py.
"""

from presentation.app import app, main

__all__ = ["app", "main"]

if __name__ == "__main__":
    main()
