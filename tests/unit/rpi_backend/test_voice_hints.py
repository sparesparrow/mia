"""MIA helps the driver set her up and use her, without nagging (ADR-0031)."""

import pytest
from services.voice_alerts import TIPS, Car, Facts, VoiceAlerts
from services.voice_fsm.types import Notice

pytestmark = pytest.mark.req("REQ-VOICE-050")

JACK = dict(output_kind="jack", output_name="bcm2835 Headphones")
PARKED = Car({"ignition": False, "engine_rpm": 0, "battery_voltage": 12.5})


def hints_over(facts, seconds, step=10):
    engine = VoiceAlerts(0.0)
    said = []
    for now in range(0, seconds + 1, step):
        said += [(now, c.phrase) for c in engine.observe(facts, float(now)) if getattr(c, "hint", False)]
    return said


def test_ready_says_where_she_is_heard():
    engine = VoiceAlerts(0.0)
    assert engine.observe(Facts(**JACK), 0) == [Notice("hint.ready", {"output": "jack"}, hint=True)]
    named = VoiceAlerts(0.0).observe(Facts(output_kind="bluetooth", output_name="JBL Flip 5"), 0)
    assert named == [Notice("hint.ready_named", {"name": "JBL Flip 5"}, hint=True)]


def test_no_speaker_no_ready():
    assert VoiceAlerts(0.0).observe(Facts(), 0) == []


def test_setup_hints_come_once_each_in_order_and_apart():
    said = hints_over(Facts(**JACK), 600)
    assert [p for _, p in said] == ["hint.ready", "hint.pair_speaker", "hint.phone_mic", "hint.car_adapter"]
    times = [t for t, _ in said]
    assert times[1] >= 60 and all(b - a >= 45 for a, b in zip(times, times[1:]))


def test_a_set_up_car_gets_no_setup_hints():
    facts = Facts(
        output_kind="bluetooth",
        output_name="JBL",
        local_mic=False,
        phone_console=True,
        car=Car({"ignition": True, "engine_rpm": 1500}),
    )
    assert [p for _, p in hints_over(facts, 600)] == ["hint.ready_named"]


def test_feature_tips_only_while_parked_and_half_an_hour_apart():
    facts = Facts(output_kind="usb", output_name="USB", local_mic=True, car=PARKED)
    said = hints_over(facts, 4 * 3600, step=30)
    tips = [(t, p) for t, p in said if p.startswith("hint.tip_")]
    assert [p for _, p in tips] == list(TIPS)
    assert tips[0][0] >= 300
    assert all(b[0] - a[0] >= 1800 for a, b in zip(tips, tips[1:]))
    driving = Facts(
        output_kind="usb", output_name="USB", local_mic=True, car=Car({"ignition": True, "engine_rpm": 2000})
    )
    assert not any(p.startswith("hint.tip_") for _, p in hints_over(driving, 4 * 3600, step=30))


def test_hints_can_be_turned_off_and_alerts_stay():
    engine = VoiceAlerts(0.0, hints=False)
    assert engine.observe(Facts(**JACK), 0) == []
    assert [c.phrase for c in engine.observe(Facts(pi_temp_c=85.0, **JACK), 10)] == ["alert.pi_hot"]
