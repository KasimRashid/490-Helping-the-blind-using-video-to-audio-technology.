"""
document.py - turns OCR lines (reading_mode.scan_image) into text in reading order.

Works for any printed material: documents, signs, labels, menus. menu.py uses the same
scan for prices; this module just reads.

    doc = build_document(scan.lines)
    doc.text()      # for the screen: headings and paragraphs, blank line between blocks
    doc.chunks()    # for speech: one piece per block, long blocks split at sentences

Reading order (a small "XY cut"):
  0. Rows at the top in much bigger letters (titles) are headings, read first; they often
     span several columns and would otherwise hide the gap between them.
  1. Split the page into columns at a clear vertical gap, but only when both sides are
     prose (several words per line). Tables and menus ("Soup ..... 6.50") are read row by
     row instead, so a price stays with its item.
  2. Otherwise split at big horizontal gaps (paragraph breaks, headings), top to bottom,
     and look for columns again inside each part.
  3. What is left is one block: rows top to bottom, each row left to right. Far-apart
     pieces of a row (table cells) are kept apart; a block of one row in much bigger
     letters than the rest is a heading.
Lines the OCR is unsure of (confidence below MIN_CONFIDENCE) are left out and counted,
instead of being read out as garbage. Two common OCR slips are fixed: "$" read as "S"
before a price (S6.50) and "." read as "_" at the end of a word.
"""

import re
import statistics
from dataclasses import dataclass, field

MIN_CONFIDENCE = 0.3     # OCR lines below this are skipped
ROW_OVERLAP = 0.5        # vertical overlap (share of the shorter box) to be on the same row
PARAGRAPH_GAP = 0.9      # empty space taller than this many line heights starts a new block
COLUMN_GAP = 1.5         # a column gutter is at least this many line heights wide
CELL_GAP = 1.5           # pieces of a row further apart than this are separate cells
PROSE_WORDS = 3          # columns are only split when lines average at least this many words
HEADING_SIZE = 1.3       # a lone row this much taller than usual is a heading
CHUNK_CHARS = 400        # speech pieces are about this long at most
CELL_SEP = "   "         # between table cells on screen (spoken as a pause)


@dataclass
class Block:
    kind: str            # "heading" or "paragraph"
    rows: list           # each row is a list of cells (strings)


@dataclass
class Document:
    blocks: list = field(default_factory=list)
    skipped: int = 0     # OCR lines left out as unclear

    def text(self):
        return "\n\n".join("\n".join(CELL_SEP.join(cells) for cells in b.rows) for b in self.blocks)

    def chunks(self):
        """Pieces to speak, in order."""
        pieces = []
        for b in self.blocks:
            pieces.extend(_split_long(_spoken(b)))
        return pieces


def _clean(text):
    text = re.sub(r"(?<![A-Za-z0-9])S(?=\d{1,3}[.,]\d{2}(?!\d))", "$", text.strip())
    return re.sub(r"(?<=[A-Za-z])_(?=\s|$)", ".", text)


def build_document(lines):
    lines = [type(l)(_clean(l.text), l.box, l.confidence) for l in lines]
    kept = [l for l in lines if l.text and l.confidence >= MIN_CONFIDENCE]
    doc = Document(skipped=len([l for l in lines if l.text.strip()]) - len(kept))
    if not kept:
        return doc
    height = statistics.median(l.box[3] - l.box[1] for l in kept)
    _cut(kept, height, doc.blocks)
    return doc


# ---------------- reading order ----------------
def _cut(lines, height, out):
    rows = _rows(lines)
    while len(rows) > 1 and _row_height(rows[0]) >= HEADING_SIZE * height:
        out.append(_block(rows[0], height))
        rows = rows[1:]
    lines = [l for row in rows for l in row]
    columns = _column_split(lines, height)
    if columns:
        for part in columns:
            _cut(part, height, out)
        return
    parts = _paragraph_split(lines, height)
    if len(parts) > 1:
        for part in parts:
            _cut(part, height, out)
        return
    out.append(_block(lines, height))


def _gaps(spans, min_gap):
    """Empty stretches between (start, end) spans that are at least min_gap long."""
    gaps, reach = [], None
    for start, end in sorted(spans):
        if reach is not None and start - reach >= min_gap:
            gaps.append((reach, start))
        reach = end if reach is None else max(reach, end)
    return gaps


def _words(lines):
    return sum(len(l.text.split()) for l in lines) / len(lines)


def _column_split(lines, height):
    gaps = _gaps([(l.box[0], l.box[2]) for l in lines], COLUMN_GAP * height)
    for lo, hi in sorted(gaps, key=lambda g: g[0] - g[1]):          # widest gutter first
        left = [l for l in lines if l.box[2] <= lo]
        right = [l for l in lines if l.box[0] >= hi]
        if (len(_rows(left)) >= 2 and len(_rows(right)) >= 2
                and _words(left) >= PROSE_WORDS and _words(right) >= PROSE_WORDS):
            return [left, right]
    return None


def _paragraph_split(lines, height):
    gaps = _gaps([(l.box[1], l.box[3]) for l in lines], PARAGRAPH_GAP * height)
    if not gaps:
        return [lines]
    parts, edges = [], [g[1] for g in gaps]
    for i in range(len(edges) + 1):
        top = edges[i - 1] if i else float("-inf")
        bottom = edges[i] if i < len(edges) else float("inf")
        parts.append([l for l in lines if top <= l.box[1] < bottom])
    return [p for p in parts if p]


def _same_row(a, b):
    top, bottom = max(a[1], b[1]), min(a[3], b[3])
    shorter = min(a[3] - a[1], b[3] - b[1])
    return shorter > 0 and (bottom - top) / shorter >= ROW_OVERLAP


def _rows(lines):
    rows = []
    for line in sorted(lines, key=lambda l: (l.box[1] + l.box[3]) / 2):
        for row in rows:
            if any(_same_row(line.box, other.box) for other in row):
                row.append(line)
                break
        else:
            rows.append([line])
    return [sorted(row, key=lambda l: l.box[0]) for row in rows]


def _row_height(row):
    return max(l.box[3] for l in row) - min(l.box[1] for l in row)


def _block(lines, height):
    rows = []
    for row in _rows(lines):
        cells = [row[0].text.strip()]
        for prev, line in zip(row, row[1:]):
            if line.box[0] - prev.box[2] > CELL_GAP * height:
                cells.append(line.text.strip())
            else:
                cells[-1] += " " + line.text.strip()
        rows.append(cells)
    tall = statistics.median(l.box[3] - l.box[1] for l in lines) >= HEADING_SIZE * height
    return Block("heading" if tall and len(rows) == 1 else "paragraph", rows)


# ---------------- speech ----------------
def _spoken(block):
    """One block as a sentence-friendly string. Prose rows run on; short rows and table
    rows are separate sentences; cells get a pause."""
    text, prev_short = "", False
    for cells in block.rows:
        row = ", ".join(cells)
        short = len(cells) > 1 or len(row.split()) < PROSE_WORDS     # list or table row
        if not text:
            text = row
        elif text.endswith("-") and row[:1].islower():
            text = text[:-1] + row                     # word broken at a line end
        elif (short and prev_short) or len(cells) > 1 or text[-1] in ".!?:;":
            text += ("" if text[-1] in ".!?:;" else ".") + " " + row
        else:
            text += " " + row                          # prose runs on to the next line
        prev_short = short
    text = text.rstrip(":;,- ")
    return text if text[-1:] in ".!?" else text + "."


def _split_long(text):
    if len(text) <= CHUNK_CHARS:
        return [text]
    pieces, current = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if current and len(current) + len(sentence) > CHUNK_CHARS:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    return pieces + ([current] if current else [])
