"""Offline chat interaction checks with a simulated streaming model."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication
from fennec_desktop.app import FennecMainWindow,ensure_windows_fonts_loaded,STYLE
from fennec_desktop.chat_local import LocalChat,local,run_tool,context


class ChatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        ensure_windows_fonts_loaded()
        cls.app.setStyleSheet(STYLE)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        mocks=patch.object(LocalChat,"discover")
        mocks.start()
        self.addCleanup(mocks.stop)
        self.w=FennecMainWindow(state_dir=Path(tmp.name),skip_initial_async=True)
        self.addCleanup(self.w.close)
        self.w.resize(980,640)
        self.w.show()
        self.h=self.w.screens['Home']
        self.v=self.h._scroll
        self.app.processEvents()
        self.h._models(["llama3.1:8b"])
        self.h.transport.start=lambda *args:setattr(self,"args",args)

    def send(self,s):
        self.h.insert_command(s)
        QTest.keyClick(self.h._composer_input,Qt.Key_Return)
        self.app.processEvents()

    def reply(self,s):
        self.h._receive(s)
        self.h._complete("","done")
        self.app.processEvents()

    def test_selection_drag_copy_paste_during_generation(self):
        self.send("helo")
        self.h._receive("Hello wonderful world")
        self.h._flush()
        self.app.processEvents()
        cursor=self.v.document().find("wonderful")
        end=self.v.cursorRect(cursor).center()
        cursor.setPosition(cursor.selectionStart())
        start=self.v.cursorRect(cursor).center()
        QTest.mousePress(self.v.viewport(),Qt.LeftButton,Qt.NoModifier,start)
        QTest.mouseMove(self.v.viewport(),end,25)
        QTest.mouseRelease(self.v.viewport(),Qt.LeftButton,Qt.NoModifier,end)
        self.assertEqual(self.v.textCursor().selectedText(),"wonderful")
        self.h._render_data({"health":{"connected":True},"runs":[]})
        self.reply("! Continuing to write.")
        self.assertEqual(self.v.textCursor().selectedText(),"wonderful")
        QTest.keyClick(self.v,Qt.Key_C,Qt.ControlModifier)
        self.assertEqual(self.app.clipboard().text(),"wonderful")
        QTest.keyClick(self.h._composer_input,Qt.Key_V,Qt.ControlModifier)
        self.assertEqual(self.h._composer_input.toPlainText(),"wonderful")
        QTest.keyClick(self.v,Qt.Key_A,Qt.ControlModifier)
        self.assertIn("helo",self.v.textCursor().selectedText())

    def test_sticky_scroll(self):
        self.send("Write")
        self.h._receive("text\n"*150)
        self.h._flush()
        self.app.processEvents()
        bar=self.v.verticalScrollBar()
        self.assertGreater(bar.maximum(),100)
        self.assertEqual(bar.value(),bar.maximum())
        bar.setValue(35)
        self.reply("more\n"*35)
        self.assertEqual(bar.value(),35)

    def test_history_separates_commands(self):
        self.h.remember.setChecked(True)
        self.send("hello")
        self.reply("Good day")
        self.send("/help")
        self.send("hi")
        self.assertEqual([m["content"] for m in self.args[1][1:]],["hello","Good day","hi"])
        self.reply("hello again")
        self.h.reset_project()
        self.assertEqual(len(self.h.threads[0]),4)
        self.h.remember.setChecked(False)
        self.h.reset_project()
        self.assertEqual(self.h.threads,[])

    def test_partial_stop_and_retry(self):
        self.send("count")
        self.h._receive("one")
        self.h._send_btn.click()
        self.assertFalse(self.h._busy)
        self.assertNotIn("chat",self.h.threads[0][-1])
        self.h.retry_button.click()
        self.assertEqual(len(self.args[1]),2)
        self.reply("one two three")

    def test_tool_and_model_bounds(self):
        self.assertFalse(local("test-cloud:latest",{}))
        self.assertFalse(local("alias",{"remote_host":"remote"}))
        self.assertEqual(run_tool({"function":{"name":"calculate","arguments":{"operation":"multiply","a":317,"b":29}}})[1],"9193.0")
        with self.assertRaises(ValueError):
            run_tool({"function":{"name":"shell"}})

    def test_late_answer_and_draft(self):
        self.send("first")
        self.w.new_thread()
        self.h.insert_command("unsent")
        self.reply("late text")
        self.assertFalse(self.h._session_messages)
        self.w.open_thread(self.h.threads[0])
        self.assertIn("late text",self.v.toPlainText())
        self.w.new_thread()
        self.assertEqual(self.h._composer_input.toPlainText(),"unsent")

if __name__=="__main__":
    unittest.main(verbosity=2)
