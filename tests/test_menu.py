import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import menu
from reading_mode import OcrLine


def line(text, x0, y0, x1, y1, conf=0.95):
    return OcrLine(text, (x0, y0, x1, y1), conf)


CLEAN = [
    line("CAFE LUNCH", 40, 40, 400, 85),
    line("Tomato Soup", 40, 150, 260, 175),
    line("6.50", 500, 150, 580, 175),
    line("Cheeseburger", 40, 240, 280, 265),
    line("$13.99", 480, 240, 580, 265),
]

TWO_COLUMN = [
    line("Pancakes", 40, 150, 200, 175), line("8.50", 500, 150, 580, 175),
    line("Club Sandwich", 640, 150, 900, 175), line("12.75", 1080, 150, 1180, 175),
    line("Omelette", 40, 240, 200, 265), line("10.25", 480, 240, 580, 265),
    line("Steak Frites", 640, 240, 880, 265), line("24.00", 1080, 240, 1180, 265),
]

AMBIGUOUS = [
    line("Garlic Bread", 40, 150, 260, 175), line("5.50", 500, 150, 580, 175),
    line("Pizza", 40, 240, 140, 265), line("12.00", 360, 240, 450, 265), line("18.00", 500, 240, 580, 265),
    line("Daily Special", 40, 330, 280, 355),
    line("Tiramisu", 40, 420, 200, 445), line("7.25", 500, 420, 580, 445),
]


class BuildMenuTests(unittest.TestCase):
    def test_clean_scan(self):
        m = menu.build_menu(CLEAN)
        self.assertEqual([(i.name, i.price) for i in m.items], [("Tomato Soup", 6.5), ("Cheeseburger", 13.99)])
        self.assertIn(("CAFE LUNCH", "no price"), m.skipped)

    def test_two_columns_pair_within_column(self):
        prices = {i.name: i.price for i in menu.build_menu(TWO_COLUMN).items}
        self.assertEqual(prices, {"Pancakes": 8.5, "Club Sandwich": 12.75, "Omelette": 10.25, "Steak Frites": 24.0})

    def test_ambiguous_and_missing_prices_are_skipped(self):
        m = menu.build_menu(AMBIGUOUS)
        self.assertEqual({i.name for i in m.items}, {"Garlic Bread", "Tiramisu"})
        self.assertIn(("Pizza", "more than one price"), m.skipped)
        self.assertIn(("Daily Special", "no price"), m.skipped)

    def test_price_between_two_rows_is_skipped(self):
        lines = [line("Soup", 40, 100, 140, 130), line("Salad", 40, 125, 150, 155),
                 line("9.00", 500, 112, 580, 142)]
        m = menu.build_menu(lines)
        self.assertEqual(m.items, [])
        self.assertIn(("9.00", "price lines up with more than one item"), m.skipped)

    def test_low_confidence_price_is_skipped(self):
        m = menu.build_menu([line("Soup", 40, 100, 140, 130), line("9.00", 500, 100, 580, 130, conf=0.2)])
        self.assertEqual(m.items, [])
        self.assertIn(("9.00", "unclear price"), m.skipped)

    def test_inline_price(self):
        m = menu.build_menu([line("Fish Tacos ..... $11.50", 40, 100, 580, 130)])
        self.assertEqual([(i.name, i.price) for i in m.items], [("Fish Tacos", 11.5)])

    def test_parse_price(self):
        self.assertEqual(menu.parse_price("$12.50"), 12.5)
        self.assertEqual(menu.parse_price("12,50"), 12.5)
        self.assertIsNone(menu.parse_price("Soup"))


def pairs(lines):
    return {i.name: i.price for i in menu.build_menu(lines).items}


class DollarReadAsSTests(unittest.TestCase):
    def test_standalone_s_prices(self):
        lines = [line("Tomato Soup", 40, 150, 260, 175), line("S8.50", 500, 150, 580, 175),
                 line("Steak", 40, 240, 140, 265), line("S12.00", 480, 240, 580, 265)]
        self.assertEqual(pairs(lines), {"Tomato Soup": 8.5, "Steak": 12.0})

    def test_s_is_not_a_price_without_two_decimals(self):
        for text in ("S8", "S12", "Soups", "S8.5", "Salad"):
            self.assertIsNone(menu.parse_price(text), text)
        self.assertEqual(menu.parse_price("S12.00"), 12.0)

    def test_inline_s_price_needs_a_separator(self):
        self.assertEqual(pairs([line("Fish Tacos S12.00", 40, 100, 580, 130)]), {"Fish Tacos": 12.0})
        self.assertEqual(pairs([line("Fish Tacos ..... S12.00", 40, 100, 580, 130)]), {"Fish Tacos": 12.0})
        self.assertEqual(pairs([line("Fish TacosS12.00", 40, 100, 580, 130)]), {})
        self.assertEqual(pairs([line("Size S 12.00", 40, 100, 580, 130)]), {"Size S": 12.0})

    def test_s_names_stay_names(self):
        lines = [line("Soups", 40, 100, 140, 130), line("$6.00", 500, 100, 580, 130),
                 line("Specials", 40, 200, 200, 230)]
        m = menu.build_menu(lines)
        self.assertEqual(pairs(lines), {"Soups": 6.0})
        self.assertIn(("Specials", "no price"), m.skipped)


class MultiplePriceTests(unittest.TestCase):
    def test_two_inline_prices_are_skipped(self):
        for text in ("Fish Tacos $12.00 / $18.00", "Fish Tacos S12.00 / S18.00", "Fish Tacos 12.00 18.00"):
            m = menu.build_menu([line(text, 40, 100, 580, 130)])
            self.assertEqual(m.items, [], text)
            self.assertIn((text, "more than one price"), m.skipped)

    def test_whole_price_field_is_ambiguous(self):
        for field in ("$12.00 / $18.00", "S12.00/S18.00", "12.00 or 18.00"):
            m = menu.build_menu([line("Pizza", 40, 100, 140, 130), line(field, 400, 100, 580, 130)])
            self.assertEqual(m.items, [], field)
            self.assertIn(("Pizza", "more than one price"), m.skipped)

    def test_low_confidence_second_price_is_skipped(self):
        lines = [line("Pizza", 40, 100, 140, 130), line("12.00", 360, 100, 450, 130),
                 line("18.00", 500, 100, 580, 130, conf=0.2)]
        m = menu.build_menu(lines)
        self.assertEqual(m.items, [])
        self.assertIn(("Pizza", "more than one price"), m.skipped)

    def test_inline_price_with_separate_alternative(self):
        for extra in ([], [line("/", 300, 100, 310, 130)]):
            lines = [line("Fish Tacos $12.00", 40, 100, 280, 130)] + extra + [line("$18.00", 400, 100, 480, 130)]
            m = menu.build_menu(lines)
            self.assertEqual(m.items, [])
            self.assertIn(("Fish Tacos $12.00", "more than one price"), m.skipped)

    def test_orphan_price_in_other_column_is_not_an_alternative(self):
        lines = [line("Fish Tacos $12.00", 10, 10, 200, 30), line("$17.00", 480, 10, 540, 30),
                 line("Pizza $14.00", 10, 40, 200, 60), line("Salmon", 280, 40, 360, 60),
                 line("$22.00", 480, 40, 540, 60)]
        m = menu.build_menu(lines)
        self.assertEqual(pairs(lines), {"Fish Tacos": 12.0, "Pizza": 14.0, "Salmon": 22.0})
        self.assertIn(("$17.00", "price with no item"), m.skipped)


class ColumnTests(unittest.TestCase):
    def test_right_column_price_without_item_stays_in_its_column(self):
        lines = [line("Soup", 10, 10, 90, 30), line("$8.00", 210, 10, 270, 30), line("$17.00", 480, 10, 540, 30),
                 line("Pizza", 10, 40, 90, 60), line("$14.00", 210, 40, 270, 60),
                 line("Salmon", 280, 40, 360, 60), line("$22.00", 480, 40, 540, 60)]
        m = menu.build_menu(lines)
        self.assertEqual(pairs(lines), {"Soup": 8.0, "Pizza": 14.0, "Salmon": 22.0})
        self.assertIn(("$17.00", "price with no item"), m.skipped)

    def test_mixed_inline_and_separate_prices(self):
        lines = [line("Soup .... 8.00", 10, 10, 200, 30), line("$17.00", 480, 10, 540, 30),
                 line("Pizza", 10, 40, 90, 60), line("$14.00", 150, 40, 200, 60),
                 line("Salmon .... $22.00", 280, 40, 540, 60)]
        m = menu.build_menu(lines)
        self.assertEqual(pairs(lines), {"Soup": 8.0, "Pizza": 14.0, "Salmon": 22.0})
        self.assertIn(("$17.00", "price with no item"), m.skipped)


class WordBoxTests(unittest.TestCase):
    # EasyOCR returns one box per word, sometimes out of reading order (boxes taken from a real run)
    def test_words_of_one_name_are_joined(self):
        lines = [line("Tomato", 37, 141, 171, 179), line("6.50", 499, 141, 583, 179),
                 line("Grilled", 35, 409, 149, 449, 0.73), line("Salmon", 159, 411, 293, 449, 0.64),
                 line("21.00", 477, 411, 583, 449), line("Soup", 174, 134, 277, 188)]
        m = menu.build_menu(lines)
        self.assertEqual([(i.name, i.price) for i in m.items], [("Tomato Soup", 6.5), ("Grilled Salmon", 21.0)])
        self.assertEqual(menu.find_price(m, "tomato soup"), "Tomato Soup costs $6.50.")

    def test_words_are_not_joined_across_columns_or_prices(self):
        lines = [line("French", 36, 318, 160, 358), line("Toast", 171, 321, 271, 359), line("9.00", 499, 321, 583, 359),
                 line("Veggie", 634, 318, 758, 368), line("11.50", 1079, 321, 1183, 359), line("Wrap", 759, 314, 859, 370)]
        self.assertEqual(pairs(lines), {"French Toast": 9.0, "Veggie Wrap": 11.5})

    def test_two_sizes_still_skipped_after_joining(self):
        lines = [line("Pizza", 38, 231, 134, 269), line("Margherita", 144, 231, 300, 269),
                 line("12.00", 329, 231, 433, 269), line("18.00", 479, 231, 583, 269)]
        m = menu.build_menu(lines)
        self.assertEqual(m.items, [])
        self.assertIn(("Pizza Margherita", "more than one price"), m.skipped)


class DollarReadAsDigitTests(unittest.TestCase):
    # EasyOCR read "$17.50" as "817.50" and "$7.75" as "87.75" (Georgia font, confidence 0.6-0.7)
    def test_misread_dollar_on_a_dollar_menu_is_unclear(self):
        lines = [line("Bruschetta", 40, 100, 240, 130), line("S8.00", 500, 100, 580, 130),
                 line("Minestrone Soup", 40, 200, 340, 230), line("87.75", 500, 200, 580, 230, 0.84),
                 line("Lasagna", 40, 300, 200, 330), line("817.50", 480, 300, 580, 330, 0.96)]
        m = menu.build_menu(lines)
        self.assertEqual(pairs(lines), {"Bruschetta": 8.0})
        self.assertIn(("87.75", "unclear price"), m.skipped)
        self.assertIn(("817.50", "unclear price"), m.skipped)

    def test_three_digit_dollar_lookalike_is_unclear_without_dollar_signs(self):
        lines = [line("Lasagna", 40, 300, 200, 330), line("817.50", 480, 300, 580, 330),
                 line("Wine Bottle", 40, 400, 240, 430), line("120.00", 480, 400, 580, 430)]
        self.assertEqual(pairs(lines), {"Wine Bottle": 120.0})

    def test_inline_misread_is_unclear(self):
        lines = [line("Steak $24.00", 40, 100, 400, 130), line("Lasagna ..... 817.50", 40, 200, 400, 230)]
        self.assertEqual(pairs(lines), {"Steak": 24.0})

    def test_ordinary_prices_are_not_affected(self):
        lines = [line("Soup", 40, 100, 140, 130), line("$8.50", 500, 100, 580, 130),
                 line("Salad", 40, 200, 140, 230), line("8.50", 500, 200, 580, 230),
                 line("Steak", 40, 300, 140, 330), line("38.00", 500, 300, 580, 330),
                 line("Fish Tacos S82.00", 40, 400, 580, 430)]
        # Bare 38.00 on a "$" menu could be "$8.00" misread, so only it is skipped
        self.assertEqual(pairs(lines), {"Soup": 8.5, "Salad": 8.5, "Fish Tacos": 82.0})
        self.assertEqual(pairs([line("Steak", 40, 300, 140, 330), line("38.00", 500, 300, 580, 330)]),
                         {"Steak": 38.0})


class LimitTests(unittest.TestCase):
    def test_valid_limits(self):
        for text, value in (("15", 15.0), ("$15", 15.0), (" 12.50 ", 12.5), ("0", 0.0), (".5", 0.5)):
            self.assertEqual(menu.parse_limit(text), value, text)

    def test_invalid_limits(self):
        for text in ("nan", "NaN", "inf", "-inf", "Infinity", "-5", "1e3", "12.345", "", "abc", "1,5", "$", "12..0"):
            self.assertIsNone(menu.parse_limit(text), text)


class QuestionTests(unittest.TestCase):
    def test_two_questions_from_same_scan(self):
        m = menu.build_menu(TWO_COLUMN)
        self.assertEqual(menu.find_price(m, "Steak Frites"), "Steak Frites costs $24.00.")
        self.assertEqual(menu.items_under(m, 15),
                         "3 items under $15.00: Pancakes, $8.50. Omelette, $10.25. Club Sandwich, $12.75.")
        # The menu is not changed by asking
        self.assertEqual(len(m.items), 4)

    def test_unknown_item_and_nothing_under(self):
        m = menu.build_menu(CLEAN)
        self.assertEqual(menu.find_price(m, "Pie"), "I could not find a price for Pie.")
        self.assertEqual(menu.items_under(m, 1), "Nothing on this menu is under $1.00.")

    def test_same_name_with_different_prices_is_ambiguous(self):
        m = menu.Menu(items=[menu.MenuItem("Burger", 9.0, 0.9), menu.MenuItem("burger ", 12.0, 0.9)])
        self.assertEqual(menu.find_price(m, "BURGER"),
                         "Burger is listed more than once with different prices: $9.00, $12.00.")
        same = menu.Menu(items=[menu.MenuItem("Burger", 9.0, 0.9), menu.MenuItem("BURGER", 9.0, 0.9)])
        self.assertEqual(menu.find_price(same, "burger"), "Burger costs $9.00.")
        # Read Menu and What's Under still list both rows
        self.assertEqual(menu.read_menu(m), "2 items. Burger, $9.00. burger , $12.00.")
        self.assertEqual(menu.items_under(m, 15),
                         "2 items under $15.00: Burger, $9.00. burger , $12.00.")

    def test_read_menu(self):
        self.assertEqual(menu.read_menu(menu.build_menu(CLEAN)),
                         "2 items. Tomato Soup, $6.50. Cheeseburger, $13.99.")


class SessionTests(unittest.TestCase):
    def test_failed_replacement_keeps_previous_menu_and_says_so(self):
        s = menu.MenuSession()
        first = menu.build_menu(CLEAN, source="lunch.png")
        self.assertIn("Menu loaded with 2 items", s.offer(first))

        msg = s.offer(menu.build_menu([line("blurry", 0, 0, 50, 20)], source="bad.png"))
        self.assertIs(s.menu, first)
        self.assertIn("Still using the previous menu from lunch.png", msg)

        msg = s.failed("Scan failed.")
        self.assertIs(s.menu, first)
        self.assertEqual(msg, "Scan failed. Still using the previous menu from lunch.png.")

    def test_scan_is_kept_with_its_menu(self):
        from reading_mode import Scan
        s = menu.MenuSession()
        scan = Scan(lines=list(CLEAN), engine="easyocr", source="lunch.png")
        first = menu.build_menu(scan.lines, source="lunch.png")
        s.offer(first, scan)
        self.assertIs(s.scan, scan)
        self.assertEqual(s.scan.lines[1].box, (40, 150, 260, 175))
        self.assertIn("Still using the previous menu from lunch.png", s.scanning("camera"))

        bad = Scan(lines=[line("blurry", 0, 0, 50, 20)], engine="easyocr", source="bad.png")
        s.offer(menu.build_menu(bad.lines, source="bad.png"), bad)
        self.assertIs(s.menu, first)
        self.assertIs(s.scan, scan)

    def test_failure_with_no_menu(self):
        self.assertEqual(menu.MenuSession().failed("Scan failed."), "Scan failed. No menu loaded.")


if __name__ == "__main__":
    unittest.main()
