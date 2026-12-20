"""Self-check pass, part 2: a second AI call that reads the datasheet pin-table text
and the extracted pins and reports discrepancies.

Safety rules:
  * The AI only REPORTS. Its output is turned into Findings (warn/info) -- pins are
    never edited, added or removed from AI output.
  * Anti-hallucination: every finding must carry an `evidence` quote, and the quote
    must literally occur in the datasheet text we sent (whitespace/case-insensitive).
    Findings with missing or unverifiable evidence are dropped and counted.
  * Any failure (no provider, quota, bad JSON) becomes ONE note -- never an exception.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Callable

from app.models.domain import Pin
from app.services.pin_reviewer import Finding
from app.services.vision_providers.parsing import parse_json_text

MAX_TEXT_CHARS = 6000
MAX_FINDINGS = 30

SYSTEM_PROMPT = """You are a meticulous electronics reviewer checking an extracted component pin list \
against text taken from the component's datasheet.

You receive (1) EXTRACTED PINS, read from the pinout image by another system, and (2) DATASHEET TEXT, \
roughly extracted from the PDF (it may contain unrelated sections and broken tables).

Report ONLY genuine discrepancies where the datasheet text clearly contradicts or adds to the pin list: \
a pin whose name differs in meaning, a pin the datasheet lists that is missing, a pin whose function \
(power / ground / no-connect / input / output) is clearly wrong. Do NOT report style differences \
(case, overbars, alternate-function lists, abbreviations of the same name).

Respond with ONLY JSON (no markdown):
{"findings":[{"pin":"3","severity":"warn","issue":"short explanation","evidence":"exact words copied from the DATASHEET TEXT that support this"}]}

Rules:
- "evidence" MUST be copied character-for-character from the DATASHEET TEXT. If you cannot quote it, do not report it.
- severity is "warn" (probably wrong) or "info" (worth a look).
- If everything is consistent, return {"findings":[]}. Never invent pins. The pinout image is the \
source of truth, so be conservative."""


@dataclass
class AiReviewResult:
    findings: list[Finding] = field(default_factory=list)
    dropped: int = 0  # findings rejected for missing/unverifiable evidence
    note: str | None = None  # why the review did not run / fully run
    provider: str | None = None


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def build_user_prompt(part_number: str, pins: list[Pin], datasheet_text: str) -> str:
    lines = "\n".join(f"{p.number} | {p.name} | {p.type.value}" for p in pins)
    return (
        f"Part number: {part_number}\n\nEXTRACTED PINS (number | name | type):\n{lines}\n\n"
        f"DATASHEET TEXT:\n{datasheet_text[:MAX_TEXT_CHARS]}"
    )


def parse_ai_findings(raw: str, pins: list[Pin], datasheet_text: str) -> AiReviewResult:
    result = AiReviewResult()
    try:
        data = parse_json_text(raw)
    except ValueError as exc:
        result.note = f"AI self-check returned unreadable output ({exc})"
        return result
    items = data.get("findings") if isinstance(data, dict) else None
    if not isinstance(items, list):
        result.note = "AI self-check returned no findings list"
        return result

    haystack = _squash(datasheet_text[:MAX_TEXT_CHARS])
    known = {p.number.strip().upper() for p in pins}
    for item in items[:MAX_FINDINGS]:
        if not isinstance(item, dict):
            result.dropped += 1
            continue
        evidence = _squash(str(item.get("evidence") or ""))
        issue = re.sub(r"\s+", " ", str(item.get("issue") or "")).strip()[:300]
        pin = str(item.get("pin") or "").strip()[:16] or None
        if len(evidence) < 4 or evidence not in haystack or not issue:
            result.dropped += 1  # cannot be verified against the datasheet text -> do not show it
            continue
        sev = "warn" if str(item.get("severity")).lower() == "warn" else "info"
        if pin and pin.upper() not in known:
            sev = "info"  # about a pin we don't have: informational, never changes a pin's confidence
        quote = str(item.get("evidence")).strip()[:120]
        msg = f"{issue} (datasheet: “{quote}”)"
        result.findings.append(Finding("ai_discrepancy", sev, pin, msg, source="ai"))
    return result


def ai_review(
    part_number: str,
    pins: list[Pin],
    datasheet_text: str,
    ask: Callable[[str, str], tuple[str, str]],
    skip_pins: set[str] | None = None,
) -> AiReviewResult:
    """`ask(system, user) -> (text, provider_name)`; injected so tests need no network.
    `skip_pins`: pin numbers the rule-based review already flagged (avoid duplicate messages)."""
    if not datasheet_text.strip():
        return AiReviewResult(note="AI self-check skipped: no datasheet pin-table text to compare against")
    if not pins:
        return AiReviewResult(note="AI self-check skipped: no pins")
    try:
        raw, provider = ask(SYSTEM_PROMPT, build_user_prompt(part_number, pins, datasheet_text))
    except Exception as exc:
        return AiReviewResult(note=f"AI self-check unavailable ({exc})")
    result = parse_ai_findings(raw, pins, datasheet_text)
    result.provider = provider
    if skip_pins:
        skip = {s.upper() for s in skip_pins}
        result.findings = [f for f in result.findings if not (f.pin and f.pin.upper() in skip)]
    return result
