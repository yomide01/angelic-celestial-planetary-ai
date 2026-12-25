"""What he makes of quick speech in a Nigerian accent: made-up initials, names, and corrections."""
import pytest
from jarvis import heard


@pytest.fixture(autouse=True)
def own(monkeypatch, tmp_path):
    monkeypatch.setattr(heard, "names", ["Ayomide", "Adewale", "Eunice"])
    monkeypatch.setattr(heard, "FILE", tmp_path / "heard.json")
    monkeypatch.setattr(heard, "_pairs", None)


@pytest.mark.parametrize("wrote, meant", [
    ("Junior, AIDI", "Junior, are you there?"),
    ("Junior, ASTDA, talk to me.", "Junior, are you there, talk to me."),
    ("AIDI, talk to me", "Are you there? Talk to me."),
    ("My name is IMD, my name is not Junior.", "My name is Ayomide, my name is not Junior."),
    ("My name is Ayo Midi.", "My name is Ayomide."),
    ("Call me Ayomede please", "Call me Ayomide please"),
    ("Sing for Adewalle", "Sing for Adewale"),
])
def test_put_right(wrote, meant):
    assert heard.fix(wrote) == meant


@pytest.mark.parametrize("text", [
    "AAT Junior, open Chrome.", "Junior, AIDS is a disease", "I am at the ATM", "This is IT support", "I'm Mad at you", "I am Amadi",
    "My name is Amadi.", "Junior, ADA is my school", "Junior, Audi is a car", "This is Madrid", "Junior, open MT5", "Call me at 5 PM", "",
])
def test_left_alone(text):
    assert heard.fix(text) == text


def test_learns_from_a_correction():
    assert heard.learn("I said Kemi, but you wrote Camry") == ("Camry", "Kemi")
    heard._pairs = None                                     # as after a restart
    assert heard.fix("Tell Camry hello") == "Tell Kemi hello"


@pytest.mark.parametrize("text", ["I said junior AAT, but you said AIDI. What's that?", "I said go there but you said here", "hello"])
def test_learns_nothing_doubtful(text):
    assert heard.learn(text) is None and heard.fix("AIDI here") == "AIDI here"
