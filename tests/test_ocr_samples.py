# End-to-end OCR on the self-made sample menus. Skipped when the OCR engine isn't installed.
# Run the engine comparison with:  python tests/test_ocr_samples.py --compare [--engine NAME]

import importlib.util
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import menu
import reading_mode
from sample_menus import SAMPLES, expected_pairs, render


def installed(module):
    return importlib.util.find_spec(module) is not None


def score(engine, name):
    """Returns (correct pairs, expected pairs, wrong pairs, seconds)."""
    start = time.time()
    scan = reading_mode.scan_image(render(name), engine, source=name, find_page=False)
    found = {i.name.lower(): i.price for i in menu.build_menu(scan.lines).items}
    truth = {k.lower(): v for k, v in expected_pairs(name).items()}
    correct = sum(1 for k, v in truth.items() if found.get(k) == v)
    wrong = sum(1 for k, v in found.items() if k not in truth or truth[k] != v)
    return correct, len(truth), wrong, time.time() - start


@unittest.skipUnless(installed("easyocr"), "easyocr not installed")
class EasyOcrSampleTests(unittest.TestCase):
    def test_samples(self):
        for name in SAMPLES:
            with self.subTest(name):
                correct, total, wrong, _ = score("easyocr", name)
                self.assertEqual(wrong, 0, "a price was paired with the wrong item")
                self.assertGreaterEqual(correct, total - 1)


def compare(only=None):
    # The fixtures are generated in code (sample_menus.render), so every environment
    # scores exactly the same images.
    for engine, module in (("easyocr", "easyocr"), ("paddleocr", "paddleocr")):
        if only and engine != only:
            continue
        if not installed(module):
            print(f"{engine}: not installed, skipped")
            continue
        for name in SAMPLES:
            try:
                correct, total, wrong, secs = score(engine, name)
                print(f"{engine:10s} {name:14s} correct {correct}/{total}  wrong {wrong}  {secs:.1f}s")
            except Exception as e:
                print(f"{engine:10s} {name:14s} ERROR {e}")


if __name__ == "__main__":
    if "--compare" in sys.argv:
        # Optional: --engine easyocr | --engine paddleocr (one engine per environment)
        only = sys.argv[sys.argv.index("--engine") + 1] if "--engine" in sys.argv[:-1] else None
        compare(only)
    else:
        unittest.main()
