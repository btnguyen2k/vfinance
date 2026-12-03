import asyncio
import json
import logging
from unittest.mock import AsyncMock, Mock

import pytest

from vfinance import _cache, sectors
from vfinance._utils import HttpResponse


@pytest.fixture(autouse=True)
def reset_cache_domains(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_cache, "_domains", {})


@pytest.fixture
def sector_lookup(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    monkeypatch.setattr(
        sectors._dnse,
        "DNSE_GICS_SECTORS",
        {
            "NG\u00c2N H\u00c0NG": "ngan-hang",
            "B\u1ea4T \u0110\u1ed8NG S\u1ea2N": "quan-ly-va-phat-trien-bat-dong-san",
        },
    )
    lookup = AsyncMock(return_value=["BID", "ACB"])
    monkeypatch.setattr(sectors._dnse, "get_sector_members", lookup)
    return lookup


@pytest.mark.parametrize(
    ("sector", "slug"),
    [
        ("ng\u00e2n h\u00e0ng", "ngan-hang"),
        (" NG\u00c2N,  H\u00c0NG! ", "ngan-hang"),
        ("Ng\u00e2n\u2014H\u00e0ng", "ngan-hang"),
        (" NGAN-HANG ", "ngan-hang"),
        ("\tNgan__+ / Hang.\n", "ngan-hang"),
        (
            "b\u1ea5t \u0111\u1ed9ng s\u1ea3n",
            "quan-ly-va-phat-trien-bat-dong-san",
        ),
        (
            " QUAN.LY_VA / PHAT TRIEN--BAT DONG SAN ",
            "quan-ly-va-phat-trien-bat-dong-san",
        ),
    ],
)
def test_get_sector_members_shares_cache_for_normalized_names_and_slugs(
    sector: str, slug: str, sector_lookup: AsyncMock
) -> None:
    sector_lookup.return_value = [" HOSE:bid ", "acb.vn", "upcom:abc.z"]

    for value in [sector, slug]:
        result = asyncio.run(sectors.get_sector_members(value, unrelated=True))
        assert result == ["BID", "ACB", "ABC.Z"]
        assert result is not sector_lookup.return_value

    sector_lookup.assert_awaited_once_with(slug)


@pytest.mark.parametrize(
    ("sector_definitions", "expected"),
    [
        (
            {
                "NG\u00c2N H\u00c0NG": "ngan-hang",
                "B\u1ea4T \u0110\u1ed8NG S\u1ea2N": "quan-ly-va-phat-trien-bat-dong-san",
            },
            {
                "ngan-hang": "NG\u00c2N H\u00c0NG",
                "quan-ly-va-phat-trien-bat-dong-san": "B\u1ea4T \u0110\u1ed8NG S\u1ea2N",
            },
        ),
        ({}, {}),
    ],
)
def test_get_sector_list_returns_independent_slug_to_name_mappings(
    sector_definitions: dict[str, str], expected: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sectors._dnse, "DNSE_GICS_SECTORS", sector_definitions)

    result = asyncio.run(sectors.get_sector_list())

    assert result == expected
    result.clear()
    result["custom-slug"] = "Custom sector"
    assert asyncio.run(sectors.get_sector_list()) == expected


def test_get_sector_members_prefers_a_matching_name_over_a_slug(
    monkeypatch: pytest.MonkeyPatch, sector_lookup: AsyncMock
) -> None:
    monkeypatch.setattr(
        sectors._dnse,
        "DNSE_GICS_SECTORS",
        {"BANKING": "ngan-hang", "OTHER": "banking"},
    )

    assert asyncio.run(sectors.get_sector_members("banking")) == ["BID", "ACB"]
    sector_lookup.assert_awaited_once_with("ngan-hang")


def test_get_sector_members_refreshes_after_seven_days(
    monkeypatch: pytest.MonkeyPatch, sector_lookup: AsyncMock
) -> None:
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(_cache, "monotonic", clock)
    sector_lookup.side_effect = [["BID"], ["BID", "CTG"]]

    assert asyncio.run(sectors.get_sector_members("ng\u00e2n h\u00e0ng")) == ["BID"]
    clock.return_value = 100.0 + 604799
    assert asyncio.run(sectors.get_sector_members("NGAN HANG")) == ["BID"]
    clock.return_value = 100.0 + 604800
    assert asyncio.run(sectors.get_sector_members("ngan-hang")) == ["BID", "CTG"]

    assert sector_lookup.await_count == 2


def test_get_sector_members_keeps_each_sector_separate(
    sector_lookup: AsyncMock,
) -> None:
    sector_lookup.side_effect = [["BID"], ["VIC"]]

    for sector, expected in [
        ("ngan-hang", ["BID"]),
        ("b\u1ea5t \u0111\u1ed9ng s\u1ea3n", ["VIC"]),
        ("NG\u00c2N H\u00c0NG", ["BID"]),
        ("quan-ly-va-phat-trien-bat-dong-san", ["VIC"]),
    ]:
        assert asyncio.run(sectors.get_sector_members(sector)) == expected

    assert sector_lookup.await_count == 2


def test_get_sector_members_returns_lists_independent_of_the_cache(
    sector_lookup: AsyncMock,
) -> None:
    first = asyncio.run(sectors.get_sector_members("ngan-hang"))
    first.clear()
    second = asyncio.run(sectors.get_sector_members("NGAN HANG"))
    second.append("CTG")

    assert asyncio.run(sectors.get_sector_members("ng\u00e2n h\u00e0ng")) == [
        "BID",
        "ACB",
    ]
    sector_lookup.assert_awaited_once_with("ngan-hang")


def test_get_sector_members_retries_empty_results_without_logging(
    sector_lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    sector_lookup.side_effect = [[], ["BID"]]

    assert asyncio.run(sectors.get_sector_members("ngan-hang", raise_on_error=True)) == []
    assert asyncio.run(sectors.get_sector_members("NGAN HANG")) == ["BID"]
    assert asyncio.run(sectors.get_sector_members("ngan-hang")) == ["BID"]

    assert sector_lookup.await_count == 2
    assert not [record for record in caplog.records if record.name == "vfinance.sectors"]


def test_get_sector_members_logs_failures_and_retries_without_caching(
    sector_lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    error = RuntimeError("Lookup failed")
    sector_lookup.side_effect = [error, ["BID"]]

    assert asyncio.run(sectors.get_sector_members(" ngan-hang ")) == []
    assert asyncio.run(sectors.get_sector_members("ngan-hang")) == ["BID"]
    assert sector_lookup.await_count == 2

    (record,) = [record for record in caplog.records if record.name == "vfinance.sectors"]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None and record.exc_info[1] is error
    assert " ngan-hang " in record.getMessage()
    assert "RuntimeError: Lookup failed" in record.getMessage()


@pytest.mark.parametrize("raise_on_error", [False, None, True])
def test_get_sector_members_raises_the_logged_original_error_when_keyword_is_supplied(
    raise_on_error: object, sector_lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    error = RuntimeError("Lookup failed")
    sector_lookup.side_effect = error

    with pytest.raises(RuntimeError) as raised:
        asyncio.run(sectors.get_sector_members("ngan-hang", raise_on_error=raise_on_error))

    assert raised.value is error
    (record,) = [record for record in caplog.records if record.name == "vfinance.sectors"]
    assert record.exc_info is not None and record.exc_info[1] is error


@pytest.mark.parametrize("sector", [None, 123])
def test_get_sector_members_returns_empty_for_non_string_input(sector: object, sector_lookup: AsyncMock) -> None:
    assert asyncio.run(sectors.get_sector_members(sector)) == []  # type: ignore[arg-type]
    sector_lookup.assert_not_awaited()


def test_get_sector_members_raises_input_errors_when_keyword_is_supplied(
    sector_lookup: AsyncMock,
) -> None:
    with pytest.raises(TypeError, match="sector must be a string"):
        asyncio.run(sectors.get_sector_members(None, raise_on_error=False))  # type: ignore[arg-type]

    sector_lookup.assert_not_awaited()


@pytest.mark.parametrize("sector", ["UNKNOWN", "", " : ;\t", "information technology"])
def test_get_sector_members_returns_empty_for_unsupported_sectors_without_lookup(
    sector: str, sector_lookup: AsyncMock
) -> None:
    assert asyncio.run(sectors.get_sector_members(sector, raise_on_error=True)) == []
    sector_lookup.assert_not_awaited()


def test_get_sector_members_returns_empty_when_mapping_is_unavailable(
    monkeypatch: pytest.MonkeyPatch, sector_lookup: AsyncMock
) -> None:
    monkeypatch.setattr(sectors._dnse, "DNSE_GICS_SECTORS", {})

    assert asyncio.run(sectors.get_sector_members("ngan-hang")) == []
    sector_lookup.assert_not_awaited()


@pytest.mark.parametrize("kwargs", [{}, {"raise_on_error": False}])
def test_get_sector_members_propagates_cancellation(
    kwargs: dict[str, object],
    sector_lookup: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sector_lookup.side_effect = asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(sectors.get_sector_members("ngan-hang", **kwargs))

    assert not [record for record in caplog.records if record.name == "vfinance.sectors"]


@pytest.mark.parametrize(
    "failure",
    [HttpResponse(status=503, content="Unavailable"), TimeoutError("Timed out")],
)
def test_get_sector_members_delegates_to_the_adapter_and_retries_failures(
    failure: HttpResponse | Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    members = ["BID", "ACB"]
    transport = AsyncMock(
        side_effect=[
            failure,
            HttpResponse(status=200, content=json.dumps({"symbols": ["hose:bid", "acb.vn"]})),
        ]
    )
    monkeypatch.setattr(sectors._dnse._utils, "fetch_url_async", transport)

    assert asyncio.run(sectors.get_sector_members("ng\u00e2n h\u00e0ng")) == []
    assert asyncio.run(sectors.get_sector_members("NGAN HANG")) == members
    assert asyncio.run(sectors.get_sector_members("ngan-hang")) == members
    assert transport.await_count == 2
    transport.assert_awaited_with("https://api.dnse.com.vn/market-api/gics/sectors/ngan-hang")


def test_get_sector_members_rejects_malformed_tickers_without_caching(sector_lookup: AsyncMock) -> None:
    sector_lookup.side_effect = [["HOSE:BID", "INVALID,TICKER"], ["BID.VN"]]

    assert asyncio.run(sectors.get_sector_members("ngan-hang")) == []
    assert asyncio.run(sectors.get_sector_members("ngan-hang")) == ["BID"]
    assert sector_lookup.await_count == 2


def test_get_sector_members_raises_for_malformed_tickers_when_keyword_is_supplied(sector_lookup: AsyncMock) -> None:
    sector_lookup.side_effect = [["HOSE:BID", "INVALID,TICKER"], ["BID.VN"]]

    with pytest.raises(ValueError):
        asyncio.run(sectors.get_sector_members("ngan-hang", raise_on_error=False))

    assert asyncio.run(sectors.get_sector_members("ngan-hang")) == ["BID"]
    assert sector_lookup.await_count == 2
