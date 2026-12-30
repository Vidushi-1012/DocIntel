import os
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_BROWSER_E2E") != "1",
    reason="Set RUN_BROWSER_E2E=1 to run the live Playwright browser E2E suite.",
)


def test_browser_e2e():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import browser_e2e

    assert browser_e2e.run() == 0, browser_e2e.FAILURES
