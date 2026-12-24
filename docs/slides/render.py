"""Rebuild the three slide PNGs and the PDF from slides.html (needs Google Chrome)."""

import pathlib

from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).parent

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    # light, because the logo mark follows the colour scheme and these slides are white
    page = browser.new_context(viewport={"width": 1080, "height": 1350}, color_scheme="light").new_page()
    page.goto(f"file://{HERE}/slides.html")
    page.wait_for_timeout(2500)  # the web fonts

    for number, slide in enumerate(page.locator(".slide").all(), start=1):
        slide.screenshot(path=str(HERE / f"slide-{number}.png"))

    page.pdf(
        path=str(HERE / "overall-flow.pdf"),
        width="1080px",
        height="1350px",
        print_background=True,
        margin={"top": "0", "bottom": "0", "left": "0", "right": "0"},
    )
    browser.close()
