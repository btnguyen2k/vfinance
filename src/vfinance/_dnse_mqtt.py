"""One-shot access to DNSE's sector snapshot feed."""

import asyncio
import ssl
from threading import Event
from time import monotonic

import proto
from google.protobuf import timestamp_pb2
from paho.mqtt import client as mqtt
from paho.mqtt import reasoncodes

__protobuf__ = proto.module(package="vfinance.dnse")

_HOST = "datafeed.dnse.com.vn"
_TOPIC = "stats/sector/volatility"
_SNAPSHOT_TIMEOUT = 20.0


class _SectorVolatility(proto.Message):
    id = proto.Field(proto.STRING, number=1)
    slug = proto.Field(proto.STRING, number=2)
    name = proto.Field(proto.STRING, number=3)
    priceVolatilityKey = proto.RepeatedField(proto.STRING, number=4)
    priceVolatilityValue = proto.RepeatedField(proto.DOUBLE, number=5)
    matchPrice = proto.Field(proto.DOUBLE, number=6)
    volume = proto.Field(proto.DOUBLE, number=7)
    marketCap = proto.Field(proto.DOUBLE, number=8)
    totalStocks = proto.Field(proto.INT32, number=9)
    priceChangeToday = proto.Field(proto.DOUBLE, number=10)
    grossTradeValue = proto.Field(proto.DOUBLE, number=11)
    time = proto.Field(timestamp_pb2.Timestamp, number=12)


class _ListSectorVolatility(proto.Message):
    data = proto.RepeatedField(_SectorVolatility, number=1)
    time = proto.Field(timestamp_pb2.Timestamp, number=2)
    priceVolatilityKey = proto.RepeatedField(proto.STRING, number=3)
    priceVolatilityValue = proto.RepeatedField(proto.DOUBLE, number=4)
    matchPrice = proto.Field(proto.DOUBLE, number=5)
    volume = proto.Field(proto.DOUBLE, number=6)
    marketCap = proto.Field(proto.DOUBLE, number=7)
    totalStocks = proto.Field(proto.INT32, number=8)
    grossTradeValue = proto.Field(proto.DOUBLE, number=9)


class _SectorEnvelope(proto.Message):
    message_type = proto.Field(proto.INT32, number=1)
    data = proto.Field(_ListSectorVolatility, number=2)


async def fetch_sector_snapshot() -> _ListSectorVolatility:
    cancelled = Event()
    try:
        payload = await asyncio.to_thread(_receive_sector_payload, cancelled)
    finally:
        cancelled.set()

    envelope = _SectorEnvelope.deserialize(payload)
    if envelope.message_type != 730:
        raise ValueError(f"Unexpected DNSE sector message type: {envelope.message_type}")
    if not _SectorEnvelope.pb(envelope).HasField("data"):
        raise ValueError("DNSE sector snapshot is missing its payload")
    return envelope.data


def _receive_sector_payload(cancelled: Event) -> bytes:
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        protocol=mqtt.MQTTv311,
        transport="websockets",
        reconnect_on_failure=False,
    )
    deadline = monotonic() + _SNAPSHOT_TIMEOUT
    payload: bytes | None = None
    failure: Exception | None = None

    def on_connect(
        client: mqtt.Client, _userdata: object, _flags: object, reason: reasoncodes.ReasonCode, _properties: object
    ) -> None:
        nonlocal failure
        if reason.is_failure:
            failure = RuntimeError(f"DNSE sector connection was rejected: {reason}")
            return
        status, _ = client.subscribe(_TOPIC, qos=0)
        if status != mqtt.MQTT_ERR_SUCCESS:
            failure = RuntimeError(f"DNSE sector subscription failed: {mqtt.error_string(status)}")

    def on_subscribe(
        _client: mqtt.Client,
        _userdata: object,
        _mid: int,
        reasons: list[reasoncodes.ReasonCode],
        _properties: object,
    ) -> None:
        nonlocal failure
        if len(reasons) != 1 or reasons[0].is_failure:
            failure = RuntimeError(f"DNSE sector subscription was rejected: {reasons}")

    def on_message(_client: mqtt.Client, _userdata: object, message: mqtt.MQTTMessage) -> None:
        nonlocal payload, failure
        if message.topic != _TOPIC:
            failure = ValueError(f"Unexpected DNSE sector topic: {message.topic}")
        else:
            payload = message.payload

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    try:
        client.tls_set_context(ssl.create_default_context())
        client.ws_set_options(path="/wss")
        if cancelled.is_set():
            raise asyncio.CancelledError
        status = client.connect(_HOST, port=443, keepalive=30)
        if status != mqtt.MQTT_ERR_SUCCESS:
            raise ConnectionError(f"DNSE sector connection failed: {mqtt.error_string(status)}")
        while payload is None:
            if cancelled.is_set():
                raise asyncio.CancelledError
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError("DNSE sector snapshot timed out")
            status = client.loop(timeout=min(0.1, remaining))
            if failure is not None:
                raise failure
            if status != mqtt.MQTT_ERR_SUCCESS:
                raise ConnectionError(f"DNSE sector connection failed: {mqtt.error_string(status)}")
        return payload
    finally:
        connection = client.socket()
        try:
            client.disconnect()
        finally:
            if connection is not None:
                connection.close()
