import datetime as dt

import pytest

from hh import rules


@pytest.mark.parametrize("raw,kind", [
    ("050 123 4567", "mobile"),
    ("+971 55 248 9492", "mobile"),
    ("00971521234567", "mobile"),
    ("971561234567", "mobile"),
    ("581234567", "mobile"),
    ("+971 4 123 4567", "landline"),
    ("04 123 4567", "landline"),
    ("02-6123456", "landline"),
    ("+971 6 555 1234", "landline"),
    ("053 123 4567", "invalid"),       # prefix not on the allowed list
    ("800 12345", "tollfree"),
    ("+91 93062 60247", "foreign"),
    ("hello", "invalid"),
    ("", "invalid"),
])
def test_classify_phone(raw, kind):
    assert rules.classify_phone(raw)["kind"] == kind


def test_landline_never_contactable():
    r = rules.classify_phone("+97143334444")
    assert r["contactable"] is False and "Rule 3" in r["reason"]


def test_phone_key_matches_across_formats():
    assert rules.phone_key("050 123 4567") == rules.phone_key("+971501234567") == "971501234567"


def test_email_syntax_without_network():
    assert rules.check_email("ansh@hekayahaus.com", check_mx=False)["valid"] is True
    bad = rules.check_email("not-an-email", check_mx=False)
    assert bad["valid"] is False
    assert rules.check_email("info@gmail.com", check_mx=False)["role_address"] is True


def test_grades():
    full = dict(business_exists=True, email_valid=True, phone_mobile=True, decision_maker_named=True)
    recent = (dt.date.today() - dt.timedelta(days=5)).isoformat()
    old = (dt.date.today() - dt.timedelta(days=200)).isoformat()
    assert rules.grade_lead(**full, last_social_post=recent)["grade"] == "A"
    assert rules.grade_lead(**full, last_social_post=old)["grade"] == "B"
    assert rules.grade_lead(**{**full, "email_valid": False, "phone_mobile": False}, last_social_post=recent)["grade"] == "C"
    assert rules.grade_lead(**{**full, "business_exists": False}, last_social_post=recent)["grade"] == "C"
    r = rules.grade_lead(business_exists=True, email_valid=True, phone_mobile=False, decision_maker_named=False)
    assert r["grade"] == "C" and r["contact_allowed"] is False


def test_lint_copy():
    assert rules.lint_copy("Saw your new Al Barsha branch, the menu shots are sharp.")["ok"] is True
    r = rules.lint_copy("This is a game-changer that will elevate your brand!!!")
    assert r["ok"] is False and "game-changer" in r["banned"]
    assert rules.lint_copy("🔥🔥🔥🔥 wow")["ok"] is False
    assert rules.lint_copy("#a #b #c #d #e #f", platform="linkedin")["issues"]


def test_disclosure_and_internal():
    assert rules.has_disclosure("Hi, this is the HekayaHaus assistant (AI).")
    assert not rules.has_disclosure("Hi it's Nimit")
    assert rules.is_internal("group") and rules.is_internal("Founder")
    assert not rules.is_internal("+971501234567")


def test_route_personal_post():
    assert rules.route_personal_post("Breakdown of the lighting decision on the Dongfeng shoot")["account"] == "@nimitthawranii"
    assert rules.route_personal_post("Funny cold call fail")["account"] == "@lifeofnimit"
    r = rules.route_personal_post("camera BTS from the crew set")
    assert r["account"] == "@nimitthawranii" and "@hekayahaus" in r["also_fits"]
