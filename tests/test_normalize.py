import pytest

from medrec.normalize import daily_mg, dose_mg, drug_key, times_per_day


@pytest.mark.parametrize("dose,mg", [
    ("800 mg", 800), ("10mg", 10), ("5 mg/325 mg", 5), ("10-325 mg", 10), ("0.5 g", 500),
    ("100 mcg", 0.1), ("2 x 200 mg", 400), ("2 tablets of 5 mg", 10), (None, None), ("one tablet", None),
])
def test_dose_mg(dose, mg):
    assert dose_mg(dose) == mg


@pytest.mark.parametrize("freq,n", [
    ("every 6 hours as needed", 4), ("q4h prn", 6), ("q4-6h", 6), ("BID", 2), ("b.i.d.", 2),
    ("three times daily", 3), ("TID w/ food", 3), ("at bedtime", 1), ("once daily", 1),
    ("4 times a day", 4), ("two times per day", 2), ("as directed", None), (None, None),
])
def test_times_per_day(freq, n):
    assert times_per_day(freq) == n


def test_drug_key_aliases():
    aliases = {"norco": "hydrocodone", "percocet": "oxycodone"}
    assert drug_key("Norco 10/325", aliases) == "hydrocodone"
    assert drug_key("Oxycodone HCl 10 mg", aliases) == "oxycodone"
    assert drug_key("Hydrocodone/acetaminophen", aliases) == "hydrocodone"


def test_daily_mg():
    assert daily_mg("10 mg", "every 4 hours as needed") == 60
    assert daily_mg("10 mg", "as directed") is None
