# SPDX-License-Identifier: AGPL-3.0-only
"""Text replacement engine and dialog for GETEdit."""
import html
import shutil
import subprocess
import sys
import re
from pathlib import Path
import pymupdf
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QPushButton,
    QLabel, QLineEdit, QCheckBox, QRadioButton, QButtonGroup, QMessageBox,
    QFrame, QScrollArea, QSpinBox, QComboBox, QDoubleSpinBox)


def _fc_match(pattern):
    """Resolve a font path via fontconfig when available (Linux/BSD)."""
    if not shutil.which('fc-match'):
        return None
    try:
        res = subprocess.run(
            ['fc-match', '-f', '%{file}\n', pattern],
            capture_output=True, text=True, timeout=5, check=False,
        )
        candidate = res.stdout.strip().splitlines()[0].strip() if res.stdout.strip() else ''
        if candidate and Path(candidate).is_file():
            return candidate
    except Exception:
        pass
    return None


def _find_fallback_system_font():
    """Find any usable system TrueType/OpenType font as a last-resort fallback."""
    candidates = [
        Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),
        Path('/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf'),
        Path('/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf'),
        Path('/usr/share/fonts/liberation-sans-fonts/LiberationSans-Regular.ttf'),
        Path('C:/Windows/Fonts/arial.ttf'),
        Path('C:/Windows/Fonts/segoeui.ttf'),
        Path('/System/Library/Fonts/Supplemental/Arial.ttf'),
    ]
    for p in candidates:
        if p.is_file():
            return str(p)
    return _fc_match('sans-serif')


def find_thai_font():
    """Find available Thai-compatible TrueType font on Linux, Windows, or macOS."""
    candidates = [
        Path('/usr/share/fonts/google-noto-vf/NotoSansThai[wght].ttf'),
        Path.home() / '.local/share/fonts/THSarabun.ttf',
        Path.home() / '.local/share/fonts/THSarabunNew.ttf',
        Path.home() / '.fonts/THSarabun.ttf',
        Path.home() / '.fonts/THSarabunNew.ttf',
        Path('/usr/share/fonts/truetype/noto/NotoSansThai-Regular.ttf'),
        Path('/usr/share/fonts/noto/NotoSansThai-Regular.ttf'),
        Path('/usr/share/fonts/truetype/tlwg/Garuda.ttf'),
        Path('/usr/share/fonts/truetype/tlwg/Loma.ttf'),
        Path('/usr/share/fonts/truetype/tlwg/Waree.ttf'),
        Path('/usr/share/fonts/truetype/tlwg/Norasi.ttf'),
        Path('/usr/share/fonts/thai-scalable/Garuda.ttf'),
        Path('/usr/share/fonts/google-droid-sans-fonts/DroidSansThai.ttf'),
        Path('C:/Windows/Fonts/THSarabun.ttf'),
        Path('C:/Windows/Fonts/THSarabunNew.ttf'),
        Path('C:/Windows/Fonts/tahoma.ttf'),
        Path('C:/Windows/Fonts/leelawad.ttf'),
        Path('C:/Windows/Fonts/cordia.ttc'),
        Path('C:/Windows/Fonts/cordia.ttf'),
        Path('C:/Windows/Fonts/angsana.ttc'),
        Path('C:/Windows/Fonts/browa.ttf'),
        Path('/System/Library/Fonts/Supplemental/Thonburi.ttc'),
        Path('/System/Library/Fonts/Supplemental/Ayuthaya.ttf'),
        Path('/System/Library/Fonts/Supplemental/Sathu.ttf'),
    ]
    for p in candidates:
        if p.is_file():
            return str(p)
    return _fc_match(':lang=th')


def match_font_file(font_name):
    """Map detected font name to an available matching font file."""
    if not font_name:
        return find_thai_font() or _find_fallback_system_font()
    clean = font_name.split('+')[-1].lower().replace(' ', '').replace('-', '')
    user_dirs = [Path.home() / '.local/share/fonts', Path.home() / '.fonts']
    win_fonts = Path('C:/Windows/Fonts')

    candidates_by_key = {
        'tahoma': [win_fonts / 'tahoma.ttf'] + [d / 'tahoma.ttf' for d in user_dirs],
        'cordia': [win_fonts / 'cordia.ttc', win_fonts / 'cordia.ttf'] + [d / 'cordia.ttc' for d in user_dirs],
        'angsana': [win_fonts / 'angsana.ttc', win_fonts / 'angsana.ttf'] + [d / 'angsana.ttc' for d in user_dirs],
        'sarabun': [win_fonts / 'THSarabunNew.ttf', win_fonts / 'THSarabun.ttf']
            + [d / name for d in user_dirs for name in ('THSarabunNew.ttf', 'THSarabun.ttf')],
        'noto': [
            Path('/usr/share/fonts/google-noto-vf/NotoSansThai[wght].ttf'),
            Path('/usr/share/fonts/truetype/noto/NotoSansThai-Regular.ttf'),
        ],
        'garuda': [
            Path('/usr/share/fonts/truetype/tlwg/Garuda.ttf'),
            Path('/usr/share/fonts/thai-scalable/Garuda.ttf'),
        ],
        'droid': [Path('/usr/share/fonts/google-droid-sans-fonts/DroidSansThai.ttf')],
    }

    for key, paths in candidates_by_key.items():
        if key in clean:
            for p in paths:
                if p.is_file():
                    return str(p)

    return find_thai_font() or _find_fallback_system_font()


def group_search_rects(rects):
    """Group adjacent multi-span rects that belong to the same text occurrence on a line."""
    if not rects:
        return []
    groups = []
    current_group = [rects[0]]
    for r in rects[1:]:
        prev = current_group[-1]
        same_line = abs(r.y0 - prev.y0) < 6 and abs(r.y1 - prev.y1) < 6
        adjacent = (r.x0 - prev.x1) < 18
        if same_line and adjacent:
            current_group.append(r)
        else:
            groups.append(current_group)
            current_group = [r]
    if current_group:
        groups.append(current_group)

    union_rects = []
    for g in groups:
        u = g[0]
        for item in g[1:]:
            u = u | item
        union_rects.append(u)
    return union_rects


def find_exact_underline_y(page, bbox, origin_y, font_size=12.0):
    """
    Detect exact sub-point Y coordinate of an existing underline/underscore line.
    Samples pixel columns to the left and right of the bbox just below the baseline.
    Returns float y-coordinate if detected, or None.
    """
    left_ys = []
    right_ys = []
    y_start = origin_y - 0.5
    y_end = origin_y + max(5.0, font_size * 0.45)

    # Sample left probes
    for x in [bbox[0] - 3, bbox[0] - 6, bbox[0] - 10]:
        if 5 < x < page.rect.width - 5:
            clip = pymupdf.Rect(x, y_start, x + 1, y_end)
            pix = page.get_pixmap(clip=clip, dpi=300)
            vals = [pix.pixel(0, y)[0] for y in range(pix.height)]
            min_v = min(vals)
            if min_v < 120:
                y_pt = y_start + vals.index(min_v) * (72.0 / 300.0)
                if y_pt >= origin_y - 0.2:
                    left_ys.append(y_pt)

    # Sample right probes
    for x in [bbox[2] + 3, bbox[2] + 6, bbox[2] + 10]:
        if 5 < x < page.rect.width - 5:
            clip = pymupdf.Rect(x, y_start, x + 1, y_end)
            pix = page.get_pixmap(clip=clip, dpi=300)
            vals = [pix.pixel(0, y)[0] for y in range(pix.height)]
            min_v = min(vals)
            if min_v < 120:
                y_pt = y_start + vals.index(min_v) * (72.0 / 300.0)
                if y_pt >= origin_y - 0.2:
                    right_ys.append(y_pt)

    if left_ys and right_ys:
        avg_l = sum(left_ys) / len(left_ys)
        avg_r = sum(right_ys) / len(right_ys)
        if abs(avg_l - avg_r) <= 1.5:
            return (avg_l + avg_r) / 2.0
        return avg_l

    if left_ys:
        return sum(left_ys) / len(left_ys)
    if right_ys:
        return sum(right_ys) / len(right_ys)

    # Secondary check: background spans with underscores
    try:
        d = page.get_text('dict')
        for b in d.get('blocks', []):
            for l in b.get('lines', []):
                for s in l.get('spans', []):
                    if '_' in s.get('text', '') and abs(s['origin'][1] - origin_y) < 6:
                        return s['origin'][1] + 1.0
    except Exception:
        pass

    return None


def reconnect_underline(page, rect, underline_y, color=(0, 0, 0), width=0.6):
    """
    Bridge and reconnect an underline across a redacted rect so there is no gap.
    Steps left and right to find intact line edges and draws a seamless stroke.
    """
    if underline_y is None:
        return

    # Find where the line remains intact on the left
    x_left = rect.x0 - 1.0
    for dx in [0.5 * i for i in range(1, 35)]:
        test_x = rect.x0 - dx
        if test_x < 0:
            break
        clip = pymupdf.Rect(test_x, underline_y - 0.5, test_x + 0.5, underline_y + 0.5)
        pix = page.get_pixmap(clip=clip, dpi=300)
        if any(pix.pixel(0, row)[0] < 120 for row in range(pix.height)):
            x_left = test_x - 0.5  # overlap 0.5pt into the intact line
            break

    # Find where the line remains intact on the right
    x_right = rect.x1 + 1.0
    for dx in [0.5 * i for i in range(1, 35)]:
        test_x = rect.x1 + dx
        if test_x > page.rect.width:
            break
        clip = pymupdf.Rect(test_x, underline_y - 0.5, test_x + 0.5, underline_y + 0.5)
        pix = page.get_pixmap(clip=clip, dpi=300)
        if any(pix.pixel(0, row)[0] < 120 for row in range(pix.height)):
            x_right = test_x + 0.5  # overlap 0.5pt into the intact line
            break

    page.draw_line(
        pymupdf.Point(x_left, underline_y),
        pymupdf.Point(x_right, underline_y),
        color=color,
        width=width
    )


def remove_text_span_from_stream(page, span):
    """
    Surgically remove a specific text span from the page's content stream
    without affecting overlapping text, background dots, underlines, or graphics.
    Uses fast, bounded sub-window search to avoid any ReDoS or CPU lockups.
    Returns True if successfully removed from stream, False otherwise.
    """
    if getattr(page, 'rotation', 0) != 0:
        return False

    ox, oy = span.get('origin', (span['bbox'][0], span['bbox'][3]))
    h = page.rect.height
    pdf_y = h - oy

    search_keys = [
        f'{ox:.3f}'.encode('ascii'),
        f'{ox:.2f}'.encode('ascii'),
        f'{ox:.1f}'.encode('ascii'),
        f'{int(round(ox))}'.encode('ascii'),
    ]

    for xref in page.get_contents():
        try:
            stream = page.parent.xref_stream(xref)
            if not stream:
                continue

            for key in search_keys:
                idx = 0
                while True:
                    idx = stream.find(key, idx)
                    if idx == -1:
                        break

                    w_start = max(0, idx - 60)
                    w_end = min(len(stream), idx + 350)
                    window = stream[w_start:w_end]

                    # Local bounded regex on window ONLY (guaranteed < 400 bytes, 0ms execution)
                    m = re.search(
                        rb'(?:(?:(?:[0-9.\-]+\s+){4}([0-9.\-]+)\s+([0-9.\-]+)\s+Tm)|(?:([0-9.\-]+)\s+([0-9.\-]+)\s+(?:TD|Td))).*?(\[.*?\]TJ|\(.*?\)[Tt]j)',
                        window,
                        re.DOTALL
                    )
                    if m:
                        try:
                            if m.group(1) is not None:
                                x_val = float(m.group(1))
                                y_val = float(m.group(2))
                            else:
                                x_val = float(m.group(3))
                                y_val = float(m.group(4))

                            if abs(x_val - ox) < 2.5 and abs(y_val - pdf_y) < 2.5:
                                abs_start = w_start + m.start()
                                abs_end = w_start + m.end()
                                new_stream = stream[:abs_start] + stream[abs_end:]
                                page.parent.update_stream(xref, new_stream)
                                return True
                        except Exception:
                            pass
                    idx += len(key)
        except Exception:
            continue

    return False


def _font_supports_text(font_path, text):
    """Return True if the font file has glyphs for all non-whitespace characters in text."""
    if not font_path or not Path(font_path).is_file():
        return False
    chars = {c for c in text if not c.isspace()}
    if not chars:
        return True
    try:
        font = pymupdf.Font(fontfile=font_path)
        return all(font.has_glyph(ord(c)) for c in chars)
    except Exception:
        return False


def choose_font_for_text(text, preferred_font_file=None):
    """Select the best font file that contains glyphs for all characters in text."""
    candidates = []
    if preferred_font_file:
        candidates.append(preferred_font_file)
    has_thai = any('\u0e00' <= c <= '\u0e7f' for c in text)
    if has_thai:
        candidates.extend([
            find_thai_font(),
            '/usr/share/fonts/truetype/tlwg/Garuda.ttf',
            '/usr/share/fonts/thai-scalable/Garuda.ttf',
            '/usr/share/fonts/truetype/tlwg/Loma.ttf',
            '/usr/share/fonts/truetype/tlwg/Waree.ttf',
            'C:/Windows/Fonts/tahoma.ttf',
            'C:/Windows/Fonts/leelawad.ttf',
            'C:/Windows/Fonts/THSarabunNew.ttf',
            'C:/Windows/Fonts/THSarabun.ttf',
        ])
    else:
        candidates.extend([
            _find_fallback_system_font(),
            find_thai_font(),
        ])

    seen = set()
    for cand in candidates:
        if not cand or cand in seen:
            continue
        seen.add(cand)
        if _font_supports_text(cand, text):
            return cand
    # Pure ASCII/Latin-1 can safely fall back to PDF built-in Helvetica.
    if not has_thai and all(ord(c) < 256 for c in text):
        return None
    return preferred_font_file or find_thai_font()


def apply_text_replacement(doc, search_text, new_text, page_indices=None, auto_fit=True, font_file=None, keep_underline=True):
    """
    Search and replace/delete text across given pages without layout distortion.
    Automatically detects and preserves underlines in form fields.
    Returns total occurrences replaced.
    """
    if not search_text:
        raise ValueError('กรุณาระบุข้อความที่ต้องการค้นหาหรือเปลี่ยน')

    font_file = choose_font_for_text(new_text, font_file) if new_text else font_file

    font = pymupdf.Font(fontfile=font_file) if font_file else None
    total_found = 0

    if page_indices is None:
        page_indices = range(len(doc))

    for p_idx in page_indices:
        if not (0 <= p_idx < len(doc)):
            continue
        page = doc[p_idx]
        raw_rects = page.search_for(search_text)
        if not raw_rects and ' ' in search_text:
            raw_rects = page.search_for(search_text.replace(' ', '\xa0'))
        if not raw_rects:
            continue

        occurrences = group_search_rects(raw_rects)

        # Extract text spans to detect baseline, size, color
        d = page.get_text('dict')
        spans = []
        for b in d.get('blocks', []):
            for l in b.get('lines', []):
                for s in l.get('spans', []):
                    spans.append(s)

        norm_search = search_text.replace('\xa0', ' ')
        for occ_rect in occurrences:
            # Find best matching span that overlaps or is near occ_rect
            best_span = None
            for s in spans:
                s_bbox = pymupdf.Rect(s['bbox'])
                if occ_rect.intersects(s_bbox) or abs(occ_rect.y0 - s_bbox.y0) < 4:
                    span_norm = s.get('text', '').replace('\xa0', ' ')
                    if norm_search in span_norm or any(part in span_norm for part in norm_search.split()):
                        best_span = s
                        break
            if not best_span:
                # fallback to first overlapping span
                for s in spans:
                    if occ_rect.intersects(pymupdf.Rect(s['bbox'])):
                        best_span = s
                        break

            fontsize = best_span['size'] if best_span else 14.0
            baseline_y = best_span['origin'][1] if best_span else occ_rect.y1 - (occ_rect.height * 0.22)

            color = (0, 0, 0)
            if best_span and 'color' in best_span:
                c = best_span['color']
                color = (((c >> 16) & 255) / 255.0, ((c >> 8) & 255) / 255.0, (c & 255) / 255.0)

            stream_removed = False
            if best_span and best_span.get('text', '').replace('\xa0', ' ').strip() == norm_search.strip():
                stream_removed = remove_text_span_from_stream(page, best_span)

            if not stream_removed:
                # Detect underline position before redaction
                underline_y = None
                if keep_underline:
                    underline_y = find_exact_underline_y(page, occ_rect, baseline_y, fontsize)

                # Redact original text without destroying vector lines or background images
                page.add_redact_annot(occ_rect)
                page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)

                # Reconnect underline across the gap if present
                if keep_underline and underline_y is not None:
                    reconnect_underline(page, occ_rect, underline_y, color=color, width=0.6)

            if new_text:
                fitted_size = fontsize
                if auto_fit and font and occ_rect.width > 5:
                    orig_len = font.text_length(new_text, fontsize=fontsize)
                    if orig_len > occ_rect.width * 1.05:
                        scale = occ_rect.width / orig_len
                        fitted_size = max(6.0, fontsize * scale)

                if font_file:
                    page.insert_font(fontname='th_getedit', fontfile=font_file)
                    page.insert_text(pymupdf.Point(occ_rect.x0, baseline_y), new_text, fontname='th_getedit', fontsize=fitted_size, color=color)
                else:
                    page.insert_text(pymupdf.Point(occ_rect.x0, baseline_y), new_text, fontsize=fitted_size, color=color)

            total_found += 1

    return total_found


class EditTextDialog(QDialog):
    def __init__(self, parent_window):
        super().__init__(parent_window)
        self.win = parent_window
        self.setWindowTitle('แก้ไข / แทนที่ข้อความใน PDF')
        self.resize(780, 720)
        self.setStyleSheet("""
            QDialog {background:#f7f9fc; color:#25354a;}
            QLabel {color:#25354a;}
            QLineEdit {padding:6px 10px; border:1px solid #c5ceda; border-radius:4px; background:white;}
            QLineEdit:focus {border-color:#205b97;}
            QPushButton {padding:6px 14px; border:1px solid #c5ceda; border-radius:4px; background:white; font-weight:500;}
            QPushButton:hover {background:#e3efff; border-color:#3275bd;}
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        # Header
        header = QLabel('แก้ไข / ลบ / แทนที่ข้อความ (ไม่เพี้ยน)')
        header.setStyleSheet('font-size: 18px; font-weight: 600; color: #153b68;')
        layout.addWidget(header)

        curr_page = self.win.pages.currentRow() + 1
        total_pages = len(self.win.document)
        scope_box = QHBoxLayout()
        scope_box.addWidget(QLabel('ขอบเขตการแก้ไข:'))
        self.rb_curr = QRadioButton(f'เฉพาะหน้าที่เปิดอยู่ (หน้า {curr_page})')
        self.rb_all = QRadioButton(f'ทุกหน้าในเอกสาร ({total_pages} หน้า)')
        self.rb_curr.setChecked(True)
        self.rb_curr.toggled.connect(self.update_preview)
        self.rb_all.toggled.connect(self.update_preview)
        scope_box.addWidget(self.rb_curr)
        scope_box.addWidget(self.rb_all)
        scope_box.addStretch()
        layout.addLayout(scope_box)

        # Inputs
        form = QFrame()
        form.setStyleSheet('background:white; border:1px solid #c5ceda; border-radius:6px; padding:10px;')
        f_layout = QVBoxLayout(form)
        f_layout.setSpacing(8)

        r1 = QHBoxLayout()
        lbl1 = QLabel('ข้อความเดิมที่ต้องการลบ/เปลี่ยน:')
        lbl1.setFixedWidth(200)
        self.input_old = QLineEdit()
        self.input_old.setPlaceholderText('พิมพ์ข้อความเดิม เช่น ชื่อ-นามสกุล หรือ รหัสนักศึกษา')
        self.input_old.textChanged.connect(self.update_preview)
        r1.addWidget(lbl1)
        r1.addWidget(self.input_old)
        f_layout.addLayout(r1)

        r2 = QHBoxLayout()
        lbl2 = QLabel('ข้อความใหม่ที่จะใส่แทน:')
        lbl2.setFixedWidth(200)
        self.input_new = QLineEdit()
        self.input_new.setPlaceholderText('พิมพ์ข้อความใหม่ (หรือเว้นว่างไว้เพื่อลบข้อความเดิมออก)')
        self.input_new.textChanged.connect(self.update_preview)
        r2.addWidget(lbl2)
        r2.addWidget(self.input_new)
        f_layout.addLayout(r2)

        self.chk_autofit = QCheckBox('บีบขนาดฟอนต์ให้พอดีกรอบเดิมอัตโนมัติ (Auto-fit ป้องกันล้นทับข้อความอื่น)')
        self.chk_autofit.setChecked(True)
        self.chk_autofit.toggled.connect(self.update_preview)
        f_layout.addWidget(self.chk_autofit)

        self.chk_underline = QCheckBox('คงขีดเส้นใต้ไว้ (ต่อเส้นใต้ช่องกรอกข้อความอัตโนมัติหากตรวจพบ)')
        self.chk_underline.setChecked(True)
        self.chk_underline.toggled.connect(self.update_preview)
        f_layout.addWidget(self.chk_underline)

        layout.addWidget(form)

        # Status
        self.lbl_status = QLabel('พิมพ์ข้อความเดิมเพื่อเริ่มค้นหาและพรีวิว')
        self.lbl_status.setStyleSheet('font-weight: 500; color: #4a5568;')
        layout.addWidget(self.lbl_status)

        # Preview area
        prev_title = QLabel('ตัวอย่างหน้าเอกสารจริง (พรีวิวก่อนนำไปใช้):')
        prev_title.setStyleSheet('font-weight: 600; font-size: 13px;')
        layout.addWidget(prev_title)

        self.lbl_preview = QLabel('ยังไม่มีตัวอย่าง')
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setStyleSheet('background:#dfe4eb; border:1px solid #c5ceda; border-radius:4px;')
        self.lbl_preview.setMinimumHeight(280)
        layout.addWidget(self.lbl_preview, 1)

        # Action Buttons
        btn_box = QHBoxLayout()
        btn_box.addStretch()

        self.btn_apply = QPushButton('✓ นำไปใช้ (แทนที่ข้อความ)')
        self.btn_apply.setStyleSheet('background:#205b97; color:white; font-weight:600; padding:8px 20px;')
        self.btn_apply.setEnabled(False)
        self.btn_apply.clicked.connect(self.apply_changes)

        self.btn_close = QPushButton('ปิด')
        self.btn_close.clicked.connect(self.reject)

        btn_box.addWidget(self.btn_apply)
        btn_box.addWidget(self.btn_close)
        layout.addLayout(btn_box)

        # Initial render of current page
        self.render_base_preview()

    def get_target_pages(self):
        if self.rb_curr.isChecked():
            return [self.win.pages.currentRow()]
        return list(range(len(self.win.document)))

    def render_base_preview(self):
        curr = self.win.pages.currentRow()
        if 0 <= curr < len(self.win.document):
            try:
                page = self.win.document[curr]
                pix = page.get_pixmap(matrix=pymupdf.Matrix(0.85, 0.85), alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
                self.lbl_preview.setPixmap(QPixmap.fromImage(img).scaled(720, 360, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            except Exception:
                pass

    def update_preview(self):
        old_text = self.input_old.text().strip()
        new_text = self.input_new.text()
        auto_fit = self.chk_autofit.isChecked()
        keep_underline = self.chk_underline.isChecked()

        if not old_text:
            self.lbl_status.setText('พิมพ์ข้อความเดิมเพื่อเริ่มค้นหาและพรีวิว')
            self.lbl_status.setStyleSheet('font-weight: 500; color: #4a5568;')
            self.btn_apply.setEnabled(False)
            self.render_base_preview()
            return

        pages = self.get_target_pages()
        try:
            # Clone in memory to preview without modifying live document yet
            data = self.win.document.tobytes()
            with pymupdf.open(stream=data, filetype='pdf') as temp_doc:
                count = apply_text_replacement(
                    temp_doc, old_text, new_text,
                    page_indices=pages,
                    auto_fit=auto_fit,
                    keep_underline=keep_underline
                )

                if count > 0:
                    scope_desc = f'ในหน้า {self.win.pages.currentRow()+1}' if self.rb_curr.isChecked() else 'ในเอกสารทั้งหมด'
                    self.lbl_status.setText(f'✓ พบ {count} จุด {scope_desc} — พร้อมนำไปใช้')
                    self.lbl_status.setStyleSheet('font-weight: 600; color: #2e7d32;')
                    self.btn_apply.setEnabled(True)

                    # Show preview of current page
                    curr = self.win.pages.currentRow()
                    if 0 <= curr < len(temp_doc):
                        pix = temp_doc[curr].get_pixmap(matrix=pymupdf.Matrix(0.85, 0.85), alpha=False)
                        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
                        self.lbl_preview.setPixmap(QPixmap.fromImage(img).scaled(720, 360, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                else:
                    self.lbl_status.setText(f'⚠ ไม่พบข้อความ "{old_text}" ในขอบเขตที่เลือก')
                    self.lbl_status.setStyleSheet('font-weight: 500; color: #c62828;')
                    self.btn_apply.setEnabled(False)
                    self.render_base_preview()
        except Exception as error:
            self.lbl_status.setText(f'เกิดข้อผิดพลาด: {error}')
            self.btn_apply.setEnabled(False)

    def apply_changes(self):
        old_text = self.input_old.text().strip()
        new_text = self.input_new.text()
        auto_fit = self.chk_autofit.isChecked()
        keep_underline = self.chk_underline.isChecked()
        pages = self.get_target_pages()

        if not old_text:
            return

        try:
            # 1. Snapshot for Undo/Redo
            self.win.remember(self.win.snapshot())

            # 2. Apply directly to win.document
            count = apply_text_replacement(
                self.win.document,
                old_text,
                new_text,
                page_indices=pages,
                auto_fit=auto_fit,
                keep_underline=keep_underline
            )

            # 3. Mark changed and refresh UI
            self.win.mark_changed()
            self.win.refresh(self.win.pages.currentRow())

            QMessageBox.information(
                self,
                'แก้ไขเรียบร้อย',
                f'แก้ไขข้อความสำเร็จ {count} จุดเรียบร้อยแล้ว!\nสามารถกด "เลิกทำ" (Ctrl+Z) เพื่อย้อนกลับได้เสมอ'
            )
            self.accept()
        except Exception as error:
            QMessageBox.warning(self, 'แก้ไขไม่สำเร็จ', str(error))


class TypewriterDialog(QDialog):
    """Dialog to input text and whiteout options for the selected rectangular area."""
    def __init__(self, parent=None, default_size=12):
        super().__init__(parent)
        self.setWindowTitle('ลบ / พิมพ์ข้อความ (Typewriter)')
        self.resize(450, 240)
        self.setStyleSheet("""
            QDialog {background:#f7f9fc; color:#25354a;}
            QLabel {color:#25354a;}
            QLineEdit {padding:6px 10px; border:1px solid #c5ceda; border-radius:4px; background:white;}
            QLineEdit:focus {border-color:#205b97;}
            QPushButton {padding:6px 14px; border:1px solid #c5ceda; border-radius:4px; background:white; font-weight:500;}
            QPushButton:hover {background:#e3efff; border-color:#3275bd;}
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)

        title = QLabel('พิมพ์ข้อความทับลงบนเอกสาร (เหมือน Foxit)')
        title.setStyleSheet('font-size: 15px; font-weight: 600; color: #153b68;')
        layout.addWidget(title)

        r1 = QHBoxLayout()
        r1.addWidget(QLabel('ข้อความใหม่:'))
        self.input_text = QLineEdit()
        self.input_text.setPlaceholderText('พิมพ์ข้อความ (หรือเว้นว่างไว้หากต้องการลบอย่างเดียว)')
        r1.addWidget(self.input_text)
        layout.addLayout(r1)

        self.chk_whiteout = QCheckBox('☑ ปิดทับด้วยแถบสีขาว (Whiteout เพื่อลบข้อความ/ภาพเดิมด้านหลัง)')
        self.chk_whiteout.setChecked(True)
        layout.addWidget(self.chk_whiteout)

        r2 = QHBoxLayout()
        r2.addWidget(QLabel('ขนาดตัวอักษร:'))
        self.spin_size = QSpinBox()
        self.spin_size.setRange(6, 72)
        self.spin_size.setValue(max(8, min(48, default_size)))
        r2.addWidget(self.spin_size)

        r2.addWidget(QLabel('สี:'))
        self.combo_color = QComboBox()
        self.combo_color.addItems(['สีดำ', 'สีน้ำเงิน', 'สีแดง'])
        r2.addWidget(self.combo_color)

        self.chk_underline = QCheckBox('ขีดเส้นใต้ข้อความ')
        self.chk_underline.setChecked(False)
        r2.addWidget(self.chk_underline)
        r2.addStretch()
        layout.addLayout(r2)

        btn_box = QHBoxLayout()
        btn_box.addStretch()
        self.btn_ok = QPushButton('✓ ตกลง (พิมพ์ลงเอกสาร)')
        self.btn_ok.setStyleSheet('background:#205b97; color:white; font-weight:600; padding:6px 16px;')
        self.btn_ok.clicked.connect(self.accept)
        self.input_text.returnPressed.connect(self.accept)

        self.btn_cancel = QPushButton('ยกเลิก')
        self.btn_cancel.clicked.connect(self.reject)

        btn_box.addWidget(self.btn_ok)
        btn_box.addWidget(self.btn_cancel)
        layout.addLayout(btn_box)

    def get_values(self):
        color_map = {
            'สีดำ': (0, 0, 0),
            'สีน้ำเงิน': (0, 0.2, 0.7),
            'สีแดง': (0.8, 0, 0)
        }
        return (
            self.input_text.text().strip(),
            self.chk_whiteout.isChecked(),
            self.spin_size.value(),
            color_map.get(self.combo_color.currentText(), (0, 0, 0)),
            self.chk_underline.isChecked()
        )


class DetectSpanEditDialog(QDialog):
    """Dialog to edit a detected text span with exact font, size, and baseline preservation."""
    def __init__(self, span, has_underline=False, parent=None):
        super().__init__(parent)
        self.span = span
        self.has_underline = has_underline
        self.setWindowTitle('แก้ไขข้อความที่ตรวจพบ')
        self.resize(540, 340)
        self.setStyleSheet("""
            QDialog {background:#f7f9fc; color:#25354a;}
            QLabel {color:#25354a;}
            QLineEdit {padding:7px 10px; border:1px solid #c5ceda; border-radius:4px; background:white; font-size:14px;}
            QLineEdit:focus {border-color:#205b97;}
            QPushButton {padding:7px 18px; border:1px solid #c5ceda; border-radius:4px; background:white; font-weight:500;}
            QPushButton:hover {background:#e3efff; border-color:#3275bd;}
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)

        header = QLabel('🎯 แก้ไขข้อความ (ตรวจจับฟอนต์และขนาดเดิมอัตโนมัติ)')
        header.setStyleSheet('font-size: 16px; font-weight: 600; color: #153b68;')
        layout.addWidget(header)

        # Meta info box
        meta_frame = QFrame()
        meta_frame.setStyleSheet('background:#e8f0fe; border:1px solid #c2d7fa; border-radius:4px; padding:6px 10px;')
        meta_layout = QVBoxLayout(meta_frame)
        meta_layout.setSpacing(4)

        font_clean = span.get('font', 'Standard').split('+')[-1]
        matched_file = match_font_file(span.get('font', ''))
        matched_name = Path(matched_file).name if matched_file else 'Default'
        lbl_meta = QLabel(f"<b>ข้อความเดิม:</b> {html.escape(span.get('text', ''))}<br>"
                          f"<b>ฟอนต์ที่ตรวจพบ:</b> {html.escape(font_clean)} (ตรงกับ: {html.escape(matched_name)})<br>"
                          f"<b>ขนาดที่ตรวจพบ:</b> {span.get('size', 12.0):.1f} pt")
        lbl_meta.setTextFormat(Qt.TextFormat.RichText)
        meta_layout.addWidget(lbl_meta)
        layout.addWidget(meta_frame)

        # Input
        r1 = QHBoxLayout()
        r1.addWidget(QLabel('ข้อความใหม่:'))
        self.input_text = QLineEdit()
        self.input_text.setText(span.get('text', '').strip())
        self.input_text.selectAll()
        r1.addWidget(self.input_text)
        layout.addLayout(r1)

        # Options
        r2 = QHBoxLayout()
        r2.addWidget(QLabel('ขนาดฟอนต์ (pt):'))
        self.spin_size = QDoubleSpinBox()
        self.spin_size.setRange(4.0, 96.0)
        self.spin_size.setSingleStep(0.5)
        self.spin_size.setValue(float(span.get('size', 12.0)))
        r2.addWidget(self.spin_size)

        self.chk_autofit = QCheckBox('บีบให้พอดีกรอบเดิมอัตโนมัติ')
        self.chk_autofit.setChecked(False)
        r2.addWidget(self.chk_autofit)
        r2.addStretch()
        layout.addLayout(r2)

        # Underline option
        r3 = QHBoxLayout()
        self.chk_underline = QCheckBox('คงขีดเส้นใต้ไว้ (ต่อเส้นใต้ช่องกรอกข้อความอัตโนมัติไม่ให้ขาด/แหว่ง)')
        self.chk_underline.setChecked(has_underline)
        if has_underline:
            self.chk_underline.setText('✓ ตรวจพบเส้นใต้เดิม: คงขีดเส้นใต้ไว้ (ต่อเส้นใต้ช่องกรอกไม่ให้แหว่ง/ขาด)')
            self.chk_underline.setStyleSheet('font-weight: 600; color: #153b68;')
        r3.addWidget(self.chk_underline)
        r3.addStretch()
        layout.addLayout(r3)

        # Buttons
        btn_box = QHBoxLayout()
        btn_box.addStretch()
        self.btn_ok = QPushButton('✓ นำไปใช้ (แทนที่ทันที)')
        self.btn_ok.setStyleSheet('background:#205b97; color:white; font-weight:600; padding:7px 20px;')
        self.btn_ok.clicked.connect(self.accept)
        self.input_text.returnPressed.connect(self.accept)

        self.btn_cancel = QPushButton('ยกเลิก')
        self.btn_cancel.clicked.connect(self.reject)

        btn_box.addWidget(self.btn_ok)
        btn_box.addWidget(self.btn_cancel)
        layout.addLayout(btn_box)

    def get_values(self):
        return (
            self.input_text.text(),
            self.spin_size.value(),
            self.chk_autofit.isChecked(),
            self.chk_underline.isChecked()
        )
