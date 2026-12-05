import asyncio
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import pytest

from vfinance import _dnse
from vfinance._utils import HttpResponse


@pytest.mark.parametrize(
    ("kwargs", "expected_sizes"),
    [
        ({}, [20, 1]),
        ({"batch_size": 1}, [1] * 21),
        ({"batch_size": 8}, [8, 8, 5]),
        ({"batch_size": 50}, [21]),
        *[({"batch_size": value}, [20, 1]) for value in (None, False, True, 0, -1, 2.0, "2")],
    ],
)
def test_get_info_multi_uses_validated_batch_size(
    kwargs: dict[str, object], expected_sizes: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    transport = AsyncMock(return_value=HttpResponse(status=200, content='{"data": []}'))
    monkeypatch.setattr(_dnse._utils, "fetch_url_async", transport)
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    symbols = [f"S{i}" for i in range(21)]

    result = asyncio.run(_dnse.get_info_multi(symbols, **kwargs))

    batches = [
        parse_qs(urlsplit(request.args[0]).query)["symbol"][0].split(",") for request in transport.await_args_list
    ]
    assert [len(batch) for batch in batches] == expected_sizes
    assert [symbol for batch in batches for symbol in batch] == symbols
    assert result == {}
