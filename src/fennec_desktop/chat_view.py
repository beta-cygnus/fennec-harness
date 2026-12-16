"""A continuous, selectable document. Incoming tokens use an independent insertion cursor."""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QTextBlockFormat, QTextCharFormat, QTextCursor, QFont, QTextOption
from PySide6.QtWidgets import QTextEdit, QApplication

def body(m):
    if "text" in m:
        return m["text"]
    return "\n".join(x for x in [m.get("title"),*m.get("paragraphs",[]),
                                  *["•  "+str(s) for s in m.get("bullets",[])],m.get("step_summary")] if x)


class Transcript(QTextEdit):
    retry = Signal()

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setAcceptRichText(False)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setStyleSheet("QTextEdit{background:#212121;border:none;color:#ededed;font-size:16px;selection-background-color:#345e92;selection-color:white}")
        self.document().setDocumentMargin(12)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setCursorWidth(1)
        self.viewport().setCursor(Qt.IBeamCursor)
        self.setUndoRedoEnabled(False)
        self.stick = True
        self.dragging = False
        self.blocks = []
        self.verticalScrollBar().valueChanged.connect(self._position)
        self.verticalScrollBar().rangeChanged.connect(self.follow)

    def _position(self):
        bar=self.verticalScrollBar()
        self.stick=bar.maximum()-bar.value()<10

    def follow(self,*_):
        if self.stick and not self.dragging and not self.textCursor().hasSelection():
            bar=self.verticalScrollBar()
            bar.setValue(bar.maximum())

    def mousePressEvent(self,e):
        self.dragging = e.button()==Qt.LeftButton
        super().mousePressEvent(e)

    def mouseReleaseEvent(self,e):
        super().mouseReleaseEvent(e)
        self.dragging=False

    def contextMenuEvent(self,event):
        menu=self.createStandardContextMenu()
        pos=self.cursorForPosition(event.pos()).position()
        msg=next((m for start,m in reversed(self.blocks) if start<=pos),None)
        if msg:
            menu.addSeparator()
            menu.addAction("Copy message",lambda: QApplication.clipboard().setText(body(msg)))
            if msg.get("step_detail"):
                menu.addAction("Copy command details",lambda: QApplication.clipboard().setText(msg["step_detail"]))
        menu.exec(event.globalPos())
        menu.deleteLater()

    def append_text(self,text):
        if not text:
            return
        selected=self.textCursor()
        anchor,pos=selected.anchor(),selected.position()
        cur=QTextCursor(self.document())
        cur.movePosition(QTextCursor.End)
        cur.insertText(text,self.content_fmt)
        if anchor!=pos and (self.textCursor().position()!=pos or self.textCursor().anchor()!=anchor):
            selected.setPosition(anchor)
            selected.setPosition(pos,QTextCursor.KeepAnchor)
            self.setTextCursor(selected)
        self.follow()

    def begin(self,m):
        cur=QTextCursor(self.document())
        cur.movePosition(QTextCursor.End)
        user=m["role"]=="user"
        fmt=QTextBlockFormat()
        fmt.setTopMargin(20 if self.blocks else 7)
        fmt.setBottomMargin(6)
        label=QTextCharFormat()
        label.setFontWeight(QFont.DemiBold)
        label.setFontPointSize(10)
        label.setForeground(QColor("#b8b8b8" if user else "#e2e2e2"))
        if self.blocks:
            cur.insertBlock(fmt,label)
        else:
            cur.setBlockFormat(fmt)
        self.blocks.append((cur.position(),m))
        cur.insertText("You" if user else "Fennec",label)
        block=QTextBlockFormat()
        block.setLineHeight(135,1)
        block.setBottomMargin(4)
        self.content_fmt=QTextCharFormat()
        self.content_fmt.setForeground(QColor("#f4f4f4" if user else "#e5e5e5"))
        cur.insertBlock(block,self.content_fmt)
        self.append_text(body(m))
        if m.get("footer"):
            self.finish(m["footer"])

    def finish(self,meta):
        cur=QTextCursor(self.document())
        cur.movePosition(QTextCursor.End)
        fmt=QTextCharFormat()
        fmt.setForeground(QColor("#aaa"))
        fmt.setFontPointSize(9)
        cur.insertBlock(QTextBlockFormat(),fmt)
        cur.insertText(meta,fmt)
        self.follow()

    def load(self,messages):
        self.clear()
        self.blocks.clear()
        self.stick=True
        for m in messages:
            self.begin(m)
        QTimer.singleShot(0,self.follow)
