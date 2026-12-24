"""
One submission per idempotency key, however often the client sends it.

Also gives a claim back when the work it reserved does not happen.

A claim is written *before* the upload, so two concurrent requests carrying one
key cannot both proceed. That ordering is what makes the guarantee work, and it
is also what makes this necessary: if anything after the claim fails, the claim
has to go. Otherwise the client's retry is answered with the task id it
reserved, for a workflow that was never started, and they poll it for ever.

Only failures release it. A claim that survives is completed by the caller once
the workflow is genuinely running — so a completed claim is a promise that there
is something on the other end of that task id.
"""

import asyncio
import hashlib
from contextlib import asynccontextmanager

from data.database.submission_claims import IdempotencyStore, SubmissionClaim, get_store
from shared.config import Settings


async def claim_submission(
    key: str, uploads: list, values: dict[str, str], settings: Settings
) -> tuple[IdempotencyStore | None, SubmissionClaim | None]:
    """
    Reserves `key` for this request, or finds what an identical one reserved.

    Without a key there is nothing to claim. Raises IdempotencyConflict when the
    key was used for a different request.
    """
    if not key:
        return None, None

    store = get_store(settings.idempotency_path)
    fingerprint = await fingerprint_uploads(uploads, values)

    return store, await asyncio.to_thread(store.claim, key, fingerprint)


@asynccontextmanager
async def released_on_failure(store, key: str):
    """Removes `key` from `store` if the wrapped block raises."""
    try:
        yield
    except Exception:
        if store and key:
            await asyncio.to_thread(store.remove, key)
        raise


async def fingerprint_uploads(uploads: list, values: dict[str, str]) -> str:
    """Hash form values and upload bytes without consuming the upload streams."""
    digest = hashlib.sha256()
    for name, value in sorted(values.items()):
        digest.update(name.encode())
        digest.update(b"\0")
        digest.update(value.encode())
    for upload in uploads:
        digest.update((upload.filename or "").encode())
        digest.update(b"\0")
        while chunk := await upload.read(1024 * 1024):
            digest.update(chunk)
        await upload.seek(0)
    return digest.hexdigest()
