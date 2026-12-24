"""Lets the package be run directly:

python -m business.workers.legal_advice_worker
"""

import asyncio

from business.workers.legal_advice_worker.legal_advice_worker import run_legal_advice_worker

if __name__ == "__main__":
    asyncio.run(run_legal_advice_worker())
