"""MIA says when the Pi, its audio or the car link needs the driver, once and again only while it lasts (ADR-0031)."""

from datetime import datetime, timedelta, timezone

import pytest
from services import voice_alerts
from services.voice_alerts import Car, Facts, VoiceAlerts, car_from_envelope, parse_throttled
from services.voice_fsm.types import Notice, SafetyWarning

pytestmark = pytest.mark.req("REQ-VOICE-049")

JACK = dict(output_kind="jack", output_name="bcm2835 Headphones")
BT = dict(output_kind="bluetooth", output_name="JBL Flip 5")
DRIVING = Car({"ignition": True, "engine_rpm": 2200, "coolant_temp_c": 90, "battery_voltage": 14.1})


def phrases(commands):
    return [c.phrase for c in commands]


def alerts(**kw):
    return VoiceAlerts(0.0, hints=False, **kw)


def test_a_hot_pi_is_said_once_again_after_ten_minutes_and_when_it_cools():
    a = alerts()
    assert phrases(a.observe(Facts(pi_temp_c=81.2, **JACK), 0)) == ["alert.pi_hot"]
    assert a.observe(Facts(pi_temp_c=79.0, **JACK), 10) == []  # between the levels: still hot, not repeated
    assert phrases(a.observe(Facts(pi_temp_c=80.5, **JACK), 610)) == ["alert.pi_hot"]
    assert phrases(a.observe(Facts(pi_temp_c=70.0, **JACK), 620)) == ["alert.pi_cool"]
    assert a.observe(Facts(pi_temp_c=70.0, **JACK), 630) == []


def test_the_hot_alert_names_the_temperature():
    (notice,) = alerts().observe(Facts(pi_temp_c=81.6, **JACK), 0)
    assert notice == Notice("alert.pi_hot", {"value": 82})
    assert notice.hint is False


def test_undervoltage_and_low_storage_are_alerts():
    a = alerts()
    said = a.observe(Facts(undervoltage=True, disk_free_mb=420.7, **JACK), 0)
    assert phrases(said) == ["alert.undervoltage", "alert.disk_low"]
    assert said[1].params == {"value": 420}
    assert a.observe(Facts(undervoltage=False, disk_free_mb=600, **JACK), 10) == []  # not yet above 800 MB


def test_an_unreadable_source_never_alerts():
    assert alerts().observe(Facts(), 0) == []


def test_parse_throttled_reads_the_under_voltage_bit_now():
    assert parse_throttled("throttled=0x50005\n") is True
    assert parse_throttled("throttled=0x50000") is False  # only happened since boot
    assert parse_throttled("") is None and parse_throttled("garbage") is None


@pytest.mark.req("REQ-VOICE-045")
def test_a_speaker_that_comes_or_goes_is_said_after_a_second_look():
    a = alerts()
    assert a.observe(Facts(**JACK), 0) == []  # where MIA starts is the ready hint, not an alert
    assert a.observe(Facts(**BT), 10) == []  # seen once
    assert a.observe(Facts(**BT), 20) == [Notice("alert.speaker_connected", {"name": "JBL Flip 5"})]
    assert a.observe(Facts(**JACK), 30) == []
    assert a.observe(Facts(**JACK), 40) == [Notice("alert.speaker_lost", {"name": "JBL Flip 5", "output": "jack"})]


def test_a_speaker_that_flickers_for_one_look_is_not_said():
    a = alerts()
    a.observe(Facts(**JACK), 0)
    a.observe(Facts(**BT), 10)
    assert a.observe(Facts(**JACK), 20) == []
    assert a.observe(Facts(**JACK), 30) == []


def test_the_car_link_lost_and_back_only_after_it_was_there():
    a = alerts()
    assert a.observe(Facts(**JACK), 0) == []  # never had car data: that is a hint, not an alert
    a.observe(Facts(car=DRIVING, **JACK), 10)
    assert a.observe(Facts(**JACK), 20) == []
    assert phrases(a.observe(Facts(**JACK), 30)) == ["alert.car_lost"]
    assert a.observe(Facts(**JACK), 40) == []
    assert phrases(a.observe(Facts(car=DRIVING, **JACK), 50)) == ["alert.car_back"]


@pytest.mark.req("REQ-VOICE-019")
def test_the_pi_warns_with_the_phones_limits_only_while_no_phone_console_is_connected():
    hot = Car({"ignition": True, "engine_rpm": 2200, "coolant_temp_c": 108, "battery_voltage": 14.1})
    a = alerts()
    (warning,) = a.observe(Facts(car=hot, **JACK), 0)
    assert warning == SafetyWarning("warning.coolant_high", {"value": 108.0, "moving": True})
    assert a.observe(Facts(car=hot, **JACK), 10) == []
    assert phrases(a.observe(Facts(car=hot, **JACK), 300)) == ["warning.coolant_high"]

    with_phone = alerts()
    assert with_phone.observe(Facts(car=hot, phone_console=True, **JACK), 0) == []
    # The phone left in the middle of the same problem: the Pi takes over at the next repeat, not at once.
    assert with_phone.observe(Facts(car=hot, **JACK), 10) == []
    assert phrases(with_phone.observe(Facts(car=hot, **JACK), 300)) == ["warning.coolant_high"]


@pytest.mark.req("REQ-VOICE-019")
def test_each_limit_has_a_clear_level_and_the_ignition_off_mutes_them():
    a = alerts()
    low = Car({"ignition": True, "engine_rpm": 0, "battery_voltage": 11.3})
    (warning,) = a.observe(Facts(car=low, **JACK), 0)
    assert (warning.phrase, warning.params["moving"]) == ("warning.battery_low", False)
    assert a.observe(Facts(car=Car({"ignition": True, "battery_voltage": 11.8}), **JACK), 10) == []
    assert a.observe(Facts(car=Car({"ignition": True, "battery_voltage": 12.2}), **JACK), 20) == []
    assert phrases(a.observe(Facts(car=low, **JACK), 30)) == ["warning.battery_low"]
    off = Car({"ignition": False, "engine_rpm": 7000, "coolant_temp_c": 120})
    assert alerts().observe(Facts(car=off, **JACK), 0) == []


def stamp(age=0):
    return (datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc) - timedelta(seconds=age)).isoformat()


NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)


def envelope(source="obd", age=0):
    return {
        "available": True,
        "telemetry": {
            "source": source,
            "timestamp": stamp(age),
            "signals": {"engine_rpm": {"value": 900}, "ignition": {"value": True}},
        },
    }


def test_only_fresh_real_car_data_counts():
    car = car_from_envelope(envelope(), NOW)
    assert car is not None and car.value("engine_rpm") == 900.0 and car.ignition is True
    assert car_from_envelope(envelope(age=60), NOW) is None
    assert car_from_envelope(envelope(source="simulation"), NOW) is None
    assert car_from_envelope(envelope(source="simulation"), NOW, simulated_ok=True) is not None
    assert car_from_envelope({"available": False}, NOW) is None
    assert car_from_envelope(None, NOW) is None


def test_the_loop_survives_a_failing_probe_and_stops_when_asked():
    emitted, ticks = [], [0]

    def collect():
        ticks[0] += 1
        if ticks[0] == 1:
            raise RuntimeError("probe broke")
        return Facts(pi_temp_c=85.0, **JACK)

    voice_alerts.run(
        emitted.append,
        collect,
        running=lambda: ticks[0] < 3,
        clock=lambda: float(ticks[0]),
        sleep=lambda s: None,
        hints=False,
    )
    assert phrases(emitted) == ["alert.pi_hot"]


def test_the_facts_collector_turns_failures_into_unknowns(monkeypatch):
    class Broken:
        def output(self):
            raise OSError("aplay missing")

    def boom():
        raise OSError("api down")

    facts = voice_alerts.collect_facts(Broken(), boom, lambda: True, run=lambda cmd: None)
    assert (facts.output_kind, facts.local_mic, facts.car, facts.undervoltage) == ("none", False, None, None)
    assert facts.phone_console is True
