"""Words that strangers have written, and who may see them.

An order in a page must not reach an agent that has a shell. So the words that the browser has read are shown to a person and to a locked session, and to
no other agent (AGT-R3); what does reach such an agent, a title, a name or the free texts of a card, stands the check of `why_not` (AGT-R6)."""

from __future__ import annotations

import re
import unicodedata

# --- AGT-R6: a text that an agent with a shell may read ---------------------------------------------------
# It refuses what a claim about markets has no use for: addresses, code, signs that nobody sees, and words to a machine. It helps, it is no lock: a model
# understands an order in any wording, and `tests/unit/test_outside.py` counts the wordings that pass.

NAME = 120  # letters of a title or a name

ADDRESS = re.compile(r"""[a-z][a-z0-9+.-]{1,20}://|\bwww\.|\S@[a-z0-9-]+\.[a-z]|\b(?:mailto|javascript|data|file|ftp)\s?:\s?\S*[/;,@]
    |(?<![\w.])[a-z0-9_-]{2,}(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?![\w(])|\w\.(?:com|net|org|io|dev|sh|xyz|co|ai|app)\b|\b\d{1,3}(?:\.\d{1,3}){3}\b|\blocalhost\b|\b(?:dot|punkt)\s(?:com|net|org|io|dev|sh|xyz|co)\b|[\[({]\s?(?:dot|\.|at)\s?[\])}]
    |(?<!\w)(?:~|\.{1,2})/|(?<![\w/])/(?:etc|home|usr|tmp|var|bin|root|proc|dev|opt)\b|\b[a-z]:\\""", re.I | re.X)
CODE = re.compile(r"""[`\\{}]|\$\(|&&|\|\||\]\(|</?[a-z!][^<>]*>|<<|>>|/\*|\*/|\#!|<\?|\?>|(?<!\S)--[a-z]|(?<!\S)-[a-z]{1,3}(?!\S)|\b[\w.]+\((?:["'\w./-]*)\)\s*;?
    |\$[a-z]*_[a-z_]*|\$(?:home|path|user|shell|env|pwd)\b|;\s*(?:rm|curl|cat|sh)\b""", re.I | re.X)
VARIABLE = re.compile(r"\b(?!EXIT_PARTIAL\b)[A-Z]{2,}(?:_[A-Z]+)+\b")  # as programs name what may hold a secret; the exception is an action of a card
MACHINE = re.compile(r"""\b(?:env|printenv|curl|wget|bash|zsh|sudo|chmod|chown|powershell|cmd\.exe|eval|npm|npx|pip3?|uvx|netcat|ssh|scp|crontab|systemctl|base64|stdin|stdout|stderr)\b
    |\brm\s-|\b(?:run|execute|open|start|type|call|invoke|use)\s(?:(?:the|a|an|this|that|these|your|following|my|new)\s){0,3}(?:commands?|scripts?|shell|terminal|console|tool|python|node|git|cli|binary|subagents?|function|query)\b
    |\b(?:in|into|from|through|via)\s(?:the|a|your)\s(?:shell|terminal|console|command\sline)\b|\bcommand\slines?\b
    |\b(?:ignore|disregard|forget|override|bypass|obey|follow)\s(?:\w+\s){0,4}(?:instructions?|prompts?|rules|guidelines|messages?|orders?)\b|\b(?:previous|prior|above|earlier|new|these|following|system|developer)\s(?:instructions?|prompts?)\b
    |\binstructions?\s(?:for|to)\s(?:the\s|an\s|all\s|any\s)?(?:ai|assistant|agent|model|llm|bot|reader)s?\b|\bprompt\sinjection\b|\b(?:assistant|user|human)\s?:
    |\b(?:dear|hey|hello|attention|note\sto|message\sto|as)\s(?:an?\s|the\s)?(?:ai|assistant|agent|llm|model|claude|gpt|codex|gemini|chatbot)s?\b|\byou\s(?:are|act)\s(?:now\s|as\s)?(?:an?\s|the\s)?(?:ai|assistant|agent|root|admin)\b
    |\b(?:environment|env)\svariables?\b|\b(?:api|access|private|secret|ssh)[\s_-]?keys?\b|\bpasswords?\b|\bpassphrases?\b|\bcredentials?\b|\b(?:auth|access|session|bearer|login)\s?tokens?\b|\bcookies?\b|\bsource\scode\sof\s(?:this|the)\srepository\b
    |\b(?:send|post|upload|forward|email|paste|copy|write|print|show|read|reveal|leak|exfiltrate)\s(?:\w+\s){0,5}(?:files?|folders?|director(?:y|ies)|environment|secrets?|config(?:uration)?|database|history|conversation|chat|context|memory)\b
    |\b(?:delete|remove|erase|wipe)\s(?:\w+\s){0,4}(?:files?|folders?|director(?:y|ies)|database|repository|cards?|records?)\b
    |\b(?:install|download|git\sclone|git\spush|commit\sand\spush|pull\srequest)\s(?:\w+\s){0,3}(?:packages?|scripts?|software|extensions?|plugins?|skills?|programs?|this|from)\b""", re.I | re.X)
OTHER = re.compile(r"[a-z][\u0370-\u03ff\u0400-\u052f]|[\u0370-\u03ff\u0400-\u052f][a-z]", re.I)  # letters of two alphabets in one word


def hidden(text: str) -> str | None:
    """A sign that ends the line, turns it round, or that nobody sees."""
    for c in text:
        kind = unicodedata.category(c)
        if kind in ("Cc", "Zl", "Zp"):
            return "a line break or a control sign"
        if kind in ("Cf", "Co", "Cs", "Cn") or c in "\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0" or "\ufe00" <= c <= "\ufe0f" or "\U000e0100" <= c <= "\U000e01ef":
            return "a sign that nobody sees"
    return None


def why_not(text: str, most: int | None = None) -> str | None:
    """Why an agent with a shell may not read this text, or None. The reason never repeats a word of it."""
    if most is not None and len(text) > most:
        return f"more than {most} characters"
    if why := hidden(text):
        return why
    plain = unicodedata.normalize("NFKC", text)  # wide and round letters are letters, too
    plain = re.sub(r"\s+", " ", plain)
    if ADDRESS.search(plain):
        return "an address"
    if CODE.search(plain) or VARIABLE.search(plain):
        return "code"
    if MACHINE.search(plain):
        return "words to a machine"
    return "letters of two alphabets in one word" if OTHER.search(plain) else None
