"""The machine says alerts when it is free, keeps them while busy, and drops stale hints (ADR-0031)."""

import pytest
from services.voice_fsm import (
    ActionClass,
    ExecutionDone,
    Intent,
    Notice,
    Part,
    Speak,
    SpeakingDone,
    State,
    Verbosity,
    VoiceMachine,
    Wake,
)

pytestmark = pytest.mark.req("REQ-VOICE-049")

HOT = Notice("alert.pi_hot", {"value": 82})
TIP = Notice("hint.tip_status", hint=True)


def said(effects):
    return [e.phrase for e in effects if isinstance(e, Speak)]


@pytest.fixture
def machine():
    return VoiceMachine(lambda: 100.0)


def busy(machine):
    machine.handle(Wake())
    machine.handle(Intent((Part("read.voltage", ActionClass.READ, {}, True),)))
    assert machine.state is State.EXECUTING


def test_an_alert_is_said_at_once_when_idle_and_not_as_a_warning(machine):
    out = machine.handle(HOT)
    assert said(out) == ["alert.pi_hot"]
    assert [e.priority for e in out if isinstance(e, Speak)] == [0]
    assert machine.state is State.SPEAKING


def test_an_alert_waits_while_busy_once_and_comes_before_messages(machine):
    busy(machine)
    assert machine.handle(HOT) == []
    assert machine.handle(HOT) == []  # the same alert twice is said once
    out = machine.handle(ExecutionDone())
    assert said(out) == ["alert.pi_hot"]
    speak = next(e for e in out if isinstance(e, Speak))
    assert said(machine.handle(SpeakingDone(speak.id))) == []
    assert machine.state is State.IDLE


def test_quiet_mode_still_says_alerts_and_drops_hints():
    machine = VoiceMachine(lambda: 100.0, verbosity=Verbosity.QUIET)
    assert said(machine.handle(TIP)) == []
    assert said(machine.handle(HOT)) == ["alert.pi_hot"]


@pytest.mark.req("REQ-VOICE-050")
def test_a_hint_is_said_only_when_idle_and_is_never_kept(machine):
    busy(machine)
    assert machine.handle(TIP) == []
    out = machine.handle(ExecutionDone())
    assert "hint.tip_status" not in said(out)
    fresh = VoiceMachine(lambda: 100.0)
    assert said(fresh.handle(TIP)) == ["hint.tip_status"]
