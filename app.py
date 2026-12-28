# SPDX-License-Identifier: AGPL-3.0-only
"""Local PDF page insertion. Requires PySide6 and PyMuPDF."""
import os
import sys
import json
import tempfile
from pathlib import Path
import pymupdf
from storage import write_new_file

__version__ = "1.1.0"
from PySide6.QtCore import Qt, QSize, Signal, QTimer, QProcess
from PySide6.QtGui import QImage, QPixmap, QIcon, QColor, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QPushButton, QLabel, QFileDialog, QMessageBox, QListWidget, QListWidgetItem, QSplitter, QGraphicsView, QGraphicsScene, QGraphicsRectItem, QAbstractItemView, QListView, QDialog, QDialogButtonBox, QTextEdit)


def import_worker_command():
    if getattr(sys, 'frozen', False):
        return str(Path(sys.executable).with_name('GETEditWorker.exe')), []
    return sys.executable, [str(Path(__file__).with_name('import_worker.py'))]


def startup_paths(arguments, environ=None, cwd=None):
    from urllib.parse import urlsplit
    from urllib.request import url2pathname
    environ = os.environ if environ is None else environ
    def local_path(value):
        if value.startswith('file:'):
            uri=urlsplit(value)
            if uri.netloc not in ('','localhost'):
                raise ValueError('กรุณาคัดลอกไฟล์ลงเครื่องก่อนเปิด')
            return Path(url2pathname(uri.path))
        return Path(value)
    base=environ.get('GETEDIT_LAUNCH_CWD') or environ.get('NAUTILUS_SCRIPT_CURRENT_URI') or cwd or Path.cwd()
    base=local_path(str(base))
    selected=environ.get('NAUTILUS_SCRIPT_SELECTED_FILE_PATHS','').splitlines()
    if not selected:selected=environ.get('NAUTILUS_SCRIPT_SELECTED_URIS','').splitlines()
    values=selected or arguments
    # Preserve selected spelling (including Windows 8.3 aliases). Imports
    # canonicalize later; startup only needs a correct absolute location.
    return [str((path if path.is_absolute() else base/path).absolute()) for path in map(local_path,values)]


def inspect_pdf(path):
    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            raise ValueError('ไฟล์นี้มีรหัสผ่าน กรุณาใช้ไฟล์ที่ปลดล็อกแล้ว')
        if not doc.is_pdf or not len(doc):
            raise ValueError('กรุณาเลือกไฟล์ PDF ที่มีหน้าเอกสาร')
        return len(doc)


def insert_pdf(main, extra, before, output):
    main, extra, output = map(Path, (main, extra, output))
    if output.resolve() in (main.resolve(), extra.resolve()):
        raise ValueError('กรุณาบันทึกเป็นไฟล์ใหม่เพื่อเก็บต้นฉบับไว้')
    if output.exists():
        raise ValueError('ชื่อไฟล์นี้มีอยู่แล้ว กรุณาตั้งชื่อใหม่')
    n, added = inspect_pdf(main), inspect_pdf(extra)
    if not 1 <= before <= n + 1:
        raise ValueError('ตำแหน่งหน้าที่แทรกไม่ถูกต้อง')
    with pymupdf.open(main) as doc, pymupdf.open(extra) as source:
        doc.insert_pdf(source, start_at=before - 1)
        data = doc.tobytes()
    with pymupdf.open(stream=data, filetype='pdf') as result:
        if len(result) != n + added:
            raise ValueError('จำนวนหน้าผลลัพธ์ไม่ถูกต้อง')
    write_new_file(output, data)
    return n + added


class PageList(QListWidget):
    orderRequested = Signal(list, int)
    viewportChanged = Signal()

    def __init__(self):
        super().__init__()
        self.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDropIndicatorShown(True)
        self.setDragDropOverwriteMode(False)
        self.setAutoScroll(True)
        self.setToolTip('กดค้างที่รูปหน้า แล้วลากเพื่อย้ายลำดับ')
        self.press_position = None
        self.drag_position = None
        self.dragging = False
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.scroll_timer = QTimer(self); self.scroll_timer.setInterval(40)
        self.scroll_timer.timeout.connect(self.scroll_while_dragging)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.viewportChanged.emit()

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if event.button()==Qt.MouseButton.LeftButton and self.indexAt(event.position().toPoint()).isValid():
            self.press_position=event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self.press_position is not None and event.buttons() & Qt.MouseButton.LeftButton:
            position=event.position().toPoint()
            if not self.dragging and (position-self.press_position).manhattanLength()>=QApplication.startDragDistance():
                self.dragging=True;self.setCursor(Qt.CursorShape.ClosedHandCursor);self.scroll_timer.start()
            if self.dragging:
                self.drag_position=position;self.viewport().update()
            event.accept();return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        dragging=self.dragging
        destination=self.destination_at(event.position().toPoint()) if dragging else None
        self.reset_drag()
        if dragging:
            self.move_selection(destination);event.accept();return
        super().mouseReleaseEvent(event)

    def reset_drag(self):
        self.press_position=None;self.drag_position=None;self.dragging=False
        self.scroll_timer.stop();self.unsetCursor();self.viewport().update()

    def keyPressEvent(self, event):
        if event.key()==Qt.Key.Key_Escape and self.dragging:
            self.reset_drag();event.accept();return
        super().keyPressEvent(event)

    def scroll_while_dragging(self):
        if self.drag_position is None:return
        y=self.drag_position.y();bar=self.verticalScrollBar()
        step=-24 if y<32 else 24 if y>self.viewport().height()-32 else 0
        if step:bar.setValue(bar.value()+step);self.viewport().update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.dragging or self.drag_position is None or not self.count():return
        destination=self.destination_at(self.drag_position)
        row=min(destination,self.count()-1);rect=self.visualItemRect(self.item(row))
        painter=QPainter(self.viewport());painter.setPen(QPen(QColor('#1174d0'),3))
        if self.viewMode()==QListView.ViewMode.IconMode:
            x=rect.left() if destination<self.count() else rect.right()
            painter.drawLine(x,rect.top(),x,rect.bottom())
        else:
            y=rect.top() if destination<self.count() else rect.bottom()
            painter.drawLine(rect.left(),y,rect.right(),y)

    def move_selection(self, destination):
        selected = sorted(self.row(item) for item in self.selectedItems())
        if not selected: return
        remaining = [row for row in range(self.count()) if row not in selected]
        insertion = destination - sum(row < destination for row in selected)
        order = remaining[:insertion] + selected + remaining[insertion:]
        self.orderRequested.emit(order, insertion)

    def destination_at(self, position):
        target = self.indexAt(position)
        if target.isValid():
            rect = self.visualRect(target)
            after = position.x() >= rect.center().x() if self.viewMode() == QListView.ViewMode.IconMode else position.y() >= rect.center().y()
            destination = target.row() + after
        elif self.count() and self.viewMode() == QListView.ViewMode.IconMode:
            # Gaps between tiles still belong to the nearest row/column.
            def distance(row):
                rect = self.visualItemRect(self.item(row))
                dx = max(rect.left()-position.x(), 0, position.x()-rect.right())
                dy = max(rect.top()-position.y(), 0, position.y()-rect.bottom())
                return dx*dx + dy*dy
            row = min(range(self.count()), key=distance)
            rect = self.visualItemRect(self.item(row))
            destination = row + (position.y() > rect.bottom() or position.x() >= rect.center().x())
        else:
            destination = self.count()
        return destination

    def dropEvent(self, event):
        if event.source() is not self:
            event.ignore();return
        self.move_selection(self.destination_at(event.position().toPoint()))
        event.setDropAction(Qt.DropAction.MoveAction);event.accept()


class TextSpanItem(QGraphicsRectItem):
    def __init__(self, span, scale, callback):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPen, QBrush, QColor
        bbox = span['bbox']
        rect = QRectF(
            bbox[0] * scale,
            bbox[1] * scale,
            max(4.0, (bbox[2] - bbox[0]) * scale),
            max(4.0, (bbox[3] - bbox[1]) * scale)
        )
        super().__init__(rect)
        self.span = span
        self.callback = callback
        area = max(1.0, rect.width() * rect.height())
        self.setZValue(1000.0 / area)
        self.setPen(QPen(QColor(2, 136, 209, 90), 1.0, Qt.PenStyle.DotLine))
        self.setBrush(QBrush(QColor(3, 169, 244, 20)))
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        font_clean = span.get('font', '').split('+')[-1]
        self.setToolTip(f"คลิกเพื่อแก้ไข:\n\"{span.get('text', '')}\"\nฟอนต์: {font_clean} (ขนาด {span.get('size', 12):.1f} pt)")

    def hoverEnterEvent(self, event):
        from PySide6.QtGui import QPen, QBrush, QColor
        self.setBrush(QBrush(QColor(3, 169, 244, 85)))
        self.setPen(QPen(QColor('#01579b'), 1.8))
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event):
        from PySide6.QtGui import QPen, QBrush, QColor
        self.setBrush(QBrush(QColor(3, 169, 244, 20)))
        self.setPen(QPen(QColor(2, 136, 209, 90), 1.0, Qt.PenStyle.DotLine))
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.callback(self.span)
            event.accept()
            return
        super().mousePressEvent(event)


class PageView(QGraphicsView):
    typewriterRequested = Signal(object)
    spanClicked = Signal(object)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor('#dfe4eb'))
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setMinimumSize(300, 300)
        self.fit = True
        self.current_scale = 1.0
        self.typewriter_mode = False
        self.detect_mode = False
        self.span_items = []
        self.current_page = None
        self.drag_start = None
        self.rubber_band = None

    def set_detect_mode(self, enabled, page=None):
        self.detect_mode = enabled
        self.clear_span_items()
        if page is not None:
            self.current_page = page
        if enabled and self.current_page is not None:
            self.populate_spans(self.current_page)

    def clear_span_items(self):
        for item in self.span_items:
            try:
                self.scene().removeItem(item)
            except Exception:
                pass
        self.span_items.clear()

    def populate_spans(self, page):
        self.clear_span_items()
        d = page.get_text('dict')
        scale = getattr(self, 'current_scale', 1.0)
        for b in d.get('blocks', []):
            for l in b.get('lines', []):
                for s in l.get('spans', []):
                    if s.get('text', '').strip():
                        item = TextSpanItem(s, scale, lambda span=s: self.spanClicked.emit(span))
                        self.scene().addItem(item)
                        self.span_items.append(item)

    def set_typewriter_mode(self, enabled):
        self.typewriter_mode = enabled
        if enabled:
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.unsetCursor()
        if self.rubber_band:
            self.scene().removeItem(self.rubber_band)
            self.rubber_band = None
        self.drag_start = None

    def mousePressEvent(self, event):
        if self.typewriter_mode and event.button() == Qt.MouseButton.LeftButton:
            from PySide6.QtCore import QRectF
            from PySide6.QtGui import QBrush
            self.drag_start = self.mapToScene(event.position().toPoint())
            if self.rubber_band:
                self.scene().removeItem(self.rubber_band)
            self.rubber_band = self.scene().addRect(QRectF(self.drag_start, self.drag_start), QPen(QColor('#1976d2'), 2, Qt.PenStyle.DashLine), QBrush(QColor(25, 118, 210, 40)))
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.typewriter_mode and self.drag_start is not None and self.rubber_band is not None:
            from PySide6.QtCore import QRectF
            curr = self.mapToScene(event.position().toPoint())
            rect = QRectF(
                min(self.drag_start.x(), curr.x()),
                min(self.drag_start.y(), curr.y()),
                max(2.0, abs(curr.x() - self.drag_start.x())),
                max(2.0, abs(curr.y() - self.drag_start.y()))
            )
            self.rubber_band.setRect(rect)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.typewriter_mode and self.drag_start is not None and event.button() == Qt.MouseButton.LeftButton:
            from PySide6.QtCore import QRectF
            curr = self.mapToScene(event.position().toPoint())
            rect = QRectF(
                min(self.drag_start.x(), curr.x()),
                min(self.drag_start.y(), curr.y()),
                abs(curr.x() - self.drag_start.x()),
                abs(curr.y() - self.drag_start.y())
            )
            if self.rubber_band:
                self.scene().removeItem(self.rubber_band)
                self.rubber_band = None
            self.drag_start = None

            if rect.width() < 12 and rect.height() < 12:
                rect.setWidth(120)
                rect.setHeight(22)

            self.typewriterRequested.emit(rect)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def show_page(self, page):
        self.scene().clear()
        self.current_page = page
        self.span_items.clear()
        scale = min(1.5, 2048 / max(page.rect.width, page.rect.height, 1))
        self.current_scale = scale
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
        self.scene().addPixmap(QPixmap.fromImage(image))
        self.scene().setSceneRect(0, 0, pix.width, pix.height)
        if self.detect_mode:
            self.populate_spans(page)
        if self.fit:
            self.fit_page()

    def clear(self):
        self.scene().clear(); self.scene().setSceneRect(0, 0, 1, 1)

    def fit_page(self):
        self.fit = True
        self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def zoom(self, factor):
        scale = self.transform().m11() * factor
        if .05 < scale < 8:
            self.fit = False; self.scale(factor, factor)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.fit: self.fit_page()


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.document = pymupdf.open()
        self.sources = set()
        self.history = []
        self.future = []
        self.busy = False
        self.import_job = None
        self.import_folder = None
        self.close_after_import = False
        self.changed = False
        self.revision = self.saved_revision = self.serial = 0
        self.setWindowTitle(f'GETEdit {__version__} — จัดหน้า PDF')
        self.resize(1120, 840)
        self.setStyleSheet("""
            QMainWindow {background:#eef1f5; color:#25354a;}
            QLabel {color:#25354a;}
            QPushButton {padding:5px 10px; border:1px solid #c5ceda; border-radius:4px; background:#ffffff; color:#25354a;}
            QPushButton:hover {background:#e3efff; border-color:#3275bd;}
            QPushButton:checked {background:#d9eaff; border-color:#3275bd; color:#153b68;}
            QPushButton:disabled {color:#8a96a6; background:#edf0f4;}
            QListWidget {background:white; border:1px solid #c5ceda; padding:3px;}
            QListWidget::item {padding:4px; border-bottom:1px solid #e3e8ef;}
            QListWidget::item:selected {background:#d9eaff; color:#153b68; border:1px solid #6c9bd0;}
        """)
        root = QWidget(); self.setCentralWidget(root)
        layout = QVBoxLayout(root); layout.setContentsMargins(0,0,0,0); layout.setSpacing(0)
        ribbon = QWidget(); ribbon.setStyleSheet('background:#f7f9fc;')
        ribbon_layout = QHBoxLayout(ribbon); ribbon_layout.setContentsMargins(8,6,8,6)
        self.add = QPushButton('เพิ่มไฟล์…'); self.add.clicked.connect(self.choose)
        self.add.setStyleSheet('background:#205b97; color:white; font-weight:600; padding:6px 14px;')
        ribbon_layout.addWidget(self.add)
        self.remove = QPushButton('ลบหน้า'); self.remove.clicked.connect(self.delete_pages)
        ribbon_layout.addWidget(self.remove)
        self.copy_button=QPushButton('คัดลอก');self.copy_button.clicked.connect(self.copy_pages)
        self.paste_button=QPushButton('วาง');self.paste_button.clicked.connect(self.paste_pages)
        ribbon_layout.addWidget(self.copy_button);ribbon_layout.addWidget(self.paste_button)
        self.edit_text_button = QPushButton('แก้ไขข้อความ…')
        self.edit_text_button.setToolTip('แก้ไข ลบ หรือแทนที่ข้อความใน PDF (Ctrl+H)')
        self.edit_text_button.clicked.connect(self.open_edit_text_dialog)
        ribbon_layout.addWidget(self.edit_text_button)
        self.detect_button = QPushButton('🎯 ตรวจจับข้อความและคลิกแก้')
        self.detect_button.setCheckable(True)
        self.detect_button.setStyleSheet('font-weight:600;')
        self.detect_button.setToolTip('ตรวจจับข้อความทั้งหมดในหน้านี้ แล้วคลิกที่ข้อความเพื่อแก้ไข โดยดึงฟอนต์และขนาด px เดิมมาใช้เป๊ะๆ (Ctrl+D)')
        self.detect_button.clicked.connect(self.toggle_detect_tool)
        ribbon_layout.addWidget(self.detect_button)
        self.typewriter_button = QPushButton('✏️ ลบ/พิมพ์ทับ (Typewriter)')
        self.typewriter_button.setCheckable(True)
        self.typewriter_button.setToolTip('เครื่องมือพิมพ์ดีดแบบ Foxit: ลากคลุมบนเอกสารเพื่อลบข้อความ หรือพิมพ์ข้อความใหม่ทับลงไปได้ทันที (Ctrl+T)')
        self.typewriter_button.clicked.connect(self.toggle_typewriter_tool)
        ribbon_layout.addWidget(self.typewriter_button)
        self.edit_word_button = QPushButton('เปิดแก้ใน Word (.docx)…')
        self.edit_word_button.setToolTip('แปลงเอกสารเป็นไฟล์ Word (.docx) เพื่อเปิดพิมพ์และแก้ไขอย่างอิสระ 100% (Ctrl+W)')
        self.edit_word_button.clicked.connect(self.edit_in_word)
        ribbon_layout.addWidget(self.edit_word_button)
        self.back = QPushButton('เลิกทำ'); self.back.clicked.connect(self.undo)
        ribbon_layout.addWidget(self.back)
        self.forward = QPushButton('ทำซ้ำ'); self.forward.clicked.connect(self.redo)
        self.back.setToolTip('เลิกทำขั้นตอนล่าสุด (Ctrl+Z)')
        self.forward.setToolTip('ทำขั้นตอนที่เพิ่งเลิกทำอีกครั้ง (Ctrl+Y)')
        ribbon_layout.addWidget(self.forward); ribbon_layout.addStretch()
        self.grid_button = QPushButton('ดูทุกหน้า')
        self.detail_button = QPushButton('อ่านทีละหน้า')
        for button in (self.grid_button, self.detail_button): button.setCheckable(True)
        self.grid_button.clicked.connect(lambda: self.set_grid_view(True))
        self.detail_button.clicked.connect(lambda: self.set_grid_view(False))
        ribbon_layout.addWidget(self.grid_button); ribbon_layout.addWidget(self.detail_button)
        self.save = QPushButton('บันทึกเป็น…'); self.save.clicked.connect(self.export)
        ribbon_layout.addWidget(self.save)
        self.help_button = QPushButton('?')
        self.help_button.setFixedWidth(30)
        self.help_button.setAccessibleName('คีย์ลัดและวิธีใช้งาน')
        self.help_button.setToolTip('คีย์ลัดและวิธีใช้งาน (F1)')
        self.help_button.clicked.connect(self.show_help)
        ribbon_layout.addWidget(self.help_button); layout.addWidget(ribbon)
        self.help_dialog = None
        self.hint = QLabel()
        self.hint.setStyleSheet('padding:4px 8px; border-bottom:1px solid #ccd5df; background:white;')
        self.hint.hide()
        split = QSplitter(); self.split = split
        sidebar = QWidget(); self.sidebar=sidebar; left = QVBoxLayout(sidebar); left.setContentsMargins(6,6,3,6)
        left.addWidget(QLabel('หน้าเอกสาร'))
        self.pages = PageList(); self.pages.setIconSize(QSize(110,150))
        self.pages.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.pages.orderRequested.connect(self.reorder_pages)
        self.pages.currentRowChanged.connect(self.preview)
        self.pages.itemDoubleClicked.connect(lambda *_: self.set_grid_view(False))
        self.pages.itemSelectionChanged.connect(self.update_controls)
        self.thumb_ready = set()
        self.thumb_timer = QTimer(self); self.thumb_timer.setSingleShot(True)
        self.thumb_timer.timeout.connect(self.render_thumbnails)
        self.pages.verticalScrollBar().valueChanged.connect(self.schedule_thumbnails)
        self.pages.viewportChanged.connect(self.schedule_thumbnails)
        left.addWidget(self.pages); split.addWidget(sidebar)
        panel=QWidget(); self.detail_panel=panel; box=QVBoxLayout(panel);box.setContentsMargins(4,6,6,6)
        view_bar=QHBoxLayout();self.caption=QLabel('ยังไม่มีเอกสาร');view_bar.addWidget(self.caption);view_bar.addStretch()
        self.viewer=PageView()
        self.viewer.typewriterRequested.connect(self.on_typewriter_commit)
        self.viewer.spanClicked.connect(self.on_span_clicked)
        for text, callback in [('−',lambda:self.viewer.zoom(.8)), ('＋',lambda:self.viewer.zoom(1.25)), ('พอดีหน้าต่าง',self.viewer.fit_page)]:
            button=QPushButton(text);button.clicked.connect(callback);view_bar.addWidget(button)
        box.addLayout(view_bar);box.addWidget(self.viewer,1);split.addWidget(panel)
        split.setSizes([230,890]);layout.addWidget(split,1)
        self.summary=QLabel('  กด “เพิ่มไฟล์…” เพื่อเริ่มจัดหน้า')
        self.summary.setStyleSheet('padding:4px 8px; background:white; border-top:1px solid #ccd5df;')
        layout.addWidget(self.summary)
        from PySide6.QtGui import QShortcut, QKeySequence
        for key, callback in [('Delete',self.delete_pages),('Ctrl+Z',self.undo),('Ctrl+Y',self.redo),('Ctrl+Shift+Z',self.redo),('Ctrl+O',self.choose),('Ctrl+C',self.copy_pages),('Ctrl+V',self.paste_pages),('Ctrl+H',self.open_edit_text_dialog),('Ctrl+F',self.open_edit_text_dialog),('Ctrl+D',self.toggle_detect_shortcut),('Ctrl+T',self.toggle_typewriter_shortcut),('Ctrl+W',self.edit_in_word),('Ctrl+Shift+S',self.export),('F1',self.show_help)]:
            shortcut=QShortcut(QKeySequence(key),self);shortcut.activated.connect(callback)
        QApplication.clipboard().dataChanged.connect(self.update_controls)
        self.set_grid_view(True)
        self.update_controls()

    def show_help(self):
        if self.help_dialog is None:
            dialog=QDialog(self)
            dialog.setWindowTitle('คีย์ลัดและวิธีใช้งาน')
            dialog.setMinimumWidth(480)
            box=QVBoxLayout(dialog)
            text=QLabel("""
                <h3>คีย์ลัด</h3>
                <table cellpadding="7">
                <tr><td><b>Ctrl + O</b></td><td>เพิ่มไฟล์</td></tr>
                <tr><td><b>Ctrl + Shift + S</b></td><td>บันทึกเป็น PDF ใหม่</td></tr>
                <tr><td><b>Ctrl + C</b></td><td>คัดลอกหน้าที่เลือก</td></tr>
                <tr><td><b>Ctrl + V</b></td><td>วางสำเนาต่อจากหน้าปัจจุบัน</td></tr>
                <tr><td><b>Ctrl + H / Ctrl + F</b></td><td>แก้ไข / แทนที่ข้อความใน PDF</td></tr>
                <tr><td><b>Ctrl + D</b></td><td>สลับโหมดตรวจจับข้อความและคลิกแก้ (Detect & Edit)</td></tr>
                <tr><td><b>Ctrl + T</b></td><td>สลับเครื่องมือ ลบ/พิมพ์ทับ (Typewriter แบบ Foxit)</td></tr>
                <tr><td><b>Ctrl + W</b></td><td>แปลงเป็น Word (.docx) เพื่อเปิดพิมพ์แก้ไขอิสระ</td></tr>
                <tr><td><b>Delete</b></td><td>ลบหน้าที่เลือก</td></tr>
                <tr><td><b>Ctrl + Z</b></td><td>เลิกทำ</td></tr>
                <tr><td><b>Ctrl + Y / Ctrl + Shift + Z</b></td><td>ทำซ้ำ</td></tr>
                <tr><td><b>Ctrl + A</b></td><td>เลือกทุกหน้าในรายการหน้า</td></tr>
                <tr><td><b>F1</b></td><td>เปิดหน้าช่วยเหลือนี้</td></tr>
                <tr><td><b>Esc</b></td><td>ยกเลิกการลาก หรือปิดหน้าช่วยเหลือ</td></tr>
                </table>
                <h3>ใช้เมาส์</h3>
                <p>ลากรูปย่อเพื่อจัดลำดับหน้า<br>
                ดับเบิลคลิกที่รูปย่อเพื่ออ่านทีละหน้า<br>
                กด Ctrl ค้างแล้วคลิกเพื่อเลือกหลายหน้า<br>
                กด Shift ค้างแล้วคลิกเพื่อเลือกหน้าเป็นช่วง</p>
                """)
            text.setTextFormat(Qt.TextFormat.RichText)
            box.addWidget(text)
            buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            buttons.button(QDialogButtonBox.StandardButton.Close).setText('ปิด')
            buttons.rejected.connect(dialog.reject);box.addWidget(buttons)
            self.help_dialog=dialog
        self.help_dialog.show();self.help_dialog.raise_();self.help_dialog.activateWindow()

    def set_grid_view(self, enabled):
        self.grid_button.setChecked(enabled); self.detail_button.setChecked(not enabled)
        self.detail_panel.setVisible(not enabled)
        self.sidebar.setMinimumWidth(160)
        self.sidebar.setMaximumWidth(16777215 if enabled else 228)
        self.hint.setText('ลากรูปย่อเพื่อจัดลำดับ • ดับเบิลคลิกเพื่ออ่าน • Ctrl / Shift เลือกหลายหน้า' if enabled else 'คลิกรูปย่อด้านซ้ายเพื่อเปลี่ยนหน้า • ลากเพื่อย้าย • กด “ดูทุกหน้า” เพื่อจัดเรียงแบบตาราง')
        if enabled:
            if self.detect_button.isChecked():
                self.detect_button.setChecked(False)
                self.viewer.set_detect_mode(False)
            if self.typewriter_button.isChecked():
                self.typewriter_button.setChecked(False)
                self.viewer.set_typewriter_mode(False)
            self.pages.setViewMode(QListView.ViewMode.IconMode)
            self.pages.setFlow(QListView.Flow.LeftToRight)
            self.pages.setWrapping(True)
            self.pages.setResizeMode(QListView.ResizeMode.Adjust)
            self.pages.setIconSize(QSize(125,165))
            self.pages.setGridSize(QSize(150,self.grid_height()))
        else:
            self.pages.setViewMode(QListView.ViewMode.ListMode)
            self.pages.setFlow(QListView.Flow.TopToBottom)
            self.pages.setWrapping(False)
            self.pages.setIconSize(QSize(110,150))
            self.pages.setGridSize(QSize())
            self.split.setSizes([210,max(300,self.width()-210)])
        self.pages.setMovement(QListView.Movement.Static)
        self.pages.setDragDropMode(QAbstractItemView.DragDropMode.NoDragDrop)
        self.size_page_items()
        self.pages.doItemsLayout()
        if not enabled: self.preview()
        self.schedule_thumbnails()

    def grid_height(self):
        heights=[min(165,125*page.rect.height/max(page.rect.width,1)) for page in self.document]
        return max(106,int(max(heights,default=150))+26)

    def size_page_items(self):
        grid=self.grid_button.isChecked()
        if grid:self.pages.setGridSize(QSize(150,self.grid_height()))
        grid_height=self.grid_height() if grid else 0
        for number,page in enumerate(self.document):
            height=min(145,110*page.rect.height/max(page.rect.width,1))
            self.pages.item(number).setSizeHint(QSize(140,grid_height if grid else max(68,int(height)+10)))

    def status_text(self):
        return f'{len(self.document)} หน้า • ไฟล์ต้นฉบับไม่เปลี่ยนแปลง'

    def update_controls(self):
        self.remove.setEnabled(not self.busy and bool(self.pages.selectedItems()))
        self.copy_button.setEnabled(not self.busy and bool(self.pages.selectedItems()))
        mime=QApplication.clipboard().mimeData()
        self.paste_button.setEnabled(not self.busy and mime is not None and (mime.hasFormat('application/x-getedit-pages') or mime.hasFormat('application/pdf')))
        self.edit_text_button.setEnabled(not self.busy and bool(len(self.document)))
        self.detect_button.setEnabled(not self.busy and bool(len(self.document)))
        self.typewriter_button.setEnabled(not self.busy and bool(len(self.document)))
        self.edit_word_button.setEnabled(not self.busy and bool(len(self.document)))
        self.save.setEnabled(not self.busy and bool(len(self.document)))
        self.back.setEnabled(not self.busy and bool(self.history))
        self.forward.setEnabled(not self.busy and bool(self.future))

    def toggle_detect_shortcut(self):
        if not self.detect_button.isEnabled(): return
        self.detect_button.setChecked(not self.detect_button.isChecked())
        self.toggle_detect_tool()

    def toggle_detect_tool(self):
        enabled = self.detect_button.isChecked()
        if enabled and self.typewriter_button.isChecked():
            self.typewriter_button.setChecked(False)
            self.viewer.set_typewriter_mode(False)

        curr_page = self.document[self.pages.currentRow()] if 0 <= self.pages.currentRow() < len(self.document) else None
        self.viewer.set_detect_mode(enabled, page=curr_page)
        if enabled:
            if self.grid_button.isChecked():
                self.set_grid_view(False)
            self.hint.setText('🎯 โหมดตรวจจับข้อความ: เลื่อนเมาส์ไปชี้ข้อความที่ต้องการแก้ แล้วคลิกเพื่อแก้ไขได้ทันที (ฟอนต์และขนาด px จะตรงเป๊ะอัตโนมัติ)')
            self.hint.show()
        else:
            self.hint.hide()

    def on_span_clicked(self, span):
        if self.busy or not len(self.document): return
        curr_idx = self.pages.currentRow()
        if not (0 <= curr_idx < len(self.document)): return

        page = self.document[curr_idx]
        from text_editor import (DetectSpanEditDialog, choose_font_for_text,
                                 match_font_file, find_exact_underline_y,
                                 reconnect_underline, remove_text_span_from_stream)

        r = pymupdf.Rect(span['bbox'])
        origin = span.get('origin', (r.x0, r.y1 - (r.height * 0.22)))
        font_size = float(span.get('size', 12.0))

        detected_underline_y = find_exact_underline_y(page, span['bbox'], origin[1], font_size)
        has_underline = (detected_underline_y is not None)

        dialog = DetectSpanEditDialog(span, has_underline=has_underline, parent=self)
        if dialog.exec():
            new_text, chosen_size, auto_fit, keep_underline = dialog.get_values()
            if new_text == span.get('text', '') and chosen_size == font_size and not keep_underline:
                return

            self.remember(self.snapshot())

            try:
                # 1. Try surgical stream removal first (preserves background dots/lines 100%)
                stream_removed = remove_text_span_from_stream(page, span)

                if not stream_removed:
                    underline_y = detected_underline_y
                    if keep_underline and underline_y is None:
                        underline_y = origin[1] + (font_size * 0.28)

                    page.add_redact_annot(r)
                    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)

                    if keep_underline and underline_y:
                        reconnect_underline(page, r, underline_y, color=(0, 0, 0), width=0.6)

                if new_text.strip():
                    font_file = choose_font_for_text(new_text, match_font_file(span.get('font', '')))
                    actual_size = chosen_size
                    if auto_fit and font_file:
                        try:
                            font_obj = pymupdf.Font(fontfile=font_file)
                            new_len = font_obj.text_length(new_text, fontsize=chosen_size)
                            if new_len > r.width * 1.05 and r.width > 5:
                                scale_factor = r.width / new_len
                                actual_size = max(6.0, chosen_size * scale_factor)
                        except Exception:
                            pass

                    if font_file:
                        page.insert_font(fontname='th_span', fontfile=font_file)
                        page.insert_text(pymupdf.Point(origin), new_text, fontname='th_span', fontsize=actual_size, color=(0, 0, 0))
                    else:
                        page.insert_text(pymupdf.Point(origin), new_text, fontsize=actual_size, color=(0, 0, 0))

                self.mark_changed()
                self.preview()
                self.schedule_thumbnails()
            except Exception as error:
                QMessageBox.warning(self, 'เกิดข้อผิดพลาดในการแก้ไข', str(error))

    def toggle_typewriter_shortcut(self):
        if not self.typewriter_button.isEnabled(): return
        self.typewriter_button.setChecked(not self.typewriter_button.isChecked())
        self.toggle_typewriter_tool()

    def toggle_typewriter_tool(self):
        enabled = self.typewriter_button.isChecked()
        if enabled and self.detect_button.isChecked():
            self.detect_button.setChecked(False)
            self.viewer.set_detect_mode(False)

        self.viewer.set_typewriter_mode(enabled)
        if enabled:
            if self.grid_button.isChecked():
                self.set_grid_view(False)
            self.hint.setText('โหมดพิมพ์ดีดแบบ Foxit: ลากคลุมบริเวณบนเอกสารเพื่อลบ หรือพิมพ์ข้อความทับลงไปได้ทันที')
            self.hint.show()
        else:
            self.hint.hide()

    def on_typewriter_commit(self, scene_rect):
        if self.busy or not len(self.document): return
        curr_idx = self.pages.currentRow()
        if not (0 <= curr_idx < len(self.document)): return

        page = self.document[curr_idx]
        scale = getattr(self.viewer, 'current_scale', 1.0)
        pdf_rect = pymupdf.Rect(
            scene_rect.x() / scale,
            scene_rect.y() / scale,
            (scene_rect.x() + scene_rect.width()) / scale,
            (scene_rect.y() + scene_rect.height()) / scale
        )

        from text_editor import TypewriterDialog, choose_font_for_text
        def_size = max(8, min(40, int(pdf_rect.height * 0.72)))
        dialog = TypewriterDialog(self, default_size=def_size)
        if dialog.exec():
            text, whiteout, font_size, color, draw_underline = dialog.get_values()
            if not text and not whiteout and not draw_underline:
                return

            self.remember(self.snapshot())
            if whiteout:
                page.draw_rect(pdf_rect, color=None, fill=(1, 1, 1))

            if text:
                font_path = choose_font_for_text(text)
                baseline_y = pdf_rect.y1 - (pdf_rect.height * 0.22)
                if font_path:
                    page.insert_font(fontname='th_tw', fontfile=font_path)
                    page.insert_text(pymupdf.Point(pdf_rect.x0 + 2, baseline_y), text, fontname='th_tw', fontsize=font_size, color=color)
                else:
                    page.insert_text(pymupdf.Point(pdf_rect.x0 + 2, baseline_y), text, fontsize=font_size, color=color)

            if draw_underline:
                underline_y = pdf_rect.y1 - 2
                page.draw_line(pymupdf.Point(pdf_rect.x0, underline_y), pymupdf.Point(pdf_rect.x1, underline_y), color=color, width=0.6)

            self.mark_changed()
            self.preview()
            self.schedule_thumbnails()

    def edit_in_word(self):
        if self.busy or not len(self.document): return
        default_name = "GETEdit_เอกสาร.docx"
        if self.sources:
            src = next(iter(self.sources))
            stem = Path(src).stem
            if stem.endswith('.docx'): stem = stem[:-5]
            default_name = f"{stem}_แก้ไข.docx"
        
        path, _ = QFileDialog.getSaveFileName(self, 'บันทึกเป็นไฟล์ Word (.docx) เพื่อเปิดแก้ไข', default_name, 'Word Document (*.docx)')
        if not path: return
        if not path.lower().endswith('.docx'): path += '.docx'
        
        self.summary.setText('กำลังแปลง PDF เป็นไฟล์ Word (.docx)...')
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        succeeded = False
        try:
            try:
                from pdf2docx import Converter
            except ImportError:
                QApplication.restoreOverrideCursor()
                QMessageBox.warning(
                    self,
                    'ยังไม่ได้ติดตั้งตัวแปลง Word',
                    'ฟีเจอร์แปลงเป็น Word (.docx) ต้องติดตั้งแพ็กเกจเสริม pdf2docx ก่อน:\n'
                    'pip install pdf2docx',
                )
                return
            import subprocess
            with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as tmp_pdf:
                tmp_pdf.write(self.document.tobytes())
                tmp_pdf_path = tmp_pdf.name

            try:
                cv = Converter(tmp_pdf_path)
                try:
                    cv.convert(path)
                finally:
                    cv.close()
            finally:
                if os.path.exists(tmp_pdf_path):
                    os.unlink(tmp_pdf_path)

            if sys.platform == 'win32':
                os.startfile(path)
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', path])
            else:
                subprocess.Popen(['xdg-open', path])

            succeeded = True
        except Exception as error:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, 'แปลงเป็น Word ไม่สำเร็จ', str(error))
            return
        finally:
            if QApplication.overrideCursor() is not None:
                QApplication.restoreOverrideCursor()
            self.summary.setText(self.status_text())

        if succeeded:
            self.summary.setText(f'เปิดไฟล์ Word สำเร็จ: {Path(path).name}')
            QMessageBox.information(self, 'เปิดไฟล์ Word เรียบร้อย',
                f'แปลงเป็นไฟล์ Word สำเร็จและเปิดโปรแกรมพิมพ์งานให้แล้ว:\n{path}\n\n'
                'คุณสามารถพิมพ์ ลบ เพิ่มข้อความ ย่อหน้า และจัดหน้าได้อิสระ 100%\n'
                'เมื่อแก้ไขเสร็จแล้ว สามารถบันทึก หรือส่งออกเป็น PDF ได้ทันทีครับ')

    def open_edit_text_dialog(self):
        if self.busy or not len(self.document): return
        from text_editor import EditTextDialog
        dialog = EditTextDialog(self)
        dialog.exec()

    def mark_changed(self):
        self.serial += 1
        self.revision = self.serial
        self.changed = self.revision != self.saved_revision

    def snapshot(self):
        return (self.document.tobytes() if len(self.document) else None, set(self.sources), self.pages.currentRow(), self.revision)

    def remember(self, state):
        self.future.clear()
        self.history.append(state)
        # Keep at most ten operations and 128 MB of PDF snapshots.
        while len(self.history)>10 or (len(self.history)>1 and sum(len(s[0] or b'') for s in self.history)>128*1024*1024):
            self.history.pop(0)

    def undo(self):
        if self.busy or not self.history:return
        self.future.append(self.snapshot())
        self.restore_state(self.history.pop())

    def redo(self):
        if self.busy or not self.future:return
        self.history.append(self.snapshot())
        self.restore_state(self.future.pop())

    def restore_state(self, state):
        data, sources, selected, revision=state
        self.document.close()
        self.document=pymupdf.open(stream=data,filetype='pdf') if data else pymupdf.open()
        self.sources=sources;self.revision=revision
        self.changed = self.revision != self.saved_revision
        self.refresh(selected)

    def reorder_pages(self, order, selected=0):
        if self.busy or order == list(range(len(self.document))): return
        if sorted(order) != list(range(len(self.document))):
            raise ValueError('ลำดับหน้าไม่ถูกต้อง')
        state = self.snapshot()
        self.document.select(order)
        self.remember(state)
        self.mark_changed()
        self.refresh(selected)

    def copy_pages(self):
        if self.busy:return
        indices=sorted(self.pages.row(item) for item in self.pages.selectedItems())
        if not indices:return
        with pymupdf.open() as copied:
            for index in indices:copied.insert_pdf(self.document,from_page=index,to_page=index)
            data=copied.tobytes()
        # Native Qt-created MIME avoids a PySide6 6.11 offscreen teardown
        # crash with Python-created QMimeData transferred to the clipboard.
        mime_owner=QTextEdit()
        mime=mime_owner.createMimeDataFromSelection()
        mime.setData('application/x-getedit-pages',data)
        mime.setData('application/pdf',data)
        QApplication.clipboard().setMimeData(mime)
        self.update_controls()

    def paste_pages(self):
        if self.busy:return
        mime=QApplication.clipboard().mimeData()
        if mime is None:return
        format_name=next((name for name in ('application/x-getedit-pages','application/pdf') if mime.hasFormat(name)),None)
        if format_name is None:return
        candidate=None
        try:
            state=self.snapshot()
            data=bytes(mime.data(format_name))
            candidate=pymupdf.open(stream=state[0],filetype='pdf') if state[0] else pymupdf.open()
            position=self.pages.currentRow()+1 if self.pages.currentRow()>=0 else len(candidate)
            with pymupdf.open(stream=data,filetype='pdf') as copied:
                if copied.needs_pass or not len(copied):raise ValueError('คลิปบอร์ดไม่มีหน้า PDF ที่วางได้')
                count=len(copied)
                candidate.insert_pdf(copied,start_at=position)
            self.document.close();self.document=candidate;candidate=None
            self.remember(state);self.mark_changed();self.refresh(position)
            self.pages.blockSignals(True);self.pages.clearSelection()
            for index in range(position,position+count):self.pages.item(index).setSelected(True)
            self.pages.blockSignals(False);self.update_controls()
        except Exception as error:
            if candidate is not None:candidate.close()
            QMessageBox.warning(self,'วางหน้าไม่ได้',str(error))

    def delete_pages(self):
        if self.busy:return
        indices=sorted(self.pages.row(item) for item in self.pages.selectedItems())
        if not indices:return
        self.remember(self.snapshot())
        if len(indices)==len(self.document):
            self.document.close();self.document=pymupdf.open()
        else:
            self.document.delete_pages(indices)
        self.mark_changed()
        self.refresh(min(indices[0],len(self.document)-1))

    def choose(self):
        if self.busy:return
        paths,_=QFileDialog.getOpenFileNames(self,'เลือกไฟล์ที่จะเพิ่ม — เลือกหลายไฟล์ได้','','ทุกไฟล์ (*)')
        if paths:self.begin_import(paths)

    def add_paths(self, paths):
        if self.busy:return
        from converter import convert_file
        position=len(self.document)
        first=position; state=self.snapshot(); errors=[];added=False
        self.centralWidget().setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for path in paths:
                self.summary.setText('กำลังเพิ่ม: '+Path(path).name)
                try:
                    data=convert_file(path)
                    with pymupdf.open(stream=data,filetype='pdf') as source:
                        self.document.insert_pdf(source,start_at=position);position+=len(source)
                    self.sources.add(Path(path).resolve());added=True
                except Exception as error:errors.append(Path(path).name+': '+str(error))
            if added:
                self.remember(state)
                self.mark_changed()
            self.refresh(first)
        finally:
            QApplication.restoreOverrideCursor();self.centralWidget().setEnabled(True);self.update_controls()
        if errors:QMessageBox.warning(self,'บางไฟล์เพิ่มไม่ได้','\n'.join(errors))

    def refresh(self, selected):
        self.thumb_timer.stop();self.thumb_ready.clear()
        self.pages.blockSignals(True);self.pages.clear()
        for number in range(len(self.document)):
            item=QListWidgetItem(f'หน้า {number+1}')
            item.setSizeHint(QSize(140,190));self.pages.addItem(item)
        self.pages.setCurrentRow(max(0,min(selected,len(self.document)-1)) if len(self.document) else -1)
        self.pages.blockSignals(False)
        self.size_page_items()
        self.summary.setText(self.status_text())
        self.preview();self.update_controls();self.schedule_thumbnails()

    def schedule_thumbnails(self,*_):
        if not self.busy:self.thumb_timer.start(0)

    def render_thumbnails(self):
        if self.busy:return
        viewport=self.pages.viewport().rect().adjusted(0,-205,0,205)
        pending=[i for i in range(self.pages.count()) if i not in self.thumb_ready and self.pages.visualItemRect(self.pages.item(i)).intersects(viewport)]
        for number in pending[:4]:
            try:
                page=self.document[number]
                scale=min(125/max(page.rect.width,1),165/max(page.rect.height,1))
                pix=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False)
                image=QImage(pix.samples,pix.width,pix.height,pix.stride,QImage.Format.Format_RGB888).copy()
                self.pages.item(number).setIcon(QIcon(QPixmap.fromImage(image)))
            except Exception:
                self.pages.item(number).setToolTip('แสดงภาพย่อไม่ได้ ลองเปิดหน้าใหญ่เพื่อตรวจสอบ')
            self.thumb_ready.add(number)
        if len(pending)>4:self.thumb_timer.start(0)

    def begin_import(self, paths):
        if self.busy or not paths:return
        self.busy=True;self.thumb_timer.stop();self.centralWidget().setEnabled(False)
        self.summary.setText('กำลังเตรียมหน้าเอกสาร…')
        self.import_paths=[str(Path(p).resolve()) for p in paths]
        self.import_output = ""
        self.import_folder=tempfile.TemporaryDirectory(prefix='getedit-import-',ignore_cleanup_errors=True)
        self.import_job=QProcess(self)
        self.import_job.readyReadStandardOutput.connect(self.import_progress)
        self.import_job.finished.connect(self.finish_import)
        self.import_job.errorOccurred.connect(self.import_error)
        self.import_timeout=QTimer(self);self.import_timeout.setSingleShot(True)
        self.import_timeout.timeout.connect(self.cancel_import)
        self.import_timeout.start(180000)
        request=json.dumps({'paths':self.import_paths,'directory':self.import_folder.name}).encode('utf-8')
        job=self.import_job
        # Windows may emit FailedToStart synchronously from start(). Send only
        # after started, without dereferencing fields cleaned up by that signal.
        job.started.connect(lambda:self.send_import_request(job,request))
        program, arguments = import_worker_command()
        job.start(program, arguments)
        self.update_controls()

    def send_import_request(self, job, request):
        if job is self.import_job:
            job.write(request);job.closeWriteChannel()

    def import_progress(self):
        if self.import_job is None:return
        self.import_output += bytes(self.import_job.readAllStandardOutput()).decode('utf-8',errors='replace')
        while '\n' in self.import_output:
            line, self.import_output = self.import_output.split('\n',1)
            try:
                index=json.loads(line)['index']
                self.summary.setText(f'กำลังเพิ่ม {index+1}/{len(self.import_paths)}: '+Path(self.import_paths[index]).name)
                self.import_timeout.start(180000)
            except (ValueError,KeyError,IndexError,TypeError):pass

    def import_error(self,error):
        if error==QProcess.ProcessError.FailedToStart:self.finish_import(1)

    def cancel_import(self):
        if self.import_job is None:return
        pid=int(self.import_job.processId())
        if os.name=='posix' and pid:
            import signal
            try:
                if os.getpgid(pid)==pid:os.killpg(pid,signal.SIGKILL)
                else:self.import_job.kill()
            except ProcessLookupError:pass
        elif os.name=='nt' and pid:
            import subprocess
            try:subprocess.run(['taskkill','/PID',str(pid),'/T','/F'],capture_output=True,timeout=5)
            except (OSError,subprocess.TimeoutExpired):self.import_job.kill()
        else:self.import_job.kill()

    def finish_import(self, exit_code, *_):
        if self.import_job is None:return
        self.import_timeout.stop();self.import_timeout.deleteLater()
        folder=Path(self.import_folder.name)
        errors=[]
        try:
            if self.close_after_import:return
            if exit_code:raise ValueError('การแปลงไฟล์หยุดทำงานหรือใช้เวลานานเกินกำหนด เอกสารเดิมยังอยู่ครบ')
            result=json.loads((folder/'result.json').read_text(encoding='utf-8'))
            errors=result['errors']
            if result['accepted']:
                data=self.document.tobytes() if len(self.document) else None
                candidate=pymupdf.open(stream=data,filetype='pdf') if data else pymupdf.open()
                try:
                    first=len(candidate)
                    with pymupdf.open(folder/'batch.pdf') as batch:candidate.insert_pdf(batch)
                    state=self.snapshot()
                except Exception:
                    candidate.close();raise
                self.document.close();self.document=candidate
                self.sources.update(Path(p) for p in result['accepted'])
                self.remember(state);self.mark_changed();self.refresh(first)
        except Exception as error:errors.append(str(error))
        finally:
            self.import_job.deleteLater();self.import_job=None
            self.import_folder.cleanup();self.import_folder=None
            self.busy=False;self.centralWidget().setEnabled(True);self.update_controls();self.schedule_thumbnails();self.preview()
            if not self.close_after_import:self.summary.setText(self.status_text())
            if errors:QMessageBox.warning(self,'บางไฟล์เพิ่มไม่ได้','\n'.join(errors))
            if self.close_after_import:
                self.close_after_import=False;QTimer.singleShot(0,self.close)

    def preview(self,*_):
        if self.busy:return
        index=self.pages.currentRow()
        if index<0:
            self.viewer.clear();self.caption.setText('เพิ่มไฟล์เพื่อเริ่มจัดหน้า');return
        if not self.grid_button.isChecked():
            try:self.viewer.show_page(self.document[index])
            except Exception as error:
                self.viewer.clear();QMessageBox.warning(self,'แสดงหน้านี้ไม่ได้',str(error))
        self.caption.setText(f'หน้า {index+1} จาก {len(self.document)}')

    def export_bytes(self):
        if not len(self.document):raise ValueError('เพิ่มหน้าเอกสารก่อนบันทึก')
        return self.document.tobytes()

    def export(self):
        if self.busy or not len(self.document):return
        path,_=QFileDialog.getSaveFileName(self,'บันทึก PDF เป็นไฟล์ใหม่','GETEdit_จัดหน้า.pdf','PDF (*.pdf)')
        if not path:return
        if not path.lower().endswith('.pdf'):path+='.pdf'
        try:
            if Path(path).exists() or Path(path).resolve() in self.sources:raise ValueError('กรุณาใช้ชื่อไฟล์ใหม่ เพื่อเก็บต้นฉบับไว้')
            data=self.export_bytes()
            write_new_file(path, data)
            self.saved_revision = self.revision
            self.changed=False
            QMessageBox.information(self,'บันทึกเรียบร้อย',f'บันทึกแล้ว {len(self.document)} หน้า\n{path}')
        except Exception as error:QMessageBox.warning(self,'บันทึกไม่สำเร็จ',str(error))

    def closeEvent(self,event):
        if self.busy:
            event.ignore()
            if QMessageBox.question(self,'กำลังเพิ่มไฟล์','ยกเลิกการเพิ่มไฟล์และปิดโปรแกรมหรือไม่?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes:
                self.close_after_import=True;self.cancel_import()
            return
        if self.changed and QMessageBox.question(self,'ยังไม่ได้บันทึก','ปิดโดยไม่บันทึกการจัดหน้าหรือไม่?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:
            event.ignore();return
        self.thumb_timer.stop()
        event.accept()


if __name__=='__main__':
    try:
        app=QApplication(sys.argv);app.setStyle('Fusion')
        app.setWindowIcon(QIcon(str(Path(__file__).parent/'assets/app.ico')))
        window=Window();window.show()
        if '--verify-install' in sys.argv:
            import time
            folder=Path(sys.argv[sys.argv.index('--verify-install')+1])
            source=folder/'ทดสอบ input.pdf'
            with pymupdf.open() as doc:
                doc.new_page().insert_text((50,50),'INSTALL VERIFIED');doc.save(source)
            window.begin_import([str(source)])
            deadline=time.monotonic()+40
            def verify():
                if window.busy and time.monotonic()<deadline:
                    QTimer.singleShot(50,verify);return
                try:
                    assert not window.busy and len(window.document)==1
                    assert 'INSTALL VERIFIED' in window.document[0].get_text()
                    window.document.save(folder/'export.pdf')
                    with pymupdf.open(folder/'export.pdf') as doc:assert len(doc)==1
                    (folder/'verified.txt').write_text('ok')
                except Exception:
                    app.exit(1);return
                window.changed=False;window.close();app.quit()
            QTimer.singleShot(50,verify)
            sys.exit(app.exec())
        try:paths=startup_paths(sys.argv[1:])
        except ValueError as error:
            QMessageBox.warning(window,'เปิดไฟล์ไม่ได้',str(error));paths=[]
        if paths:QTimer.singleShot(0,lambda:window.begin_import(paths))
        sys.exit(app.exec())
    except Exception:
        import traceback
        from pathlib import Path
        destination=os.environ.get('WINDOWS_APP_DIAGNOSTICS')
        if destination:
            Path(destination).write_text(traceback.format_exc(),encoding='utf-8')
            sys.exit(1)
        raise
