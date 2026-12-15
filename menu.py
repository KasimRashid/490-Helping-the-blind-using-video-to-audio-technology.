# Menu parsing and preset questions.
#
# build_menu(lines) pairs item names with prices from OCR lines (text + box + confidence).
# A price belongs to the nearest item text to its LEFT on the SAME ROW and in the SAME
# COLUMN. Columns come from price lanes: price x-positions are grouped across all rows, and
# two neighbouring lanes are separate columns when a priced item starts between them.
# Anything unclear is skipped instead of guessed:
#   - a price lined up with two different item lines
#   - an item with more than one price (e.g. small / large), including "$12.00 / $18.00"
#     read as one line and a second price read with low confidence
#   - a low-confidence price
#
# Some engines (EasyOCR) return one box per word ("Grilled", "Salmon"). Neighbouring words on
# the same row are joined into one line first, so the price goes with the whole name.
#
# OCR often reads "$" as "S" (S8.50). "S" counts as "$" only before a full two-decimal price
# that stands alone or follows a separator, so names starting with S are never prices.
# OCR also reads "$" as a digit ("$17.50" -> "817.50", "$7.75" -> "87.75"), often with high
# confidence. A price without "$" whose first digit looks like "$" (3, 4, 5, 8) and is followed
# by a whole price is unclear when the page shows "$" elsewhere, or when it is $300 or more.
#
# MenuSession keeps the current menu and the scan it came from in memory.
# A failed or empty scan never replaces them.

import math
import re
from dataclasses import dataclass, field

MIN_PRICE_CONFIDENCE = 0.5
ROW_OVERLAP = 0.5            # vertical overlap (fraction of the shorter box) to count as the same row
LANE_PAD = 0.3               # price boxes this close (fraction of box height) share a lane
WORD_GAP = 1.0               # words this close (fraction of box height) on one row are one line

_SEP = r"[\s.\-_:…·]"
_DEC = r"\d{1,3}[.,]\d{2}"
PRICE_ONLY = re.compile(rf"^(?:\$?\s*(\d{{1,3}}(?:[.,]\d{{2}})?)|S({_DEC}))\s*$")
INLINE_PRICE = re.compile(
    rf"^(?P<name>.*?[A-Za-z].*?)"
    rf"(?:{_SEP}*(?P<dollar>\$\s*\d{{1,3}}(?:[.,]\d{{2}})?)|{_SEP}+S?(?P<plain>{_DEC}))\s*$")
# Any price inside a longer text (used to spot more than one price)
PRICE_TOKEN = re.compile(rf"(?:\$\s*\d{{1,3}}(?:[.,]\d{{2}})?|(?<![A-Za-z0-9])S{_DEC}|(?<![\w.,]){_DEC})(?!\d)")
# Text between alternative prices: "/", "|", "or", dashes
CONNECTOR = re.compile(r"[\s/|,\-–]*(?:(?:or|OR|Or)[\s/|,\-–]+)*(?:or|OR|Or)?[\s/|,\-–]*")


@dataclass
class MenuItem:
    name: str
    price: float
    confidence: float


@dataclass
class Menu:
    items: list = field(default_factory=list)
    skipped: list = field(default_factory=list)   # (text, reason)
    source: str = ""


def _to_float(text):
    return float(text.replace("$", "").replace(",", ".").strip())


def parse_price(text):
    """'$12.50' / 'S12.50' / '12,50' / '12' -> 12.5, otherwise None."""
    m = PRICE_ONLY.match(text.strip())
    return _to_float(m.group(1) or m.group(2)) if m else None


def _price_field_count(text):
    """Number of prices when the text is only prices and connectors ('$12.00 / $18.00'), else 0."""
    found = PRICE_TOKEN.findall(text)
    return len(found) if found and CONNECTOR.fullmatch(PRICE_TOKEN.sub(" ", text)) else 0


def _dollar_misread(token, dollar_page):
    """True when a bare price like '817.50' may really be '$17.50' with the "$" read as a digit."""
    token = token.strip()
    whole = re.match(r"\d*", token).group()
    return (token[:1] in "3458" and len(whole) >= 2
            and (dollar_page or len(whole) >= 3))


def parse_limit(text):
    """User's 'under' price: '15', '$15', '15.5', '15.50' -> float; anything else -> None.
    Rejects negatives, NaN, infinity, exponents and other formats."""
    m = re.fullmatch(r"\$?\s*(\d{1,6}(?:\.\d{1,2})?|\.\d{1,2})", (text or "").strip())
    if not m:
        return None
    value = float(m.group(1))
    return value if math.isfinite(value) else None


def _row_overlap(a, b):
    top, bottom = max(a[1], b[1]), min(a[3], b[3])
    shorter = min(a[3] - a[1], b[3] - b[1])
    return shorter > 0 and (bottom - top) / shorter >= ROW_OVERLAP


def _clean_name(text):
    return re.sub(r"[\s.\-_:…]+$", "", text).strip()


def _price_lanes(spans):
    """Groups price x-ranges [(x0, x1, height)] into lanes [[x0, x1]] sorted left to right."""
    lanes = []
    for x0, x1, h in sorted(spans):
        if lanes and x0 <= lanes[-1][1] + LANE_PAD * h:
            lanes[-1][1] = max(lanes[-1][1], x1)
        else:
            lanes.append([x0, x1])
    return lanes


def _lane_of(lanes, x0):
    return max(i for i, lane in enumerate(lanes) if lane[0] <= x0 + 1e-6) if lanes else 0


@dataclass
class _Line:
    text: str
    box: tuple
    confidence: float


def _is_price_text(text):
    return parse_price(text) is not None or _price_field_count(text) >= 2 or CONNECTOR.fullmatch(text)


def _merge_words(lines):
    """Joins neighbouring non-price boxes on the same row ("Tomato" + "Soup") into one line.
    Keeps the reading order of each line's first word. Prices are never joined."""
    groups = []                   # [first index, line]
    for i, line in sorted(enumerate(lines), key=lambda pair: pair[1].box[0]):
        text = line.text.strip()
        if _is_price_text(text):
            groups.append([i, line])
            continue
        for group in groups:
            prev = group[1]
            h = min(prev.box[3] - prev.box[1], line.box[3] - line.box[1])
            gap = line.box[0] - prev.box[2]
            if (not _is_price_text(prev.text.strip()) and not INLINE_PRICE.match(prev.text.strip())
                    and _row_overlap(prev.box, line.box) and -0.5 * h <= gap <= WORD_GAP * h):
                box = (prev.box[0], min(prev.box[1], line.box[1]), max(prev.box[2], line.box[2]),
                       max(prev.box[3], line.box[3]))
                group[1] = _Line(f"{prev.text.strip()} {text}", box, min(prev.confidence, line.confidence))
                group[0] = min(group[0], i)
                break
        else:
            groups.append([i, line])
    return [line for _, line in sorted(groups, key=lambda g: g[0])]


def build_menu(lines, source=""):
    menu = Menu(source=source)
    lines = _merge_words(lines)
    order = {id(line): i for i, line in enumerate(lines)}
    # texts: dicts with line, name, cands (prices found inside the line itself)
    # prices: (line, cands) for standalone prices and whole price fields
    # A candidate is (value or None if ambiguous, confidence, clear)
    texts, prices = [], []
    spans = []                    # (x0, x1, row box) of every price on the page
    dollar_page = any(token[:1] in "$S" for line in lines for token in PRICE_TOKEN.findall(line.text))

    for line in lines:
        text = line.text.strip()
        conf = line.confidence
        clear = conf >= MIN_PRICE_CONFIDENCE
        value = parse_price(text)
        if value is not None and _dollar_misread(text, dollar_page):
            clear = False
        count = 0 if value is not None else _price_field_count(text)
        if value is not None or count >= 2:
            cands = [(value, conf, clear)] if value is not None else [(None, conf, clear)] * count
            prices.append((line, cands))
            spans.append((line.box[0], line.box[2], line.box))
            continue
        if CONNECTOR.fullmatch(text):     # a lone "/" or "or" between alternative prices
            continue
        entry = {"line": line, "name": _clean_name(text), "cands": []}
        m = INLINE_PRICE.match(text)
        if m:  # "Burger ..... 12.99" read as one line
            price_group = "dollar" if m.group("dollar") else "plain"
            name = _clean_name(m.group("name"))
            if PRICE_TOKEN.search(name):  # "Fish Tacos $12.00 / $18.00"
                entry["cands"] = [(None, conf, clear)] * 2
            else:
                entry["name"] = name
                if (price_group == "plain" and text[m.start("plain") - 1] != "S"
                        and _dollar_misread(m.group("plain"), dollar_page)):
                    clear = False
                entry["cands"] = [(_to_float(m.group(price_group)), conf, clear)]
            # Estimate where the price sits inside the box, for the price lanes
            start = line.box[0] + (line.box[2] - line.box[0]) * m.start(price_group) / max(len(text), 1)
            spans.append((start, line.box[2], line.box))
        texts.append(entry)

    # Price lanes across all rows. Neighbouring lanes are different columns when an item that
    # has a price further right starts between them.
    lanes = _price_lanes([(x0, x1, b[3] - b[1]) for x0, x1, b in spans])
    span_lanes = [(_lane_of(lanes, x0), x0, b) for x0, _, b in spans]
    column_left = [-math.inf] * len(lanes)   # items for lane k must start at or after this x
    for j in range(len(lanes) - 1):
        gap_lo, gap_hi = lanes[j][1], lanes[j + 1][0]
        split = any(gap_lo < t["line"].box[0] < gap_hi and
                    any(k > j and x0 > t["line"].box[0] and _row_overlap(b, t["line"].box)
                        for k, x0, b in span_lanes)
                    for t in texts)
        if split:
            for k in range(j + 1, len(lanes)):
                column_left[k] = max(column_left[k], gap_lo)

    # Assign each standalone price to the nearest text on its left, same row and column
    assigned = {id(t["line"]): list(t["cands"]) for t in texts}
    for pline, cands in prices:
        clear = all(c[2] for c in cands)
        if not clear:
            menu.skipped.append((pline.text, "unclear price"))
        edge = column_left[_lane_of(lanes, pline.box[0])] if lanes else -math.inf
        left = [t["line"] for t in texts
                if _row_overlap(t["line"].box, pline.box)
                and t["line"].box[2] <= pline.box[0] + 2 and t["line"].box[0] >= edge]
        if not left:
            if clear:
                menu.skipped.append((pline.text, "price with no item"))
            continue
        nearest = max(t.box[2] for t in left)
        # Text lines in the nearest "slot" (ends within one box-height of the nearest)
        slot = [t for t in left if nearest - t.box[2] < (pline.box[3] - pline.box[1])]
        if len(slot) > 1:
            menu.skipped.append((pline.text, "price lines up with more than one item"))
            continue
        assigned[id(slot[0])].extend(cands)

    found_items = []              # (line index, MenuItem) so output keeps OCR reading order
    for t in texts:
        line, found = t["line"], assigned[id(t["line"])]
        if len(found) > 1:
            menu.skipped.append((line.text, "more than one price"))
        elif len(found) == 1 and found[0][2] and found[0][0] is not None:
            value, conf, _ = found[0]
            found_items.append((order[id(line)], MenuItem(t["name"], value, min(conf, line.confidence))))
        elif len(found) == 1:
            menu.skipped.append((line.text, "unclear price"))
        else:
            menu.skipped.append((line.text, "no price"))

    menu.items = [item for _, item in sorted(found_items, key=lambda pair: pair[0])]
    return menu


# ---------------- Preset questions ----------------
def format_price(value):
    return f"${value:.2f}"


def read_menu(menu):
    if not menu.items:
        return "No menu items with prices were found."
    parts = [f"{item.name}, {format_price(item.price)}" for item in menu.items]
    return f"{len(menu.items)} items. " + ". ".join(parts) + "."


def find_price(menu, name):
    key = name.strip().lower()
    matches = [item for item in menu.items if item.name.strip().lower() == key]
    if not matches:
        return f"I could not find a price for {name}."
    prices = sorted({item.price for item in matches})
    if len(prices) > 1:
        listed = ", ".join(format_price(p) for p in prices)
        return f"{matches[0].name} is listed more than once with different prices: {listed}."
    return f"{matches[0].name} costs {format_price(prices[0])}."


def items_under(menu, limit):
    cheap = sorted((i for i in menu.items if i.price < limit), key=lambda i: i.price)
    if not cheap:
        return f"Nothing on this menu is under {format_price(limit)}."
    parts = [f"{i.name}, {format_price(i.price)}" for i in cheap]
    return f"{len(cheap)} items under {format_price(limit)}: " + ". ".join(parts) + "."


# ---------------- Current menu ----------------
class MenuSession:
    """Holds the current menu and the scan it was built from (text, boxes, confidence).
    Only a scan that produced priced items replaces them; they are always replaced together."""

    def __init__(self):
        self.menu = None
        self.scan = None

    def offer(self, menu, scan=None):
        """Returns a short status message describing what happened."""
        if menu is None or not menu.items:
            if self.menu is not None:
                return (f"No priced items found. Still using the previous menu"
                        f"{' from ' + self.menu.source if self.menu.source else ''}.")
            return "No priced items found. No menu loaded."
        self.menu, self.scan = menu, scan
        skipped = f" {len(menu.skipped)} lines had no clear price." if menu.skipped else ""
        return f"Menu loaded with {len(menu.items)} items.{skipped}"

    def scanning(self, source):
        """Status while a replacement scan runs; says when the previous menu is still in use."""
        if self.menu is not None:
            return (f"Scanning {source}... Still using the previous menu"
                    f"{' from ' + self.menu.source if self.menu.source else ''} until it succeeds.")
        return f"Scanning {source}..."

    def failed(self, reason):
        if self.menu is not None:
            return (f"{reason} Still using the previous menu"
                    f"{' from ' + self.menu.source if self.menu.source else ''}.")
        return f"{reason} No menu loaded."
