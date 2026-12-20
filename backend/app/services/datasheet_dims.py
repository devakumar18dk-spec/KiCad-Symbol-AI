"""Deterministic reader for the package-outline dimension tables printed in datasheets.

Datasheets state a package's geometry with JEDEC-style symbols:

    e   pitch                         E   overall width  (lead tip to lead tip for leaded parts, body for no-lead)
    D   overall length                E1  body width     D1  body length (leaded parts)
    L   foot / terminal length        b   lead / terminal width
    E2/D2  exposed-pad width / length (no-lead parts)
    A   overall height (read as the maximum)   A1  standoff, body underside to board (read as the middle of min..max)

PDF text extraction flattens those tables in several ways (a row per line, a cell per line, mm and inch columns side by
side, "6.00 BSC", "0.40 - 1.27", "A - - 1.75"), so this module works on a stream of whitespace-separated tokens:
a symbol token followed by number tokens is a row.  Nothing is guessed: every value keeps the quote it came from, and
callers cross-check the values (catalog, plausibility, pin count) before trusting them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

SYMBOLS = ("E1", "E2", "D1", "D2", "A1", "E", "D", "A", "e", "L", "b")
DASHES = {"-", "–", "—", "−", "--"}
QUALS = {"BSC", "REF", "BASIC", "TYP", "NOM", "TYP."}
_NUM = re.compile(r"^\(?(\d{1,2}\.\d{1,3})\)?(BSC|REF|BASIC|TYP)?[,;]?$")
_RANGE = re.compile(r"^(\d{1,2}\.\d{1,3})[-–—](\d{1,2}\.\d{1,3})$")
MAX_GAP_TOKENS = 45     # rows further apart than this belong to different tables
MAX_SLOTS = 8


@dataclass
class Row:
    symbol: str
    slots: list[float | None]
    quals: set[str]
    quote: str
    nom: float
    lo: float | None = None
    hi: float | None = None

    @property
    def mid(self) -> float:
        """Centre of the min..max range when both ends are stated, else the single/nominal value."""
        if self.lo is not None and self.hi is not None:
            return round((self.lo + self.hi) / 2, 4)
        return self.nom

    @property
    def tol(self) -> float | None:
        return round((self.hi - self.lo) / 2, 4) if self.lo is not None and self.hi is not None else None


@dataclass
class Table:
    rows: dict[str, Row] = field(default_factory=dict)
    start: int = 0
    end: int = 0
    title: str = ""
    pins_hint: int | None = None
    quote: str = ""

    def row(self, symbol: str) -> Row | None:
        return self.rows.get(symbol)


@dataclass(frozen=True)
class SizeLine:
    name: str
    pins: int
    length: float      # first number of "L mm x W mm" (along the pin rows)
    width: float       # second number
    quote: str


def _to_row(symbol: str, slots: list[float | None], quals: set[str], quote: str) -> Row | None:
    nums = [v for v in slots if v is not None]
    if not nums:
        return None
    # mm columns come first; an inch tail is recognised by a value ~ first/25.4
    first = nums[0]
    cut = len(slots)
    for k, v in enumerate(slots):
        if k and v is not None and v < first / 10 and abs(v * 25.4 - first) / first < 0.06:
            cut = k
            break
    slots = slots[:cut][:3]
    if len(slots) == 1:
        lo = hi = None
        nom = slots[0]
    elif len(slots) == 2:
        lo, hi = slots
        nom = round((lo + hi) / 2, 4) if lo is not None and hi is not None else (lo if lo is not None else hi)
    else:
        lo, nom, hi = slots
        if nom is None and lo is not None and hi is not None:
            nom = round((lo + hi) / 2, 4)
        if nom is None:
            nom = lo if lo is not None else hi
    if nom is None:
        return None
    if lo is not None and hi is not None and lo > hi:
        lo, hi = hi, lo
    return Row(symbol, slots, quals, quote, float(nom), lo, hi)


def _tokens(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(), m.start(), m.end()) for m in re.finditer(r"\S+", text)]


def _pins_hint(window: str) -> int | None:
    for rx in (r"Number\s+of\s+(?:Pins|Leads|Terminals)\s*(?:N\s*)?(\d{1,3})(?!\d|\.)",
               r"(?<![A-Za-z0-9.])N\s+(\d{1,3})(?![\d.])",
               r"(\d{1,3})[-\s]?(?:Lead|Pin|Ld|Terminal|Contact)\b"):
        m = re.search(rx, window, re.I if "Lead" in rx else 0)
        if m:
            return int(m.group(1))
    return None


def parse_tables(text: str) -> list[Table]:
    """All dimension tables found in `text`, in document order. A table needs >= 3 recognised rows incl. D/E/E1."""
    toks = _tokens(text)
    rows: list[tuple[int, int, Row, int, int]] = []   # (first token idx, last token idx, row, char start, char end)
    i = 0
    while i < len(toks):
        tok = toks[i][0]
        if tok in SYMBOLS:
            slots: list[float | None] = []
            quals: set[str] = set()
            j = i + 1
            while j < len(toks) and len(slots) < MAX_SLOTS:
                t = toks[j][0]
                m = _NUM.match(t)
                r = _RANGE.match(t)
                if m:
                    slots.append(float(m.group(1)))
                    if m.group(2):
                        quals.add(m.group(2))
                elif r:
                    slots += [float(r.group(1)), float(r.group(2))]
                elif t in DASHES:
                    slots.append(None)
                elif t.upper() in QUALS:
                    quals.add(t.upper().rstrip("."))
                else:
                    break
                j += 1
            if any(v is not None for v in slots):
                quote = re.sub(r"\s+", " ", text[toks[i][1]:toks[j - 1][2]]).strip()
                row = _to_row(tok, slots, quals, quote)
                if row:
                    rows.append((i, j - 1, row, toks[i][1], toks[j - 1][2]))
                i = j
                continue
        i += 1

    tables: list[Table] = []
    cur: list[tuple[int, int, Row, int, int]] = []
    for item in rows:
        if cur and item[0] - cur[-1][1] > MAX_GAP_TOKENS:
            tables.append(_make_table(text, cur, tables))
            cur = []
        cur.append(item)
    if cur:
        tables.append(_make_table(text, cur, tables))
    return [t for t in tables if len(t.rows) >= 3 and any(s in t.rows for s in ("D", "E", "E1", "D1"))]


def _make_table(text: str, items, previous: list[Table]) -> Table:
    start, end = items[0][3], items[-1][4]
    floor = previous[-1].end if previous else 0
    title = re.sub(r"\s+", " ", text[max(floor, start - 260):start]).strip()
    t = Table(start=start, end=end, title=title)
    for _a, _b, row, _s, _e in items:
        t.rows.setdefault(row.symbol, row)   # first occurrence wins: later duplicates are usually notes
    t.pins_hint = _pins_hint(text[max(floor, start - 260):end])
    t.quote = re.sub(r"\s+", " ", text[start:end]).strip()[:200]
    return t


def pick_table(tables: list[Table], *, words: tuple[str, ...], pins: int, pitch: float | None) -> tuple[Table | None, int]:
    """Best table for a (package words, pin count, pitch) candidate, with its score. None if nothing is convincing."""
    best: tuple[int, Table] | None = None
    for t in tables:
        score = 0
        hint = t.pins_hint
        if hint is None:   # "SO-8 mechanical data": a pin count written right after the package name in the title
            for w in words:
                m = re.search(r"(?<![A-Za-z0-9])%s[-\s]?\(?(\d{1,3})(?![\d.])" % re.escape(w), t.title)
                if m:
                    hint = int(m.group(1))
                    break
        if hint is not None:
            score += 4 if hint == pins else -6
        if any(re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(w), t.title) for w in words):
            score += 3
        e = t.rows.get("e")
        if pitch is not None and e is not None:
            score += 2 if abs(e.nom - pitch) < 0.011 else -4
        if best is None or score > best[0]:
            best = (score, t)
    if best is None:
        return None, 0
    # a lone table with no contradicting evidence is acceptable; otherwise demand positive support
    if best[0] >= 3 or (len(tables) == 1 and best[0] >= 0):
        return best[1], best[0]
    return None, best[0]


_SIZE = re.compile(
    r"(?<![A-Za-z0-9])([A-Z][A-Za-z0-9-]{1,8})\s*[\(,]?\s*(\d{1,3})\s*\)?[^0-9\n]{0,14}?"
    r"(\d{1,2}(?:\.\d{1,3})?)\s*mm\s*[×xX*]\s*(\d{1,2}(?:\.\d{1,3})?)\s*mm")


def size_lines(text: str) -> list[SizeLine]:
    """'SOIC (8) 4.90 mm x 3.90 mm' / 'D (SOIC, 8) 4.9 mm x 3.91 mm' style package-size statements."""
    out: list[SizeLine] = []
    flat = re.sub(r"[ \t]+", " ", text)
    for m in _SIZE.finditer(flat):
        name = m.group(1)
        out.append(SizeLine(name, int(m.group(2)), float(m.group(3)), float(m.group(4)),
                            re.sub(r"\s+", " ", m.group(0)).strip()))
    return out
