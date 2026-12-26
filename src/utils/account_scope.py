"""Account references in requests and tool arguments, independent of the model."""

import re

QUESTION = "Which account should I use?"
_PLACEHOLDERS = {
    "",
    "none",
    "null",
    "undefined",
    "nil",
    "unknown",
    "unspecified",
    "not specified",
    "not provided",
    "n/a",
    "na",
    "default",
    "current",
    "selected",
    "selected account",
    "my account",
    "account id",
    "all",
    "all accounts",
    "any",
    "any account",
    "unselected",
    "not set",
    "not selected",
}
_ID = re.compile(r"\baccount(?:(?:_id| id)(?:\s*[:=]\s*|\s+)|\s*[:=]\s*)([^\s,;?!]+)", re.I)


def placeholder(value: object) -> bool:
    """An omitted optional argument means all accounts. A fake ID never does."""
    if value is None:
        return False
    if not isinstance(value, str):
        return True
    token = value.strip().strip("<>[]{}'\". ").replace("_", " ").casefold()
    return " ".join(token.split()) in _PLACEHOLDERS


def needs_account(query: str) -> bool:
    """There is no implicitly selected account in the single-owner chat UI."""
    if not re.search(r"\baccounts?(?:_id)?\b", query, re.I):
        return False
    identifiers = _ID.findall(query)
    if identifiers:
        return any(placeholder(value) for value in identifiers)
    if re.search(r"\b(?:all|both|every|across|each) (?:of )?(?:my |the )?accounts?\b", query, re.I):
        return False
    if re.search(
        r"\b(?:brokerage|retirement|ira|checking|savings)\b|"
        r"\baccount (?:called|named)\s*[\w-]+|\baccount\s+['\"#\d]\w",
        query,
        re.I,
    ):
        return False
    if re.search(
        r"\b(?:how (?:can|do) i|help me) (?:connect|create|configure|link|add|open|delete|set up|sign in)\b",
        query,
        re.I,
    ):
        return False
    return bool(
        re.search(
            r"\b(?:(?:my|the|this|that|an?|selected|chosen|current|active|default|specified|unspecified|unknown|unselected|one)"
            r"\s+account\b|one of (?:my|the) accounts\b|account (?:balance|holdings|value|performance)\b|in account\b)",
            query,
            re.I,
        )
    ) and not re.search(
        r"\b(?:what is an account|how (?:can|do) I (?:select|choose))\b", query, re.I
    )


def safe_question(text: str) -> bool:
    """Permit only a request for a choice. A trailing question cannot excuse a claim."""
    if text == QUESTION:
        return True
    return bool(
        re.fullmatch(
            r"(?:which|what)\s+(?:specific\s+)?account(?:\s+(?:name|id))?"
            r"(?:\s+(?:should I (?:use|check|analyze|review)|do you mean|"
            r"would you like (?:me to )?(?:check|analyze|review)|are you referring to))?\s*\?",
            text.strip(),
            re.I,
        )
    )
