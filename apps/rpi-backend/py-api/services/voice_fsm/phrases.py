"""MIA's own wording: the default persona, in code so a broken persona package can never leave her silent (ADR-0015).

The machine only knows phrase keys. ``render_phrase`` fills a template with the parameters; ``Phrasebook``
(``personas``) chooses the template for a persona and a language. A persona package may override any key here
but may not add new ones, so every key it uses is one the machine really says.

The Czech lines ask for "yes" and "no": speech recognition is English until Czech recognition exists (#179).

Actions reach the phrases as codes (``lights.on``, ``ecu.write``, the router's labels); ``localise`` says them as
words of the language, so the driver never hears a code. In English an action is a verb phrase that follows
"I will" or "I can't"; Czech needs two forms, the first person future for ``parts`` ("Za 5 sekund rozsvítím
světla") and the infinitive for ``part`` ("Nemůžu vymazat chybové kódy").
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Tuple

DEFAULT_PHRASES: Dict[str, str] = {
    "chain.announce": "I will {parts} in {seconds:.0f} seconds. Say stop or press cancel.",
    "chain.refused": "I can't {part}. I read the car's control units but never write to them.",
    "chain.dictation_alone": "A note has to be on its own. Say it again without the rest.",
    "message.confirm": "Send it? Say yes or no.",
    "confirm.timeout": "No answer, so I sent nothing. Silence is not a yes.",
    "intent.unknown": "Sorry, I didn't understand.",
    "note.empty": "The note was empty.",
    "message.arrived": "New message from {sender}.",
    "message.read": "Message from {sender}: {text}",
    "verbosity.set": "Okay, {level}.",
    "persona.set": "{persona} here.",
    "persona.unknown": "I don't know a persona called {persona}.",
    "language.set": "Okay, speaking English.",
    "language.unknown": "I can't speak {language}.",
    # Alerts about the Pi, its audio and the car link (ADR-0032).
    "alert.pi_hot": "The Pi is at {value} degrees and slowing down. Give it some air.",
    "alert.pi_cool": "The Pi has cooled down.",
    "alert.undervoltage": "The Pi is not getting enough power. Check its USB power adapter and cable.",
    "alert.disk_low": "The Pi has only {value} megabytes of storage left.",
    "alert.speaker_connected": "I'm speaking through the Bluetooth speaker {name} now.",
    "alert.speaker_lost": "The Bluetooth speaker {name} is gone, so I'm using the {output}.",
    "alert.car_lost": "I lost the car's data. Check the diagnostic adapter.",
    "alert.car_back": "Car data is back.",
    # Hints for setting MIA up and using her.
    "hint.ready": "Ready. I'm speaking through the {output}.",
    "hint.ready_named": "Ready. I'm speaking through the Bluetooth speaker {name}.",
    "hint.pair_speaker": "Tip: to hear me on a Bluetooth speaker, put it in pairing mode and say pair speaker.",
    "hint.phone_mic": (
        "Tip: I have no microphone. "
        "Open the voice screen in the MIA app and I'll hear you through the phone."
    ),
    "hint.car_adapter": (
        "No car data yet. "
        "Plug the diagnostic adapter in under the dashboard and switch the ignition on."
    ),
    "hint.tip_status": "Tip: say car status to hear the battery and the engine.",
    "hint.tip_quiet": "Tip: say quiet mode and I'll only speak when you ask, or for a warning.",
    "hint.tip_speaker": "Tip: say which speaker to hear where my voice and your microphone are.",
}

DEFAULT_PHRASES_CS: Dict[str, str] = {
    "chain.announce": "Za {seconds:.0f} sekund {parts}. Řekněte stop nebo stiskněte zrušit.",
    "chain.refused": "Nemůžu {part}. Řídicí jednotky auta jen čtu, nikdy do nich nezapisuju.",
    "chain.dictation_alone": "Poznámku řekněte samostatně, bez dalších příkazů.",
    "message.confirm": "Odeslat? Řekněte yes, nebo no.",
    "confirm.timeout": "Bez odpovědi nic neposílám. Mlčení není souhlas.",
    "intent.unknown": "Promiňte, tomu nerozumím.",
    "note.empty": "Poznámka byla prázdná.",
    "message.arrived": "Nová zpráva od {sender}.",
    "message.read": "Zpráva od {sender}: {text}",
    "verbosity.set": "Dobře, režim {level}.",
    "persona.set": "Tady {persona}.",
    "persona.unknown": "Osobnost {persona} neznám.",
    "language.set": "Dobře, mluvím česky.",
    "language.unknown": "Jazyk {language} neumím.",
    "alert.pi_hot": "Pi má {value} stupňů a zpomaluje. Dopřejte mu víc vzduchu.",
    "alert.pi_cool": "Pi už vychladlo.",
    "alert.undervoltage": "Pi nemá dost napájení. Zkontrolujte USB adaptér a kabel.",
    "alert.disk_low": "Na Pi zbývá jen {value} megabajtů místa.",
    "alert.speaker_connected": "Teď mluvím přes reproduktor Bluetooth {name}.",
    "alert.speaker_lost": "Reproduktor Bluetooth {name} zmizel, mluvím přes {output}.",
    "alert.car_lost": "Ztratila jsem data z auta. Zkontrolujte diagnostický adaptér.",
    "alert.car_back": "Data z auta jsou zpět.",
    "hint.ready": "Připraveno. Mluvím přes {output}.",
    "hint.ready_named": "Připraveno. Mluvím přes reproduktor Bluetooth {name}.",
    "hint.pair_speaker": (
        "Tip: chcete-li mě slyšet z reproduktoru Bluetooth, přepněte ho do párování a řekněte pair "
        "speaker."
    ),
    "hint.phone_mic": "Tip: nemám mikrofon. Otevřete hlasovou obrazovku v aplikaci MIA a uslyším vás přes telefon.",
    "hint.car_adapter": (
        "Zatím nemám data z auta. "
        "Zapojte diagnostický adaptér pod palubní deskou a zapněte zapalování."
    ),
    "hint.tip_status": "Tip: řekněte car status a uslyšíte stav baterie a motoru.",
    "hint.tip_quiet": "Tip: řekněte quiet mode a budu mluvit, jen když se zeptáte, nebo při varování.",
    "hint.tip_speaker": "Tip: řekněte which speaker a uslyšíte, kudy mluvím a kterým mikrofonem slyším.",
}

DEFAULT_TABLES: Dict[str, Dict[str, str]] = {
    "en": DEFAULT_PHRASES,
    "cs": DEFAULT_PHRASES_CS,
}

# Parameters a test formats every template with, so a package cannot ship a template that breaks at runtime.
SAMPLE_PARAMS: Dict[str, Dict[str, Any]] = {
    "chain.announce": {"parts": ["lights.on", "read.voltage"], "seconds": 5.0},
    "chain.refused": {"part": "ecu.write"},
    "message.arrived": {"sender": "Jana"},
    "message.read": {"sender": "Jana", "text": "Running late."},
    "verbosity.set": {"level": "quiet"},
    "persona.set": {"persona": "Holly"},
    "persona.unknown": {"persona": "Kryten"},
    "language.unknown": {"language": "de"},
    "alert.pi_hot": {"value": 82},
    "alert.disk_low": {"value": 420},
    "alert.speaker_connected": {"name": "JBL Flip 5"},
    "alert.speaker_lost": {"name": "JBL Flip 5", "output": "jack"},
    "hint.ready": {"output": "jack"},
    "hint.ready_named": {"name": "JBL Flip 5"},
}

# Values the machine passes as codes, said as words in each language.
_WORDS: Dict[str, Dict[str, Dict[str, str]]] = {
    "level": {
        "en": {"quiet": "quiet", "normal": "normal", "chatty": "chatty"},
        "cs": {"quiet": "tichý", "normal": "běžný", "chatty": "upovídaný"},
    },
    "language": {
        "en": {"cs": "Czech", "en": "English"},
        "cs": {"cs": "čeština", "en": "angličtina"},
    },
    # Where MIA is heard (``audio_route`` kinds); the Czech words are in the accusative, after "přes".
    "output": {
        "en": {
            "jack": "headphone jack",
            "usb": "USB sound card",
            "hdmi": "HDMI output",
            "phone": "phone",
            "bluetooth": "Bluetooth speaker",
            "fixed": "configured speaker",
        },
        "cs": {
            "jack": "výstup pro sluchátka",
            "usb": "zvukovou kartu USB",
            "hdmi": "výstup HDMI",
            "phone": "telefon",
            "bluetooth": "reproduktor Bluetooth",
            "fixed": "nastavený reproduktor",
        },
    },
}


# Every action in ``classes.ACTION_CLASSES`` as words: (English, Czech future, Czech infinitive). A test checks that
# the two tables name the same actions.
ACTION_WORDS: Dict[str, Tuple[str, str, str]] = {
    "read.voltage": (
        "read the battery voltage",
        "přečtu napětí baterie",
        "přečíst napětí baterie",
    ),
    "read.coolant": (
        "read the coolant temperature",
        "přečtu teplotu motoru",
        "přečíst teplotu motoru",
    ),
    "read.rpm": ("read the engine speed", "přečtu otáčky", "přečíst otáčky"),
    "read.ignition": (
        "check the ignition",
        "zjistím stav zapalování",
        "zjistit stav zapalování",
    ),
    "dtc.read": ("read the fault codes", "přečtu chybové kódy", "přečíst chybové kódy"),
    "system status": (
        "report the system status",
        "řeknu stav systému",
        "říct stav systému",
    ),
    "processor temperature": (
        "read the processor temperature",
        "přečtu teplotu procesoru",
        "přečíst teplotu procesoru",
    ),
    "engine telemetry": (
        "read the engine data",
        "přečtu data z motoru",
        "přečíst data z motoru",
    ),
    "connected devices": (
        "list the connected devices",
        "vyjmenuju připojená zařízení",
        "vyjmenovat připojená zařízení",
    ),
    "feature list": ("tell you what I can do", "řeknu, co umím", "říct, co umím"),
    "turn lights on": ("turn the lights on", "rozsvítím světla", "rozsvítit světla"),
    "turn lights off": ("turn the lights off", "zhasnu světla", "zhasnout světla"),
    "lights.on": ("turn the lights on", "rozsvítím světla", "rozsvítit světla"),
    "lights.off": ("turn the lights off", "zhasnu světla", "zhasnout světla"),
    "volume.up": ("turn the volume up", "zesílím zvuk", "zesílit zvuk"),
    "volume.down": ("turn the volume down", "ztlumím zvuk", "ztlumit zvuk"),
    "note.dictate": ("take a note", "zapíšu poznámku", "zapsat poznámku"),
    "note.save": ("save the note", "uložím poznámku", "uložit poznámku"),
    "message.send": ("send the message", "pošlu zprávu", "poslat zprávu"),
    "call.place": ("make the call", "zavolám", "zavolat"),
    "dtc.clear": (
        "clear the fault codes",
        "vymažu chybové kódy",
        "vymazat chybové kódy",
    ),
    "dpf.regenerate": (
        "regenerate the particulate filter",
        "spustím regeneraci filtru pevných částic",
        "spustit regeneraci filtru pevných částic",
    ),
    "ecu.write": (
        "write to a control unit",
        "zapíšu do řídicí jednotky",
        "zapsat do řídicí jednotky",
    ),
}

# An action missing from the table: a refusal still makes a sentence, a list still names it without dots.
_UNKNOWN_ACTION = {"en": "do that", "cs": "udělat tohle"}
_AND = {"en": "and", "cs": "a"}


def _action(name: str, language: str, infinitive: bool) -> str:
    words = ACTION_WORDS.get(name)
    if words is None:
        return name.replace(".", " ").replace("_", " ")
    if language == "cs":
        return words[2] if infinitive else words[1]
    return words[0]


def _join(items: List[str], language: str) -> str:
    if len(items) < 2:
        return "".join(items)
    return f"{', '.join(items[:-1])} {_AND.get(language, 'and')} {items[-1]}"


def localise(params: Mapping[str, Any], language: str) -> Dict[str, Any]:
    """Codes such as ``quiet``, ``cs`` or ``lights.on`` become words of ``language``; anything else is kept."""
    values = dict(params)
    for key, words in _WORDS.items():
        if isinstance(values.get(key), str):
            values[key] = words.get(language, {}).get(values[key], values[key])
    if isinstance(values.get("part"), str):
        part = values["part"]
        values["part"] = (
            _action(part, language, infinitive=True)
            if part in ACTION_WORDS
            else _UNKNOWN_ACTION.get(language, _UNKNOWN_ACTION["en"])
        )
    if isinstance(values.get("parts"), (list, tuple)):
        values["parts"] = _join(
            [_action(str(p), language, infinitive=False) for p in values["parts"]],
            language,
        )
    return values


def render_phrase(
    phrase: str, params: Dict[str, Any], table: Optional[Dict[str, str]] = None
) -> str:
    """Turn a phrase key and parameters into text. ``raw`` carries ready text from an executor."""
    if phrase == "raw":
        return str(params.get("text", ""))
    template = (table or DEFAULT_PHRASES).get(phrase)
    if template is None:
        return phrase
    values = dict(params)
    if isinstance(values.get("parts"), (list, tuple)):
        values["parts"] = ", ".join(str(p) for p in values["parts"])
    try:
        return template.format(**values)
    except (KeyError, ValueError, IndexError):
        return template
