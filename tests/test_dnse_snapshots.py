import asyncio
from datetime import UTC, datetime, timedelta, timezone
from threading import Event
from unittest.mock import Mock

import pytest
from google.protobuf.message import DecodeError
from paho.mqtt import client as mqtt
from paho.mqtt import packettypes, reasoncodes
from pydantic import ValidationError

from vfinance import _dnse, _dnse_mqtt
from vfinance.models import SectorVolatility


def _encode(sectors: list[dict[str, object]]) -> bytes:
    return _dnse_mqtt._SectorEnvelope.serialize(
        _dnse_mqtt._SectorEnvelope(message_type=730, data=_dnse_mqtt._ListSectorVolatility(data=sectors))
    )


@pytest.fixture
def sector_data() -> dict[str, object]:
    return {
        "slug": "ngan-hang",
        "name": "Ng\u00e2n h\u00e0ng",
        "time": datetime(2026, 12, 3, 8, 0, 5, 338329, tzinfo=UTC),
        "totalStocks": 28,
        "priceVolatilityKey": ["5y", "1m", "1d", "7d", "3m", "6m", "1y", "3y"],
        "priceVolatilityValue": [42.54, -2.95, 2.44, 2.41, -10.14, -9.73, -13.37, 44.02],
        "volume": 14230.0,
        "marketCap": 2509221498630320.0,
        "grossTradeValue": 1.471765,
    }


@pytest.fixture
def sector_transport(monkeypatch: pytest.MonkeyPatch, sector_data: dict[str, object]) -> Mock:
    receive = Mock(side_effect=lambda _cancelled: _encode([sector_data]))
    monkeypatch.setattr(_dnse_mqtt, "_receive_sector_payload", receive)
    return receive


def test_get_all_sector_snapshots_maps_periods_and_normalizes_units(
    sector_data: dict[str, object], sector_transport: Mock
) -> None:
    sector_transport.side_effect = lambda _cancelled: _encode(
        [sector_data, {**sector_data, "slug": "cong-nghe", "name": "Technology", "totalStocks": 6}]
    )

    result = asyncio.run(_dnse.get_all_sector_snapshots(ignored=True))

    assert set(result) == {"ngan-hang", "cong-nghe"}
    assert isinstance(result["ngan-hang"], SectorVolatility)
    assert result["ngan-hang"].model_dump() == {
        "timestamp": datetime(2026, 12, 3, 15, 0, 5, 338329, tzinfo=timezone(timedelta(hours=7))),
        "timestamp_str": "2026-12-03T15:00:05+07:00",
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
    sector_transport.assert_called_once()


def test_get_all_sector_snapshots_accepts_a_valid_empty_list(sector_transport: Mock) -> None:
    sector_transport.side_effect = None
    sector_transport.return_value = _encode([])

    assert asyncio.run(_dnse.get_all_sector_snapshots()) == {}


@pytest.mark.parametrize(
    "updates",
    [
        {"slug": ""},
        {"name": " "},
        {"time": None},
        {"priceVolatilityKey": ["1d"]},
        {"priceVolatilityKey": ["1d"] * 8},
        {"priceVolatilityKey": ["5y", "1m", "unknown", "7d", "3m", "6m", "1y", "3y"]},
    ],
)
def test_get_all_sector_snapshots_rejects_incomplete_or_ambiguous_data(
    updates: dict[str, object], sector_data: dict[str, object], sector_transport: Mock
) -> None:
    sector_data.update(updates)

    with pytest.raises(ValueError, match="DNSE sector"):
        asyncio.run(_dnse.get_all_sector_snapshots())


def test_get_all_sector_snapshots_rejects_duplicate_slugs(
    sector_data: dict[str, object], sector_transport: Mock
) -> None:
    sector_transport.side_effect = lambda _cancelled: _encode([sector_data, sector_data])

    with pytest.raises(ValueError, match="duplicate slug"):
        asyncio.run(_dnse.get_all_sector_snapshots())


@pytest.mark.parametrize(
    "updates",
    [
        {"volume": float("nan")},
        {"marketCap": float("inf")},
        {"grossTradeValue": 1e308},
        {"priceVolatilityValue": [42.54, -2.95, float("nan"), 2.41, -10.14, -9.73, -13.37, 44.02]},
    ],
)
def test_get_all_sector_snapshots_rejects_nonfinite_normalized_values(
    updates: dict[str, object], sector_data: dict[str, object], sector_transport: Mock
) -> None:
    sector_data.update(updates)

    with pytest.raises(ValidationError, match="finite"):
        asyncio.run(_dnse.get_all_sector_snapshots())


@pytest.mark.parametrize(
    ("payload", "error"),
    [(b"\xff", DecodeError), (b"\x08\x01", ValueError), (b"\x08\xda\x05", ValueError)],
)
def test_get_all_sector_snapshots_rejects_invalid_envelopes(
    payload: bytes, error: type[Exception], sector_transport: Mock
) -> None:
    sector_transport.side_effect = None
    sector_transport.return_value = payload

    with pytest.raises(error):
        asyncio.run(_dnse.get_all_sector_snapshots())


@pytest.mark.parametrize("error", [OSError("Connection failed"), asyncio.CancelledError()])
def test_get_all_sector_snapshots_preserves_transport_errors(error: BaseException, sector_transport: Mock) -> None:
    sector_transport.side_effect = error

    with pytest.raises(type(error)) as raised:
        asyncio.run(_dnse.get_all_sector_snapshots())
    assert raised.value is error


@pytest.fixture
def mqtt_client(monkeypatch: pytest.MonkeyPatch) -> Mock:
    client = Mock(spec=mqtt.Client)
    client.connect.return_value = mqtt.MQTT_ERR_SUCCESS
    client.subscribe.return_value = (mqtt.MQTT_ERR_SUCCESS, 1)

    def exchange(*, timeout: float) -> mqtt.MQTTErrorCode:
        client.on_connect(
            client, None, None, reasoncodes.ReasonCode(packettypes.PacketTypes.CONNACK, identifier=0), None
        )
        client.on_subscribe(
            client, None, 1, [reasoncodes.ReasonCode(packettypes.PacketTypes.SUBACK, identifier=0)], None
        )
        message = mqtt.MQTTMessage(topic=b"stats/sector/volatility")
        message.payload = b"snapshot"
        client.on_message(client, None, message)
        return mqtt.MQTT_ERR_SUCCESS

    client.loop.side_effect = exchange
    monkeypatch.setattr(_dnse_mqtt.mqtt, "Client", Mock(return_value=client))
    return client


def test_sector_mqtt_reads_one_snapshot_and_closes_its_socket(mqtt_client: Mock) -> None:
    assert _dnse_mqtt._receive_sector_payload(Event()) == b"snapshot"

    mqtt_client.connect.assert_called_once_with("datafeed.dnse.com.vn", port=443, keepalive=30)
    mqtt_client.subscribe.assert_called_once_with("stats/sector/volatility", qos=0)
    mqtt_client.disconnect.assert_called_once()
    mqtt_client.socket.return_value.close.assert_called_once()


def test_sector_mqtt_closes_its_socket_after_a_connect_error(mqtt_client: Mock) -> None:
    error = OSError("TLS connection failed")
    mqtt_client.connect.side_effect = error

    with pytest.raises(OSError) as raised:
        _dnse_mqtt._receive_sector_payload(Event())

    assert raised.value is error
    mqtt_client.disconnect.assert_called_once()
    mqtt_client.socket.return_value.close.assert_called_once()


@pytest.mark.parametrize("stage", ["connection", "subscription", "acknowledgment", "loop", "topic"])
def test_sector_mqtt_surfaces_broker_and_transport_failures(stage: str, mqtt_client: Mock) -> None:
    def fail(*, timeout: float) -> mqtt.MQTTErrorCode:
        if stage == "connection":
            mqtt_client.on_connect(
                mqtt_client,
                None,
                None,
                reasoncodes.ReasonCode(packettypes.PacketTypes.CONNACK, identifier=128),
                None,
            )
        elif stage == "subscription":
            mqtt_client.subscribe.return_value = (mqtt.MQTT_ERR_NO_CONN, None)
            mqtt_client.on_connect(
                mqtt_client,
                None,
                None,
                reasoncodes.ReasonCode(packettypes.PacketTypes.CONNACK, identifier=0),
                None,
            )
        elif stage == "acknowledgment":
            mqtt_client.on_subscribe(
                mqtt_client,
                None,
                1,
                [reasoncodes.ReasonCode(packettypes.PacketTypes.SUBACK, identifier=128)],
                None,
            )
        elif stage == "topic":
            mqtt_client.on_message(mqtt_client, None, mqtt.MQTTMessage(topic=b"other/topic"))
        else:
            return mqtt.MQTT_ERR_CONN_LOST
        return mqtt.MQTT_ERR_SUCCESS

    mqtt_client.loop.side_effect = fail
    error = ValueError if stage == "topic" else ConnectionError if stage == "loop" else RuntimeError
    with pytest.raises(error):
        _dnse_mqtt._receive_sector_payload(Event())

    mqtt_client.disconnect.assert_called_once()
    mqtt_client.socket.return_value.close.assert_called_once()


def test_sector_mqtt_receive_deadline_closes_its_socket(monkeypatch: pytest.MonkeyPatch, mqtt_client: Mock) -> None:
    monkeypatch.setattr(_dnse_mqtt, "monotonic", Mock(side_effect=[0.0, 21.0]))

    with pytest.raises(TimeoutError, match="timed out"):
        _dnse_mqtt._receive_sector_payload(Event())

    mqtt_client.loop.assert_not_called()
    mqtt_client.socket.return_value.close.assert_called_once()


def test_sector_mqtt_closes_its_socket_even_when_disconnect_fails(mqtt_client: Mock) -> None:
    mqtt_client.disconnect.side_effect = OSError("Disconnect failed")

    with pytest.raises(OSError, match="Disconnect failed"):
        _dnse_mqtt._receive_sector_payload(Event())

    mqtt_client.socket.return_value.close.assert_called_once()


def test_sector_mqtt_cancellation_requests_worker_shutdown(mqtt_client: Mock) -> None:
    entered, release, closed = Event(), Event(), Event()

    def wait_for_cancellation(*, timeout: float) -> mqtt.MQTTErrorCode:
        entered.set()
        assert release.wait(2)
        return mqtt.MQTT_ERR_SUCCESS

    mqtt_client.loop.side_effect = wait_for_cancellation
    mqtt_client.socket.return_value.close.side_effect = closed.set

    async def cancel_lookup() -> None:
        task = asyncio.create_task(_dnse_mqtt.fetch_sector_snapshot())
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            release.set()
        assert await asyncio.to_thread(closed.wait, 2)

    asyncio.run(cancel_lookup())
    mqtt_client.disconnect.assert_called_once()
