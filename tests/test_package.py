import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone
from importlib import reload, resources
from importlib.resources import files
from pathlib import Path
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

import vfinance
from vfinance import _dnse
from vfinance.models import CorpAction, SectorVolatility, StockQuote, SymbolInfo


@pytest.mark.parametrize(
    "unavailable_packages",
    [(), ("cloudscraper",), ("playwright",), ("cloudscraper", "playwright")],
    ids=["all-transports", "without-cloudscraper", "without-playwright", "without-optional-transports"],
)
def test_package_imports_without_repository_on_python_path(
    tmp_path: Path, unavailable_packages: tuple[str, ...]
) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "import sys; "
            f"sys.modules.update({dict.fromkeys(unavailable_packages)!r}); "
            "import asyncio; import json; import time; import vfinance; "
            "from datetime import UTC, datetime; "
            "from importlib.resources import files; "
            "from unittest.mock import AsyncMock; "
            "import vfinance._cache as cache; "
            "import vfinance._dnse as dnse; "
            "import vfinance._dnse_mqtt as sector_feed; "
            "import vfinance.events as events; "
            "import vfinance.indices as indices; "
            "import vfinance.models as models; "
            "from vfinance import sectors; "
            "import vfinance.stocks as stocks; "
            "import vfinance.utils as utils; "
            "from vfinance._dnse import get_corp_actions_history, get_quote, "
            "get_sector_members, get_upcoming_corp_actions; "
            "from vfinance.events import get_upcoming_corp_actions; "
            "from vfinance.indices import get_index_history, get_index_members, get_index_quote; "
            "from vfinance.models import CorpAction, SectorVolatility, StockQuote, SymbolInfo; "
            "from vfinance.sectors import get_all_sector_snapshots, get_sector_list, "
            "get_sector_members, get_sector_snapshot; "
            "from vfinance.stocks import get_info, get_info_multi, get_quote, get_history; "
            "from vfinance._utils import HttpResponse, fetch_url_async; "
            "from vfinance.utils import AGM, BONUS_SHARES, DIVIDEND, EGM, ISSUE_SHARES, OTHER, "
            "STOCK_DIVIDEND, CorpActionType, normalize_ticker; "
            "assert CorpActionType.__module__ == 'vfinance.utils'; "
            "assert all(getattr(cache, name).__module__ == 'vfinance._cache' "
            "for name in cache.__all__); "
            "assert all(getattr(models, name).__module__ == 'vfinance.models' "
            "for name in models.__all__); "
            "assert all(getattr(dnse, name).__module__ == 'vfinance._dnse' "
            "for name in dnse.__all__); "
            "assert all(getattr(events, name).__module__ == 'vfinance.events' "
            "for name in events.__all__); "
            "assert dnse.DNSE_GICS_SECTORS == json.loads("
            "files('vfinance').joinpath('resources', 'dnse_gics_sectors.json')"
            ".read_text(encoding='utf-8'))['data']; "
            "assert asyncio.run(get_sector_list()); "
            "dnse.get_sector_members = AsyncMock(return_value=['HOSE:BID', 'ACB.VN']); "
            "assert asyncio.run(get_sector_members('ngan-hang')) == ['BID', 'ACB']; "
            "dnse._utils.fetch_url_async = AsyncMock(return_value=HttpResponse("
            "status=200, content=json.dumps({'data': "
            "[{'symbol': 'FPT', 'floor': 'HOSE', 'companyName': 'FPT'}]}))); "
            "profile = asyncio.run(stocks.get_info('FPT', raise_on_error=True)); "
            "assert profile is not None and profile.symbol == 'FPT'; "
            "dnse._utils.fetch_url_async = AsyncMock(return_value=HttpResponse("
            "status=200, content=json.dumps({'t': [int(time.time()) // 60 * 60], "
            "'o': [1750.0], 'h': [1752.0], 'l': [1749.0], 'c': [1751.0], 'v': [100]}))); "
            "quote = asyncio.run(get_index_quote('VN30', raise_on_error=True)); "
            "assert quote is not None and quote.symbol == 'VN30' and quote.market_price == 1751.0; "
            "dnse._utils.fetch_url_async.return_value = HttpResponse("
            "status=200, content=json.dumps({'t': [int(time.time()) - 86400], "
            "'o': [1750.0], 'h': [1752.0], 'l': [1749.0], 'c': [1751.0], 'v': [100]})); "
            "history = asyncio.run(get_index_history('VN30', raise_on_error=True)); "
            "assert history is not None and len(history) == 1 and history[0].market_price == 1751.0; "
            "sector_payload = sector_feed._SectorEnvelope.serialize(sector_feed._SectorEnvelope("
            "message_type=730, data=sector_feed._ListSectorVolatility(data=[{"
            "'slug': 'ngan-hang', 'name': 'Banking', 'time': datetime.now(UTC), 'totalStocks': 28, "
            "'priceVolatilityKey': ['1d', '7d', '1m', '3m', '6m', '1y', '3y', '5y'], "
            "'priceVolatilityValue': [2.44] * 8, 'volume': 14230.0, "
            "'marketCap': 1000000000.0, 'grossTradeValue': 1.471765}]))); "
            "sector_feed._receive_sector_payload = lambda _cancelled: sector_payload; "
            "sector = asyncio.run(get_all_sector_snapshots())['ngan-hang']; "
            "assert isinstance(sector, SectorVolatility) and sector.volatility == 2.44; "
            "assert sector.volume == 142300.0 and sector.gross_trade_value == 1471765000.0; "
            "assert asyncio.run(get_sector_snapshot(' NGAN__HANG ', raise_on_error=True)) is sector; "
            "assert all(getattr(indices, name).__module__ == 'vfinance.indices' "
            "for name in indices.__all__); "
            "assert all(getattr(sectors, name).__module__ == 'vfinance.sectors' "
            "for name in sectors.__all__); "
            "assert not hasattr(indices, 'get_sector_list'); "
            "assert not hasattr(indices, 'get_sector_members'); "
            "assert all(getattr(stocks, name).__module__ == 'vfinance.stocks' "
            "for name in stocks.__all__); "
            "cache.set('isolated', 'key', 'value'); "
            "assert cache.get('isolated', 'key') == 'value'; "
            "cache.delete('isolated', 'key'); "
            "assert cache.get('isolated', 'key') is None; "
            "cache.delete_domain('isolated'); "
            "assert not hasattr(cache, 'LRUCache'); "
            "assert not hasattr(utils, 'CORP_ACTION_TYPES'); "
            "assert not hasattr(vfinance, 'Cache'); "
            "assert not hasattr(dnse, 'SymbolInfo'); "
            "assert not hasattr(stocks, 'SymbolInfo'); "
            "assert not hasattr(vfinance, 'SymbolInfo'); "
            "assert not hasattr(stocks, 'StockQuote'); "
            "assert not hasattr(events, 'CorpAction'); "
            "assert not hasattr(vfinance, 'CorpAction'); "
            "assert not hasattr(vfinance, 'StockQuote')",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.fixture
def sectors_resource(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    resource = tmp_path.joinpath("resources", "dnse_gics_sectors.json")
    resource.parent.mkdir()
    monkeypatch.setattr(resources, "files", lambda _: tmp_path)
    monkeypatch.setattr(_dnse, "DNSE_GICS_SECTORS", _dnse.DNSE_GICS_SECTORS)
    return resource


def test_package_loads_sector_resource(sectors_resource: Path) -> None:
    sectors = {"NG\u00c2N H\u00c0NG": "ngan-hang"}
    sectors_resource.write_text(
        json.dumps(
            {
                "desc": "Mapping industry group name to industry group slug",
                "timestamp": "2026-12-01T16:20:23+07:00",
                "data": sectors,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    reload(vfinance)

    assert _dnse.DNSE_GICS_SECTORS == sectors


def test_package_uses_empty_sectors_when_resource_is_missing(
    sectors_resource: Path,
) -> None:
    reload(vfinance)

    assert _dnse.DNSE_GICS_SECTORS == {}


@pytest.mark.parametrize("content", [b"", b"{invalid", b"\xff"])
def test_package_uses_empty_sectors_when_resource_cannot_be_parsed(content: bytes, sectors_resource: Path) -> None:
    sectors_resource.write_bytes(content)

    reload(vfinance)

    assert _dnse.DNSE_GICS_SECTORS == {}


@pytest.mark.parametrize(
    "payload",
    [
        [],
        None,
        {"BANKING": ["ngan-hang"]},
        {"": "ngan-hang"},
        {"BANKING": " "},
    ],
)
def test_package_uses_empty_sectors_when_resource_is_not_a_valid_mapping(
    payload: object, sectors_resource: Path
) -> None:
    sectors_resource.write_text(json.dumps({"data": payload}), encoding="utf-8")

    reload(vfinance)

    assert _dnse.DNSE_GICS_SECTORS == {}


@pytest.mark.parametrize(
    "payload",
    [
        [],
        None,
        {"desc": "Sector mapping", "timestamp": "2026-12-01T16:20:23+07:00"},
    ],
)
def test_package_uses_empty_sectors_when_resource_has_no_data_mapping(payload: object, sectors_resource: Path) -> None:
    sectors_resource.write_text(json.dumps(payload), encoding="utf-8")

    reload(vfinance)

    assert _dnse.DNSE_GICS_SECTORS == {}


def test_package_uses_empty_sectors_when_resource_is_unreadable(
    sectors_resource: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(resources, "files", Mock(side_effect=PermissionError("Resource unavailable")))

    reload(vfinance)

    assert _dnse.DNSE_GICS_SECTORS == {}


def test_symbol_info_omits_removed_profile_fields() -> None:
    info = SymbolInfo(exchange="HOSE", symbol="FPT", name="CTCP FPT", overview="")

    assert {
        "address",
        "phone",
        "fax",
        "email",
        "tax_id",
        "business_status",
    }.isdisjoint(info.model_dump())


@pytest.mark.parametrize("close", [None, 120_000.0])
def test_stock_quote_captures_values_with_an_optional_final_close(
    close: float | None,
) -> None:
    timestamp = datetime(2026, 11, 27, 15, 0, tzinfo=timezone(timedelta(hours=7)))
    kwargs = {} if close is None else {"close": close}

    quote = StockQuote(
        timestamp=timestamp,
        exchange="HOSE",
        symbol="FPT",
        market_price=120_000.0,
        open=119_000.0,
        high=122_000.0,
        low=118_000.0,
        volume=123_456,
        **kwargs,
    )

    assert quote.model_dump() == {
        "timestamp": timestamp,
        "timestamp_str": "2026-11-27T15:00:00+07:00",
        "exchange": "HOSE",
        "symbol": "FPT",
        "market_price": 120_000.0,
        "open": 119_000.0,
        "high": 122_000.0,
        "low": 118_000.0,
        "volume": 123_456,
        "close": close,
        "corp_actions": (),
        "price_adjustment": None,
    }


@pytest.mark.parametrize(
    ("timestamp", "expected"),
    [
        (datetime(2026, 11, 27, 15, 0), "2026-11-27T15:00:00"),
        (datetime(2026, 11, 27, 15, 0, 0, 654321), "2026-11-27T15:00:00"),
        (
            datetime(2026, 11, 27, 15, 0, 0, 654321, tzinfo=timezone(timedelta(hours=-4))),
            "2026-11-27T15:00:00-04:00",
        ),
        (
            datetime(2026, 11, 27, 15, 0, tzinfo=timezone(timedelta(hours=5, minutes=30))),
            "2026-11-27T15:00:00+05:30",
        ),
        (
            datetime(
                2026,
                11,
                27,
                15,
                0,
                tzinfo=timezone(-timedelta(hours=3, minutes=30, seconds=45, microseconds=123456)),
            ),
            "2026-11-27T15:00:00-03:30:45.123456",
        ),
        (datetime(9, 1, 2, 3, 4, 5), "0009-01-02T03:04:05"),
    ],
)
def test_stock_quote_formats_timestamp_to_seconds_with_its_offset(timestamp: datetime, expected: str) -> None:
    quote = StockQuote(
        timestamp=timestamp,
        exchange="HOSE",
        symbol="FPT",
        market_price=120_000.0,
        open=119_000.0,
        high=122_000.0,
        low=118_000.0,
        volume=123_456,
    )

    assert quote.timestamp is timestamp
    assert quote.timestamp_str == expected


def test_stock_quote_derives_timestamp_string_after_replacing_timestamp() -> None:
    quote = StockQuote(
        timestamp=datetime(2026, 11, 27, 15, 0, tzinfo=timezone(timedelta(hours=7))),
        exchange="HOSE",
        symbol="FPT",
        market_price=120_000.0,
        open=119_000.0,
        high=122_000.0,
        low=118_000.0,
        volume=123_456,
    )

    utc_quote = quote.model_copy(update={"timestamp": quote.timestamp.astimezone(UTC)})

    assert quote.timestamp_str == "2026-11-27T15:00:00+07:00"
    assert utc_quote.timestamp_str == "2026-11-27T08:00:00+00:00"
    assert quote == utc_quote


def test_symbol_info_dumps_unicode_json_and_validates_it() -> None:
    info = SymbolInfo(
        exchange="HOSE",
        symbol="FPT",
        name="C\u00f4ng ty FPT",
        overview="",
        short_name=" Fpt ",
        website="",
    )

    encoded = info.model_dump_json()
    payload = json.loads(encoded)

    assert payload == info.model_dump(mode="json")
    assert payload["name"] == info.name
    assert payload["short_name"] == " Fpt "
    assert payload["website"] == ""
    assert payload["english_name"] is None
    assert "\\u" not in encoded
    assert SymbolInfo.model_validate_json(encoded) == info


def test_stock_quote_dumps_iso_json_and_validates_round_trip_data() -> None:
    quote = StockQuote(
        timestamp=datetime(2026, 11, 27, 15, 0, 0, 654321, tzinfo=timezone(timedelta(hours=7))),
        exchange="HOSE",
        symbol="FPT",
        market_price=120_000.0,
        open=119_000.0,
        high=122_000.0,
        low=118_000.0,
        volume=123_456,
    )

    payload = json.loads(quote.model_dump_json())
    restored = StockQuote.model_validate_json(quote.model_dump_json())

    assert payload == quote.model_dump(mode="json")
    assert payload["timestamp"] == "2026-11-27T15:00:00.654321+07:00"
    assert payload["timestamp_str"] == "2026-11-27T15:00:00+07:00"
    assert payload["timestamp_str"] == quote.timestamp_str
    assert payload["close"] is None
    assert restored == quote
    assert restored.timestamp_str == quote.timestamp_str


@pytest.mark.parametrize(
    "model",
    [
        SymbolInfo(exchange="HOSE", symbol="FPT", name="FPT", overview=""),
        StockQuote(
            timestamp=datetime(2026, 11, 27, 15, 0),
            exchange="HOSE",
            symbol="FPT",
            market_price=120_000.0,
            open=119_000.0,
            high=122_000.0,
            low=118_000.0,
            volume=123_456,
        ),
    ],
)
def test_models_ignore_undeclared_input_fields(model: SymbolInfo | StockQuote) -> None:
    result = type(model)(
        **model.model_dump(round_trip=True),
        unexpected={"source": "other-package"},
        timestamp_str="incorrect",
    )

    assert not hasattr(result, "unexpected")
    assert result.model_dump() == model.model_dump()
    assert result.model_dump_json() == model.model_dump_json()

    payload = json.loads(model.model_dump_json())
    payload["unexpected"] = {"source": "other-package"}
    payload["timestamp_str"] = "incorrect"
    restored = type(model).model_validate_json(json.dumps(payload))

    assert not hasattr(restored, "unexpected")
    assert restored.model_dump() == model.model_dump()


@pytest.mark.parametrize(
    ("field", "value", "error_type"),
    [
        ("name", 123, "string_type"),
        ("website", False, "string_type"),
    ],
)
def test_symbol_info_rejects_invalid_fields(field: str, value: object, error_type: str) -> None:
    data = {"exchange": "HOSE", "symbol": "FPT", "name": "FPT", "overview": ""}
    data["unexpected"] = "ignored"
    data[field] = value

    with pytest.raises(ValidationError) as raised:
        SymbolInfo.model_validate(data)

    assert raised.value.errors()[0]["loc"] == (field,)
    assert raised.value.errors()[0]["type"] == error_type


@pytest.mark.parametrize(
    ("field", "value", "error_type"),
    [
        ("timestamp", "2026-11-27T15:00:00+07:00", "datetime_type"),
        ("open", "119000", "float_type"),
        ("volume", "123456", "int_type"),
        ("volume", True, "int_type"),
        ("high", float("inf"), "finite_number"),
        ("close", float("nan"), "finite_number"),
        ("corp_actions", [], "tuple_type"),
        ("price_adjustment", "11000", "float_type"),
        ("price_adjustment", float("inf"), "finite_number"),
    ],
)
def test_stock_quote_rejects_invalid_fields(field: str, value: object, error_type: str) -> None:
    data = {
        "timestamp": datetime(2026, 11, 27, 15, 0),
        "exchange": "HOSE",
        "symbol": "FPT",
        "market_price": 120_000.0,
        "open": 119_000.0,
        "high": 122_000.0,
        "low": 118_000.0,
        "volume": 123_456,
        "unexpected": "ignored",
    }
    data[field] = value

    with pytest.raises(ValidationError) as raised:
        StockQuote.model_validate(data)

    assert raised.value.errors()[0]["loc"] == (field,)
    assert raised.value.errors()[0]["type"] == error_type


@pytest.mark.parametrize(
    "model",
    [
        SymbolInfo(exchange="HOSE", symbol="FPT", name="FPT", overview=""),
        StockQuote(
            timestamp=datetime(2026, 11, 27, 15, 0),
            exchange="HOSE",
            symbol="FPT",
            market_price=120_000.0,
            open=119_000.0,
            high=122_000.0,
            low=118_000.0,
            volume=123_456,
        ),
    ],
)
def test_models_remain_immutable(model: SymbolInfo | StockQuote) -> None:
    with pytest.raises(ValidationError) as raised:
        model.symbol = "OTHER"

    assert raised.value.errors()[0]["type"] == "frozen_instance"
    assert model.symbol == "FPT"


def test_typing_marker_is_packaged() -> None:
    assert files(vfinance).joinpath("py.typed").is_file()


@pytest.fixture
def corp_action_data() -> dict[str, object]:
    return {
        "exchange": "HOSE",
        "symbol": "FPT",
        "action_type": "DIVIDEND",
        "ex_rights_date": datetime(2026, 12, 2, 0, 0, 0, 123456, tzinfo=timezone(timedelta(hours=7))),
        "record_date": datetime(2026, 12, 3, tzinfo=timezone(timedelta(hours=7))),
        "action_date": None,
        "url": "https://example.test/events/1",
        "title": "Cash dividend",
        "amount": 1000.0,
        "ratio": None,
    }


@pytest.mark.parametrize(
    ("action_date", "expected"),
    [
        (None, None),
        (
            datetime(2026, 12, 17, 0, 0, 0, 123456, tzinfo=timezone(timedelta(hours=7))),
            "2026-12-17T00:00:00.123456+07:00",
        ),
    ],
)
def test_corp_action_serializes_dates_and_validates_normal_json(
    action_date: datetime | None, expected: str | None, corp_action_data: dict[str, object]
) -> None:
    corp_action_data["action_date"] = action_date
    action = CorpAction.model_validate(corp_action_data)
    payload = json.loads(action.model_dump_json())

    assert payload["ex_rights_date"] == "2026-12-02T00:00:00.123456+07:00"
    assert payload["ex_rights_date_str"] == "2026-12-02T00:00:00+07:00"
    assert payload["record_date_str"] == "2026-12-03T00:00:00+07:00"
    assert payload["action_date_str"] == expected
    payload.update(ex_rights_date_str="incorrect", record_date_str="incorrect", action_date_str="incorrect")
    payload["unexpected"] = "ignored"
    assert CorpAction.model_validate_json(json.dumps(payload)) == action
    assert not {"ex_rights_date_str", "record_date_str", "action_date_str"} & action.model_dump(round_trip=True).keys()


def test_stock_quote_preserves_nested_corporate_actions_in_normal_json(corp_action_data: dict[str, object]) -> None:
    dividend = CorpAction.model_validate(corp_action_data)
    bonus = dividend.model_copy(update={"action_type": "BONUS_SHARES", "amount": None, "ratio": 0.2})
    quote = StockQuote(
        timestamp=dividend.ex_rights_date,
        exchange="HOSE",
        symbol="FPT",
        market_price=120_000.0,
        open=119_000.0,
        high=122_000.0,
        low=118_000.0,
        volume=123_456,
        close=120_000.0,
        corp_actions=(dividend, bonus),
        price_adjustment=99_000.0,
    )

    encoded = quote.model_dump_json()
    payload = json.loads(encoded)
    restored = StockQuote.model_validate_json(encoded)

    assert payload["corp_actions"] == [json.loads(dividend.model_dump_json()), json.loads(bonus.model_dump_json())]
    assert restored == quote
    assert restored.corp_actions == (dividend, bonus)
    assert restored.price_adjustment == 99_000.0


@pytest.mark.parametrize(
    ("field", "value", "error_type"),
    [
        ("action_type", "SPLIT", "literal_error"),
        ("action_type", "dividend", "literal_error"),
        ("action_type", " DIVIDEND ", "literal_error"),
        ("action_date", "2026-12-17T00:00:00+07:00", "datetime_type"),
        ("amount", "1000", "float_type"),
        ("amount", float("inf"), "finite_number"),
        ("ratio", float("nan"), "finite_number"),
    ],
)
def test_corp_action_rejects_invalid_fields(
    field: str, value: object, error_type: str, corp_action_data: dict[str, object]
) -> None:
    corp_action_data[field] = value

    with pytest.raises(ValidationError) as raised:
        CorpAction.model_validate(corp_action_data)
    assert raised.value.errors()[0]["loc"] == (field,)
    assert raised.value.errors()[0]["type"] == error_type


def test_corp_action_remains_immutable(corp_action_data: dict[str, object]) -> None:
    action = CorpAction.model_validate(corp_action_data)

    with pytest.raises(ValidationError, match="frozen_instance"):
        action.amount = 2000.0


@pytest.fixture
def sector_snapshot_data() -> dict[str, object]:
    return {
        "timestamp": datetime(2026, 12, 3, 15, 0, 5, 338329, tzinfo=timezone(timedelta(hours=7))),
        "sector": "Ng\u00e2n h\u00e0ng",
        "slug": "ngan-hang",
        "total_stocks": 28,
        "volatility": 2.44,
        "market_cap": 2509221498630320.0,
        "volume": 142300.0,
        "gross_trade_value": 1471765000.0,
        "volatility_7d": 2.41,
        "volatility_1m": -2.95,
        "volatility_3m": -10.14,
        "volatility_6m": -9.73,
        "volatility_1y": -13.37,
        "volatility_3y": 44.02,
        "volatility_5y": 42.54,
    }


def test_sector_volatility_serializes_its_timestamp_and_validates_normal_json(
    sector_snapshot_data: dict[str, object],
) -> None:
    snapshot = SectorVolatility.model_validate(
        {**sector_snapshot_data, "timestamp_str": "incorrect", "unexpected": "ignored"}
    )

    assert snapshot.timestamp_str == "2026-12-03T15:00:05+07:00"
    assert snapshot.model_dump(round_trip=True) == sector_snapshot_data
    assert SectorVolatility.model_validate_json(snapshot.model_dump_json()) == snapshot
    with pytest.raises(ValidationError, match="frozen_instance"):
        snapshot.volume = 1.0


@pytest.mark.parametrize(
    ("field", "value"),
    [("total_stocks", True), ("volume", "142300"), ("volatility", float("nan")), ("market_cap", float("inf"))],
)
def test_sector_volatility_rejects_invalid_fields(
    field: str, value: object, sector_snapshot_data: dict[str, object]
) -> None:
    sector_snapshot_data[field] = value

    with pytest.raises(ValidationError) as raised:
        SectorVolatility.model_validate(sector_snapshot_data)
    assert raised.value.errors()[0]["loc"] == (field,)
