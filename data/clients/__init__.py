"""Clients of the services this project talks to.

Models sit behind an interface: depend on that and get a concrete object from
the factory; nothing outside this package should import a vendor client.

    from data.clients.llm import get_llm

    advice = await get_llm().complete_json(prompt, pdf_key=...)
"""
