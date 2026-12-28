import os

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright


@pytest.fixture(scope="session")
def chromium() -> None:
    try:
        with sync_playwright() as playwright:
            playwright.chromium.launch().close()
    except PlaywrightError as error:
        reason = f"Chromium does not start; run `playwright install chromium`: {error.message.partition(chr(10))[0]}"
        if os.environ.get("CI"):
            pytest.fail(reason)
        pytest.skip(reason)
