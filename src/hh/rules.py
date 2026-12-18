"""The Master Brief's hard rules, written as code so no prompt can skip them.

Pure functions, except `check_email` (DNS) and `check_website` (HTTP), which reach the network
only when asked to.
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata
from typing import Any

from . import config

# ---------------------------------------------------------------- phones (Rule 3)

UAE_LANDLINE_AREAS = {"2", "3", "4", "6", "7", "9"}  # Abu Dhabi, Al Ain, Dubai, Sharjah/Ajman/UAQ, RAK, Fujairah


def _digits(raw: str) -> str:
    return re.sub(r"\D", "", raw or "")


def classify_phone(raw: str) -> dict[str, Any]:
    """Normalise a phone number and say whether outreach may use it.

    kind: mobile | landline | tollfree | foreign | invalid. Only `mobile` (UAE, allowed prefix)
    and `foreign` (reviewed by a person) are contactable; UAE landlines never are.
    """
    raw = (raw or "").strip()
    d = _digits(raw)
    if d.startswith("00"):
        d = d[2:]
    plus = raw.startswith("+") or raw.startswith("00")
    national = None
    if not plus and d[:3] in ("800", "600") and 5 <= len(d) <= 10:
        return {"input": raw, "kind": "tollfree", "e164": "+971" + d, "contactable": False,
                "reason": "Toll-free or shared-cost business line: call only, no messages or cold calls from the list."}
    if d.startswith("971"):
        national = d[3:]
        if national.startswith("0"):
            national = national[1:]
    elif d.startswith("0") and len(d) in (9, 10):
        national = d[1:]
    elif not plus and len(d) == 9 and d.startswith("5"):
        national = d
    elif plus or len(d) > 10:
        if 8 <= len(d) <= 15:
            return {"input": raw, "kind": "foreign", "e164": "+" + d, "contactable": True,
                    "reason": "Non-UAE number: check the country rules before contacting."}
        return {"input": raw, "kind": "invalid", "e164": None, "contactable": False,
                "reason": "Not a valid international number."}

    if national is None:
        return {"input": raw, "kind": "invalid", "e164": None, "contactable": False,
                "reason": "Could not read a UAE number from this."}

    allowed = [str(p) for p in config.get("rules.uae_mobile_prefixes", ["50", "52", "54", "55", "56", "58"])]
    e164 = "+971" + national
    if national.startswith("5") and len(national) == 9:
        prefix = national[:2]
        if prefix in allowed:
            return {"input": raw, "kind": "mobile", "e164": e164, "national": "0" + national,
                    "prefix": "0" + prefix, "contactable": True, "reason": "UAE mobile."}
        return {"input": raw, "kind": "invalid", "e164": e164, "contactable": False,
                "reason": f"Mobile prefix 0{prefix} is not on the allowed list ({', '.join('0' + a for a in allowed)})."}
    if national[:3] in ("800", "600"):
        return {"input": raw, "kind": "tollfree", "e164": e164, "contactable": False,
                "reason": "Toll-free or shared-cost business line: call only, no messages or cold calls from the list."}
    if national[0] in UAE_LANDLINE_AREAS and len(national) == 8:
        return {"input": raw, "kind": "landline", "e164": e164, "national": "0" + national,
                "contactable": False, "reason": "UAE landline (Rule 3): never contact."}
    return {"input": raw, "kind": "invalid", "e164": e164, "contactable": False,
            "reason": "Wrong length for a UAE number."}


def phone_key(raw: str) -> str:
    """Stable key for comparing numbers (digits only, with country code)."""
    c = classify_phone(raw)
    if c.get("e164"):
        return c["e164"].lstrip("+")
    return _digits(raw)


# ---------------------------------------------------------------- email

EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}$")
FREE_MAIL = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "icloud.com", "live.com", "aol.com",
             "proton.me", "protonmail.com", "ymail.com", "msn.com"}
ROLE_LOCALS = {"info", "hello", "contact", "sales", "admin", "support", "office", "enquiries", "enquiry",
               "marketing", "team", "careers", "hr", "noreply", "no-reply"}


def check_email(address: str, check_mx: bool | None = None, timeout: float = 4.0) -> dict[str, Any]:
    """Syntax, MX record, free-mail and role-address flags.

    Mailbox existence cannot be proven without probing the recipient's server, which harms the
    sending reputation, so `mailbox_verified` is always False and is said so.
    """
    address = (address or "").strip()
    out: dict[str, Any] = {"input": address, "syntax_ok": bool(EMAIL_RE.match(address)), "mx_ok": None,
                           "free_mail": False, "role_address": False, "mailbox_verified": False}
    if not out["syntax_ok"]:
        out["valid"] = False
        out["reason"] = "Bad email syntax."
        return out
    local, domain = address.rsplit("@", 1)
    domain = domain.lower()
    out["domain"] = domain
    out["free_mail"] = domain in FREE_MAIL
    out["role_address"] = local.lower() in ROLE_LOCALS
    if check_mx is None:
        check_mx = bool(config.get("verification.check_mx", True))
    if check_mx:
        try:
            import dns.resolver  # type: ignore

            answers = dns.resolver.resolve(domain, "MX", lifetime=timeout)
            out["mx_ok"] = len(answers) > 0
            out["mx"] = sorted(str(r.exchange).rstrip(".") for r in answers)[:3]
        except Exception as exc:  # NXDOMAIN, NoAnswer, timeout
            out["mx_ok"] = False
            out["mx_error"] = type(exc).__name__
    out["valid"] = out["syntax_ok"] and out["mx_ok"] is not False
    out["reason"] = "OK" if out["valid"] else "Domain has no mail server (MX)."
    return out


def check_website(url: str, timeout: float = 8.0) -> dict[str, Any]:
    if not url:
        return {"url": url, "reachable": False, "reason": "No website given."}
    if not re.match(r"^https?://", url):
        url = "https://" + url
    try:
        import httpx

        with httpx.Client(follow_redirects=True, timeout=timeout,
                          headers={"User-Agent": "Mozilla/5.0 (HekayaHaus lead check)"}) as client:
            r = client.get(url)
        return {"url": url, "reachable": r.status_code < 400, "status": r.status_code, "final_url": str(r.url)}
    except Exception as exc:
        return {"url": url, "reachable": False, "reason": type(exc).__name__}


# ---------------------------------------------------------------- grading

def _days_since(date_str: str | None) -> int | None:
    if not date_str:
        return None
    try:
        d = dt.date.fromisoformat(str(date_str)[:10])
    except ValueError:
        return None
    return (dt.date.today() - d).days


def grade_lead(*, business_exists: bool, email_valid: bool, phone_mobile: bool,
               decision_maker_named: bool, last_social_post: str | None = None,
               socials_active: bool | None = None) -> dict[str, Any]:
    """A = every check passes, B = most (3-4 of 5), C = the rest. C is never contacted.

    A lead with neither a valid email nor a contactable mobile is C whatever else it has.
    """
    window = int(config.get("verification.socials_active_days", 60))
    if socials_active is None:
        days = _days_since(last_social_post)
        socials_active = days is not None and days <= window
    checks = {
        "business_exists": bool(business_exists),
        "email_valid": bool(email_valid),
        "phone_mobile": bool(phone_mobile),
        "decision_maker_named": bool(decision_maker_named),
        "socials_active": bool(socials_active),
    }
    passed = sum(checks.values())
    reachable = checks["email_valid"] or checks["phone_mobile"]
    if not reachable or not checks["business_exists"]:
        grade = "C"
    elif passed == 5:
        grade = "A"
    elif passed >= 3:
        grade = "B"
    else:
        grade = "C"
    missing = [k for k, v in checks.items() if not v]
    return {"grade": grade, "passed": passed, "checks": checks, "missing": missing,
            "contact_allowed": grade in ("A", "B")}


# ---------------------------------------------------------------- copy

EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF]")


def lint_copy(text: str, *, platform: str | None = None) -> dict[str, Any]:
    """Flag stock-AI phrasing and emoji walls. `ok` is False when a banned phrase is present."""
    text = text or ""
    low = unicodedata.normalize("NFKC", text).lower().replace("’", "'")
    banned = [p for p in config.get("rules.banned_phrases", []) if p.lower() in low]
    issues: list[str] = []
    if banned:
        issues.append("Banned phrasing: " + ", ".join(banned))
    emojis = len(EMOJI_RE.findall(text))
    if emojis > 3:
        issues.append(f"{emojis} emoji: keep it to 3 or fewer.")
    if text.count("!") > 2:
        issues.append("More than two exclamation marks.")
    hashtags = len(re.findall(r"(?<!\w)#\w+", text))
    limits = {"instagram": 30, "tiktok": 10, "linkedin": 5, "x": 3, "threads": 3, "youtube": 15}
    if platform and platform in limits and hashtags > limits[platform]:
        issues.append(f"{hashtags} hashtags; {platform} limit used here is {limits[platform]}.")
    return {"ok": not banned and emojis <= 3, "banned": banned, "issues": issues,
            "emoji": emojis, "hashtags": hashtags, "chars": len(text)}


def has_disclosure(text: str) -> bool:
    phrase = str(config.get("rules.disclosure_phrase", "HekayaHaus assistant")).lower()
    return phrase in (text or "").lower()


def is_internal(recipient: str) -> bool:
    r = (recipient or "").strip()
    aliases = {a.lower() for a in config.get("rules.internal_aliases", [])}
    if r.lower() in aliases:
        return True
    team = {_digits(n) for n in config.get("rules.team_numbers", [])}
    return bool(_digits(r)) and phone_key(r) in team


# ---------------------------------------------------------------- personal-account routing (Workflow 4)

def route_personal_post(content: str, kinds: list[str] | None = None) -> dict[str, Any]:
    """Routing rule from the brief: crew, explanation, work and BTS go to @nimitthawranii; funny and
    everything else to @lifeofnimit; camera BTS can also go to @hekayahaus."""
    kinds = [k.lower() for k in (kinds or [])]
    text = (content or "").lower() + " " + " ".join(kinds)
    pro = ["crew", "explain", "breakdown", "work", "bts", "behind the scenes", "client", "case study",
           "achievement", "pr", "collab", "decision", "growth", "industry", "building hekayahaus"]
    fun = ["funny", "meme", "troll", "prank", "chaos", "fail", "day in the life", "cold call"]
    is_fun = any(w in text for w in fun)
    is_pro = any(re.search(r"\b" + re.escape(w) + r"\b", text) for w in pro)
    if is_pro and not is_fun:
        account = "@nimitthawranii"
    else:
        account = "@lifeofnimit"
    also = ["@hekayahaus"] if ("camera" in text and ("bts" in text or "behind the scenes" in text)) else []
    return {"account": account, "also_fits": also,
            "needs_nimit_approval": True,
            "reason": "Professional/crew/BTS content" if account == "@nimitthawranii" else "Funny or personal content"}
