import importlib.util
import os
import sys
import textwrap
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from document import build_document
from reading_mode import OcrLine


def line(text, x0, y0, x1, y1, conf=0.95):
    return OcrLine(text, (x0, y0, x1, y1), conf)


def prose(lines, x0, y0, width=380, height=26, step=34):
    return [line(t, x0, y0 + i * step, x0 + width, y0 + i * step + height) for i, t in enumerate(lines)]


LEFT = ["The city council voted on", "Tuesday to extend the library", "hours through the winter."]
RIGHT = ["Starting next week the main", "branch will stay open until", "nine in the evening."]


class ReadingOrderTests(unittest.TestCase):
    def test_heading_then_two_prose_columns(self):
        lines = [line("Library Hours Extended", 40, 30, 600, 90)] + prose(LEFT, 40, 130) + prose(RIGHT, 530, 130)
        doc = build_document(lines)
        self.assertEqual(doc.blocks[0].kind, "heading")
        self.assertEqual(doc.text(), "Library Hours Extended\n\n" + "\n".join(LEFT) + "\n\n" + "\n".join(RIGHT))
        self.assertEqual(doc.chunks(), [
            "Library Hours Extended.",
            "The city council voted on Tuesday to extend the library hours through the winter.",
            "Starting next week the main branch will stay open until nine in the evening."])

    def test_menu_rows_are_not_split_into_columns(self):
        rows = [("Tomato Soup", "$6.50"), ("Caesar Salad", "$9.25"), ("Grilled Salmon", "$21.00")]
        lines = []
        for i, (name, price) in enumerate(rows):
            y = 130 + i * 40
            lines += [line(name, 40, y, 260, y + 28), line(price, 640, y, 740, y + 28)]
        doc = build_document(lines)
        self.assertEqual(doc.text(), "Tomato Soup   $6.50\nCaesar Salad   $9.25\nGrilled Salmon   $21.00")
        self.assertEqual(doc.chunks(), ["Tomato Soup, $6.50. Caesar Salad, $9.25. Grilled Salmon, $21.00."])

    def test_paragraphs_split_at_big_gaps(self):
        lines = prose(["First paragraph has words.", "It goes on here."], 40, 100) + \
            prose(["Second paragraph starts here."], 40, 220)
        self.assertEqual(build_document(lines).text(),
                         "First paragraph has words.\nIt goes on here.\n\nSecond paragraph starts here.")

    def test_words_read_left_to_right_even_out_of_ocr_order(self):
        # EasyOCR returns word boxes, not always in reading order
        lines = [line("door", 210, 100, 290, 130), line("Keep", 40, 100, 120, 130),
                 line("this", 130, 100, 200, 130), line("closed", 300, 100, 410, 130)]
        self.assertEqual(build_document(lines).text(), "Keep this door closed")

    def test_unclear_lines_are_left_out(self):
        doc = build_document([line("EMERGENCY EXIT", 40, 40, 400, 90),
                              line("olivd 0iland se0 soll", 40, 120, 400, 150, conf=0.14)])
        self.assertEqual(doc.text(), "EMERGENCY EXIT")
        self.assertEqual(doc.skipped, 1)

    def test_common_ocr_slips_are_fixed(self):
        doc = build_document([line("Soup S6.50", 40, 100, 400, 130), line("Size S 12.00", 40, 140, 400, 170),
                              line("Salad", 40, 180, 150, 210), line("Open until nine_", 40, 220, 400, 250)])
        text = doc.text()
        self.assertIn("Soup $6.50", text)
        self.assertIn("Size S 12.00", text)        # a lone S is a word, not a dollar sign
        self.assertIn("Salad", text)
        self.assertIn("Open until nine.", text)

    def test_broken_word_is_joined_when_spoken(self):
        lines = prose(["The library will extend its", "opening hours for the win-", "ter months ahead."], 40, 100)
        self.assertEqual(build_document(lines).chunks(),
                         ["The library will extend its opening hours for the winter months ahead."])

    def test_list_items_are_separate_sentences(self):
        self.assertEqual(build_document(prose(["Milk", "Eggs", "Bread"], 40, 100, width=120)).chunks(),
                         ["Milk. Eggs. Bread."])

    def test_long_text_is_spoken_in_pieces_at_sentence_ends(self):
        sentence = "This sentence is part of a long page of text."
        lines = prose([sentence] * 20, 40, 100, width=500)
        chunks = build_document(lines).chunks()
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 400 and c.endswith(".") for c in chunks))
        self.assertEqual(" ".join(chunks).count(sentence), 20)

    def test_nothing_readable(self):
        doc = build_document([line("x", 0, 0, 5, 5, conf=0.1)])
        self.assertEqual((doc.text(), doc.chunks(), doc.skipped), ("", [], 1))


FONTS = "C:/Windows/Fonts/"


@unittest.skipUnless(importlib.util.find_spec("easyocr") and os.path.exists(FONTS + "arial.ttf"),
                     "needs easyocr and Windows fonts")
class EasyOcrDocumentTests(unittest.TestCase):
    def test_article_is_read_column_by_column(self):
        import cv2
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont
        import reading_mode

        img = Image.new("RGB", (1000, 600), "white")
        d = ImageDraw.Draw(img)
        d.text((40, 30), "Library Hours Extended", font=ImageFont.truetype(FONTS + "georgia.ttf", 52), fill="black")
        body = ImageFont.truetype(FONTS + "arial.ttf", 24)
        columns = ("The city council voted on Tuesday to extend the library hours through the winter months.",
                   "Starting next week the main branch will stay open until nine in the evening.")
        for x, text in zip((40, 530), columns):
            for i, row in enumerate(textwrap.wrap(text, 32)):
                d.text((x, 130 + i * 34), row, font=body, fill="black")
        scan = reading_mode.scan_image(cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR), "easyocr", find_page=False)
        spoken = " ".join(build_document(scan.lines).chunks()).lower()
        order = [spoken.find(w) for w in ("library hours", "city council", "winter", "starting next", "evening")]
        self.assertNotIn(-1, order, spoken)
        self.assertEqual(order, sorted(order), spoken)


if __name__ == "__main__":
    unittest.main()
