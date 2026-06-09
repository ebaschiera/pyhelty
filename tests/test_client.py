"""Tests for :class:`pyhelty.HeltyClient`."""

from __future__ import annotations

import pytest

from pyhelty import (
    FanMode,
    HeltyClient,
    HeltyCommandError,
    HeltyConnectionError,
    HeltyResponseError,
)

from .conftest import FakeHelty


def _client(server: FakeHelty) -> HeltyClient:
    return HeltyClient(server.host, server.port, timeout=2.0, retries=3, retry_delay=0.0)


async def test_get_name(fake_helty: FakeHelty) -> None:
    client = _client(fake_helty)
    assert await client.async_get_name() == "VMC_soggiorn"


async def test_get_data(fake_helty: FakeHelty) -> None:
    client = _client(fake_helty)
    data = await client.async_get_data()

    assert data.name == "VMC_soggiorn"
    assert data.fan_mode is FanMode.LOW
    assert data.leds_on is True
    assert data.indoor_temperature == pytest.approx(28.1)
    assert data.outdoor_temperature == pytest.approx(31.2)
    assert data.indoor_humidity == pytest.approx(42.2)
    assert data.co2 == 0  # FlowPlus has no CO2 sensor
    assert data.voc == 0  # FlowPlus has no VOC sensor
    assert data.filter_hours == 0
    assert data.light_level == 0
    assert data.light_timer == 0
    assert len(data.raw_sensors) == 15
    assert len(data.raw_status) == 15
    assert data.is_preset is False


async def test_get_data_optional_fields(fake_helty: FakeHelty) -> None:
    # CO2 at VMGI field 4; filter hours at VMGO field 5; light level at VMGO
    # field 7 stored as level*100.
    fake_helty.replies[b"VMGI?"] = b"VMGI,00200,00200,00400,00650"
    fake_helty.replies[b"VMGH?"] = b"VMGO,00002,00000,00000,00000,00120,00000,05000"
    client = _client(fake_helty)
    data = await client.async_get_data()
    assert data.co2 == 650
    assert data.voc is None  # VMGI reply too short for the VOC field
    assert data.filter_hours == 120
    assert data.light_level == 50
    assert data.light_timer is None  # VMGO reply too short for the timer field
    assert data.leds_on is False


async def test_get_data_voc_and_light_timer(fake_helty: FakeHelty) -> None:
    # VOC at VMGI field 11 (index 10); light timer (seconds) at VMGO field 15.
    fake_helty.replies[b"VMGI?"] = b"VMGI,00200,00200,00400,00000,0,0,0,0,0,0,00350"
    fake_helty.replies[b"VMGH?"] = (
        b"VMGO,00002,00000,00000,00000,00000,00000,00000,0,0,0,0,0,0,0,00300"
    )
    client = _client(fake_helty)
    data = await client.async_get_data()
    assert data.voc == 350
    assert data.light_timer == 300


@pytest.mark.parametrize(
    ("level", "expected"),
    [
        (0, b"VMWH06000000"),
        (50, b"VMWH06050000"),
        (100, b"VMWH06100000"),
        (150, b"VMWH06100000"),  # clamped to 100
        (-5, b"VMWH06000000"),  # clamped to 0
    ],
)
async def test_set_light(fake_helty: FakeHelty, level: int, expected: bytes) -> None:
    client = _client(fake_helty)
    await client.async_set_light(level)
    assert fake_helty.received[-1] == expected


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, b"VMWH1400000"),
        (300, b"VMWH1400300"),
        (59940, b"VMWH1459940"),
        (99999, b"VMWH1459940"),  # clamped to 999 minutes
        (-5, b"VMWH1400000"),  # clamped to 0
    ],
)
async def test_set_light_timer(
    fake_helty: FakeHelty, seconds: int, expected: bytes
) -> None:
    client = _client(fake_helty)
    await client.async_set_light_timer(seconds)
    assert fake_helty.received[-1] == expected


async def test_get_data_negative_outdoor_temperature(fake_helty: FakeHelty) -> None:
    # -5.0 C encoded as signed 16-bit: 65536 - 50 = 65486.
    fake_helty.replies[b"VMGI?"] = b"VMGI,00200,65486,00500"
    client = _client(fake_helty)
    data = await client.async_get_data()
    assert data.outdoor_temperature == pytest.approx(-5.0)


async def test_get_data_preset_mode(fake_helty: FakeHelty) -> None:
    fake_helty.replies[b"VMGH?"] = b"VMGO,00005,00000"
    client = _client(fake_helty)
    data = await client.async_get_data()
    assert data.fan_mode is FanMode.BOOST
    assert data.leds_on is False
    assert data.is_preset is True


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        (FanMode.OFF, b"VMWH0000000"),
        (FanMode.LOW, b"VMWH0000001"),
        (FanMode.MAX, b"VMWH0000004"),
        (FanMode.BOOST, b"VMWH0000005"),
        (FanMode.FREE_COOLING, b"VMWH0000007"),
    ],
)
async def test_set_fan_mode(fake_helty: FakeHelty, mode: FanMode, expected: bytes) -> None:
    client = _client(fake_helty)
    await client.async_set_fan_mode(mode)
    assert fake_helty.received[-1] == expected


async def test_set_led(fake_helty: FakeHelty) -> None:
    client = _client(fake_helty)
    await client.async_set_led(True)
    assert fake_helty.received[-1] == b"VMWH0100010"
    await client.async_set_led(False)
    assert fake_helty.received[-1] == b"VMWH0100000"


async def test_reset_filter(fake_helty: FakeHelty) -> None:
    client = _client(fake_helty)
    await client.async_reset_filter()
    assert fake_helty.received[-1] == b"VMWH0417744"


async def test_command_not_acknowledged(fake_helty: FakeHelty) -> None:
    fake_helty.replies[b"VMWH0100010"] = b"ERR"
    client = _client(fake_helty)
    with pytest.raises(HeltyCommandError):
        await client.async_set_led(True)


async def test_malformed_sensor_reply(fake_helty: FakeHelty) -> None:
    fake_helty.replies[b"VMGI?"] = b"GARBAGE"
    client = _client(fake_helty)
    with pytest.raises(HeltyResponseError):
        await client.async_get_data()


async def test_non_integer_field(fake_helty: FakeHelty) -> None:
    fake_helty.replies[b"VMGI?"] = b"VMGI,00281,abc,00422"
    client = _client(fake_helty)
    with pytest.raises(HeltyResponseError):
        await client.async_get_data()


async def test_unknown_fan_mode(fake_helty: FakeHelty) -> None:
    fake_helty.replies[b"VMGH?"] = b"VMGO,00099,00000"
    client = _client(fake_helty)
    with pytest.raises(HeltyResponseError):
        await client.async_get_data()


async def test_bad_name_reply(fake_helty: FakeHelty) -> None:
    fake_helty.replies[b"VMNM?"] = b"NOPE"
    client = _client(fake_helty)
    with pytest.raises(HeltyResponseError):
        await client.async_get_name()


async def test_connection_error() -> None:
    # Nothing listening on this port.
    client = HeltyClient("127.0.0.1", 1, timeout=1.0, retries=1, retry_delay=0.0)
    with pytest.raises(HeltyConnectionError):
        await client.async_get_name()


async def test_empty_reply_is_retried(fake_helty: FakeHelty) -> None:
    # The first two connections reply empty; the client should retry and succeed.
    fake_helty.empty_replies = 2
    client = _client(fake_helty)
    assert await client.async_get_name() == "VMC_soggiorn"


async def test_empty_reply_exhausts_retries(fake_helty: FakeHelty) -> None:
    fake_helty.empty_replies = 99
    client = HeltyClient(
        fake_helty.host, fake_helty.port, timeout=2.0, retries=2, retry_delay=0.0
    )
    with pytest.raises(HeltyConnectionError):
        await client.async_get_name()


async def test_too_few_sensor_fields(fake_helty: FakeHelty) -> None:
    fake_helty.replies[b"VMGI?"] = b"VMGI,00281"
    client = _client(fake_helty)
    with pytest.raises(HeltyResponseError):
        await client.async_get_data()


async def test_too_few_status_fields(fake_helty: FakeHelty) -> None:
    fake_helty.replies[b"VMGH?"] = b"VMGO,00001"
    client = _client(fake_helty)
    with pytest.raises(HeltyResponseError):
        await client.async_get_data()


def test_client_properties() -> None:
    client = HeltyClient("1.2.3.4", 5001)
    assert client.host == "1.2.3.4"
    assert client.port == 5001
