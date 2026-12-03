import asyncio
import logging
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from vfinance import _cache, events, utils
from vfinance.models import CorpAction


@pytest.fixture(autouse=True)
def reset_cache_domains(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_cache, "_domains", {})


@pytest.fixture
def actions() -> list[CorpAction]:
    ex_rights_date = datetime(2026, 12, 2, tzinfo=timezone(timedelta(hours=7)))
    return [
        CorpAction(
            exchange=exchange,
            symbol=symbol,
            action_type=action_type,
            ex_rights_date=ex_rights_date,
            record_date=ex_rights_date + timedelta(days=1),
            action_date=None,
            url="",
            title="Announced corporate action",
            amount=amount,
            ratio=ratio,
        )
        for exchange, symbol, action_type, amount, ratio in [
            ("HOSE", "FPT", "DIVIDEND", 1000.0, None),
            ("HOSE", "FPT", "BONUS_SHARES", None, 0.125),
            ("HNX", "SHS", "DIVIDEND", 500.0, None),
            ("UPCOM", "ABC.Z", "OTHER", None, None),
        ]
    ]


@pytest.fixture
def lookup(monkeypatch: pytest.MonkeyPatch, actions: list[CorpAction]) -> AsyncMock:
    lookup = AsyncMock(return_value=actions)
    monkeypatch.setattr(events._dnse, "get_upcoming_corp_actions", lookup)
    return lookup


def test_get_upcoming_corp_actions_shares_unfiltered_data_between_filter_combinations(
    lookup: AsyncMock, actions: list[CorpAction]
) -> None:
    assert asyncio.run(events.get_upcoming_corp_actions(filter_symbol="FPT")) == actions[:2]
    assert asyncio.run(events.get_upcoming_corp_actions(filter_symbol="SHS")) == [actions[2]]
    assert asyncio.run(events.get_upcoming_corp_actions(filter_action_type="dividend")) == [actions[0], actions[2]]
    assert asyncio.run(events.get_upcoming_corp_actions(filter_symbol="FPT.VN", filter_action_type=" DIVIDEND ")) == [
        actions[0]
    ]
    assert asyncio.run(events.get_upcoming_corp_actions()) == actions
    lookup.assert_awaited_once_with()


@pytest.mark.parametrize(
    ("symbol", "positions"),
    [
        (" fpt ", [0, 1]),
        ("HOSE:fpt", [0, 1]),
        ("FPT.vn", [0, 1]),
        ("OTHER:FPT", [0, 1]),
        ("HNX:SHS", [2]),
        ("abc.z.VN", [3]),
        ("UPCOM:abc.z", [3]),
        ("MISSING", []),
    ],
)
def test_get_upcoming_corp_actions_normalizes_symbol_filters(
    symbol: str, positions: list[int], lookup: AsyncMock, actions: list[CorpAction]
) -> None:
    assert asyncio.run(events.get_upcoming_corp_actions(filter_symbol=symbol)) == [actions[i] for i in positions]
    lookup.assert_awaited_once_with()


@pytest.mark.parametrize(
    ("action_type", "positions"),
    [
        (utils.DIVIDEND, [0, 2]),
        ("dividend", [0, 2]),
        (utils.BONUS_SHARES, [1]),
        (" BoNuS_sHaReS ", [1]),
        (utils.OTHER, [3]),
        ("other", [3]),
        ("SPLIT", []),
        ("", []),
    ],
)
def test_get_upcoming_corp_actions_matches_canonical_action_types_without_case_sensitivity(
    action_type: str, positions: list[int], lookup: AsyncMock, actions: list[CorpAction]
) -> None:
    assert asyncio.run(events.get_upcoming_corp_actions(filter_action_type=action_type)) == [
        actions[i] for i in positions
    ]


def test_get_upcoming_corp_actions_keeps_the_cache_independent_of_returned_and_adapter_lists(
    lookup: AsyncMock, actions: list[CorpAction]
) -> None:
    expected = list(actions)
    first = asyncio.run(events.get_upcoming_corp_actions())
    first.clear()
    actions.clear()
    filtered = asyncio.run(events.get_upcoming_corp_actions(filter_symbol="FPT"))
    assert filtered == expected[:2]
    filtered.clear()

    assert asyncio.run(events.get_upcoming_corp_actions()) == expected
    lookup.assert_awaited_once_with()


def test_get_upcoming_corp_actions_refreshes_after_twenty_four_hours_without_renewing_on_reads(
    lookup: AsyncMock, actions: list[CorpAction], monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(_cache, "monotonic", clock)
    lookup.side_effect = [actions, [actions[0]]]

    assert asyncio.run(events.get_upcoming_corp_actions()) == actions
    clock.return_value = 100.0 + 86400 - 1
    assert asyncio.run(events.get_upcoming_corp_actions(filter_symbol="FPT")) == actions[:2]
    clock.return_value = 100.0 + 86400
    assert asyncio.run(events.get_upcoming_corp_actions()) == [actions[0]]
    assert lookup.await_count == 2


def test_get_upcoming_corp_actions_caches_successful_empty_results_without_logging(
    lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    lookup.return_value = []

    assert asyncio.run(events.get_upcoming_corp_actions()) == []
    assert asyncio.run(events.get_upcoming_corp_actions(filter_symbol="FPT")) == []
    lookup.assert_awaited_once_with()
    assert not [record for record in caplog.records if record.name == "vfinance.events"]


def test_get_upcoming_corp_actions_logs_failure_context_and_retries_without_caching(
    lookup: AsyncMock, actions: list[CorpAction], caplog: pytest.LogCaptureFixture
) -> None:
    error = RuntimeError("Lookup failed")
    lookup.side_effect = [error, actions]

    assert asyncio.run(events.get_upcoming_corp_actions(filter_symbol="HOSE:FPT", filter_action_type="dividend")) == []
    assert asyncio.run(events.get_upcoming_corp_actions()) == actions
    assert lookup.await_count == 2
    (record,) = [record for record in caplog.records if record.name == "vfinance.events"]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None and record.exc_info[1] is error
    assert "RuntimeError: Lookup failed" in record.getMessage()
    assert "HOSE:FPT" in record.getMessage()
    assert "dividend" in record.getMessage()


@pytest.mark.parametrize("raise_on_error", [False, None, True])
def test_get_upcoming_corp_actions_raises_the_logged_original_error_when_keyword_is_supplied(
    raise_on_error: object, lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    error = RuntimeError("Lookup failed")
    lookup.side_effect = error

    with pytest.raises(RuntimeError) as raised:
        asyncio.run(events.get_upcoming_corp_actions(raise_on_error=raise_on_error))

    assert raised.value is error
    (record,) = [record for record in caplog.records if record.name == "vfinance.events"]
    assert record.exc_info is not None and record.exc_info[1] is error


@pytest.mark.parametrize(
    ("kwargs", "error_type"),
    [
        ({"filter_symbol": None}, TypeError),
        ({"filter_symbol": 123}, TypeError),
        ({"filter_symbol": "HOSE:FPT.VN"}, ValueError),
        ({"filter_action_type": None}, TypeError),
        ({"filter_action_type": []}, TypeError),
    ],
)
def test_get_upcoming_corp_actions_handles_invalid_filters_before_fetching(
    kwargs: dict[str, object], error_type: type[Exception], lookup: AsyncMock, caplog: pytest.LogCaptureFixture
) -> None:
    assert asyncio.run(events.get_upcoming_corp_actions(**kwargs)) == []
    with pytest.raises(error_type):
        asyncio.run(events.get_upcoming_corp_actions(**kwargs, raise_on_error=False))

    lookup.assert_not_awaited()
    records = [record for record in caplog.records if record.name == "vfinance.events"]
    assert len(records) == 2
    assert all(record.exc_info is not None and isinstance(record.exc_info[1], error_type) for record in records)


def test_get_upcoming_corp_actions_ignores_unrecognized_keywords(lookup: AsyncMock, actions: list[CorpAction]) -> None:
    assert asyncio.run(events.get_upcoming_corp_actions(unused=True)) == actions
    lookup.assert_awaited_once_with()


@pytest.mark.parametrize("kwargs", [{}, {"raise_on_error": False}])
def test_get_upcoming_corp_actions_propagates_cancellation_without_logging_or_caching(
    kwargs: dict[str, object], lookup: AsyncMock, actions: list[CorpAction], caplog: pytest.LogCaptureFixture
) -> None:
    error = asyncio.CancelledError()
    lookup.side_effect = error

    with pytest.raises(asyncio.CancelledError) as raised:
        asyncio.run(events.get_upcoming_corp_actions(**kwargs))

    assert raised.value is error
    assert not [record for record in caplog.records if record.name == "vfinance.events"]
    lookup.side_effect = None
    assert asyncio.run(events.get_upcoming_corp_actions()) == actions
    assert lookup.await_count == 2
