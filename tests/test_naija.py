"""Nigerian words as the voice gets them: written the way they are said, and nothing else touched."""
import pytest

from jarvis.hud import naija


@pytest.mark.parametrize("word, said", [
    ("Kehinde", "Keheenday"), ("Ayomide", "Ayomeeday"), ("Babajide", "Babajeeday"), ("Adewale", "Adewalay"), ("Bamidele", "Bameedaylay"), ("Temitope", "Temeetopeh"), ("Ikorodu", "Eekorodu"), ("Ibadan", "Eebadan"), ("Osogbo", "Oshogbo"), ("Ile-Ife", "Eelay Eefeh"),
    ("\u1e62\u1eb9\u0301gun", "Shegun"), ("moi moi", "moy moy"), ("aso-ebi", "asho ehbee"), ("\u20a65k", "5 thousand naira"), ("\u20a61.5m", "1.5 million naira"), ("\u20a640,000", "40,000 naira")])
def test_said_right(word, said):
    assert naija.spoken(word) == said


def test_a_name_he_never_saw_is_known_by_how_it_begins():
    assert naija.is_ours("Oluwapelumi") and naija.is_ours("Adefarati") and naija.is_ours("Chukwudalu")


@pytest.mark.parametrize("text", [
    "I made the file, then sent it to Oliver in Chicago.", "It is akin to a bola of yarn.", "Chile, China and Chilean chili.", "Damien ate folate and adenine.",
    "The ode was on the table; some people like the same movie.", "Delta airlines is late.", "Open Chrome and play the video at 10:30.", "Adele sings."])
def test_english_stays_english(text):
    assert naija.spoken(text) == text


def test_shown_text_is_not_changed():
    from jarvis.hud.speak import clean_for_speech
    assert "Kehinde" in clean_for_speech("Kehinde is in Ibadan.")
