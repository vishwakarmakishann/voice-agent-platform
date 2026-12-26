from __future__ import annotations

import warnings

from voice_platform.providers import PLUGIN_MODULES
from voice_platform.providers.warmup import _WARMERS, warm_providers


def test_warm_up_closes_what_it_opens_and_skips_providers_without_costs() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", ResourceWarning)  # an unclosed client fails the test
        warm_providers(["google", "groq", "deepgram", "deepgram"])


def test_only_registered_providers_have_warmers() -> None:
    assert set(_WARMERS) <= set(PLUGIN_MODULES)
