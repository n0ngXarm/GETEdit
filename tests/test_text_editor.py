# SPDX-License-Identifier: AGPL-3.0-only
import unittest
import tempfile
from pathlib import Path
import pymupdf
from text_editor import (apply_text_replacement, group_search_rects, find_thai_font,
                         match_font_file, find_exact_underline_y, reconnect_underline,
                         remove_text_span_from_stream)


class TextEditorTests(unittest.TestCase):
    def setUp(self):
        self.font = find_thai_font()

    def test_group_search_rects(self):
        r1 = pymupdf.Rect(10, 20, 30, 40)
        r2 = pymupdf.Rect(32, 20, 50, 40)
        groups = group_search_rects([r1, r2])
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].x0, 10)
        self.assertEqual(groups[0].x1, 50)

    def test_apply_replacement(self):
        with pymupdf.open() as doc:
            p = doc.new_page()
            if self.font:
                p.insert_font(fontname='f', fontfile=self.font)
                p.insert_text((72, 100), "ชื่อ: นายสมชาย ใจดี", fontname='f', fontsize=14)
                count = apply_text_replacement(doc, "นายสมชาย ใจดี", "นางสาวสมหญิง สดใส", auto_fit=True)
                self.assertEqual(count, 1)
                text = p.get_text().replace('\xa0', ' ')
                self.assertIn("นางสาวสมหญิง สดใส", text)
                self.assertNotIn("นายสมชาย ใจดี", text)
            else:
                p.insert_text((72, 100), "Name: John Doe", fontname='helv', fontsize=14)
                count = apply_text_replacement(doc, "John Doe", "Jane Smith", auto_fit=True)
                self.assertEqual(count, 1)
                text = p.get_text().replace('\xa0', ' ')
                self.assertIn("Jane Smith", text)
                self.assertNotIn("John Doe", text)

    def test_apply_replacement_matches_nbsp_spaces(self):
        with pymupdf.open() as doc:
            p = doc.new_page()
            p.insert_text((72, 100), "Field:\xa0Old\xa0Value", fontsize=14)
            count = apply_text_replacement(doc, "Old Value", "New Value", auto_fit=True)
            self.assertEqual(count, 1)
            text = p.get_text().replace('\xa0', ' ')
            self.assertIn("New Value", text)
            self.assertNotIn("Old Value", text)

    def test_deletion(self):
        with pymupdf.open() as doc:
            p = doc.new_page()
            p.insert_text((72, 100), "SecretCode: 998877", fontsize=14)
            count = apply_text_replacement(doc, "998877", "")
            self.assertEqual(count, 1)
            text = p.get_text()
            self.assertNotIn("998877", text)
            self.assertIn("SecretCode:", text)

    def test_empty_search_raises(self):
        with pymupdf.open() as doc:
            doc.new_page()
            with self.assertRaises(ValueError):
                apply_text_replacement(doc, "", "anything")

    def test_match_font_file(self):
        for name in ('Tahoma', 'CordiaNew', 'UnknownFont123'):
            matched = match_font_file(name)
            self.assertIsNotNone(matched)
            self.assertTrue(Path(matched).is_file())

    def test_find_exact_underline_y_and_reconnect(self):
        with pymupdf.open() as doc:
            p = doc.new_page(width=500, height=300)
            # Draw a continuous horizontal underline across x=50..250 at y=120
            p.draw_line(pymupdf.Point(50, 120), pymupdf.Point(250, 120), color=(0, 0, 0), width=0.6)
            # Text sitting above the line (baseline y=117) between x=100..180
            p.insert_text((100, 117), "Field Text", fontsize=12)

            # Detect underline under the bbox
            bbox = (100, 105, 180, 119)
            detected_y = find_exact_underline_y(p, bbox, origin_y=117, font_size=12)
            self.assertIsNotNone(detected_y)
            self.assertAlmostEqual(detected_y, 120, delta=1.5)

            # Redact text area
            r = pymupdf.Rect(bbox)
            p.add_redact_annot(r)
            p.apply_redactions()

            # Reconnect underline
            reconnect_underline(p, r, detected_y)

            # Verify no gaps across the line
            pix = p.get_pixmap(clip=pymupdf.Rect(90, 119, 190, 121), dpi=150)
            # Check middle columns have dark pixel
            mid_col = int((140 - 90) * 150 / 72)
            dark = any(pix.pixel(mid_col, row)[0] < 120 for row in range(pix.height))
            self.assertTrue(dark)

    def test_remove_text_span_from_stream(self):
        with pymupdf.open() as doc:
            p = doc.new_page(width=500, height=300)
            # Insert background template dots
            p.insert_text((50, 120), "Name: .......................................", fontsize=12)
            # Insert text on top
            p.insert_text((100, 120), "TargetName", fontsize=12)
            
            d = p.get_text('dict')
            target_span = None
            for b in d.get('blocks', []):
                for l in b.get('lines', []):
                    for s in l.get('spans', []):
                        if 'TargetName' in s.get('text', ''):
                            target_span = s
                            break
            self.assertIsNotNone(target_span)
            
            ok = remove_text_span_from_stream(p, target_span)
            self.assertTrue(ok)
            
            # Verify TargetName is gone but template is intact
            text = p.get_text()
            self.assertNotIn("TargetName", text)
            self.assertIn("Name:", text)


if __name__ == '__main__':
    unittest.main()
