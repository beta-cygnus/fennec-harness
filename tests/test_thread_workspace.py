"""Offline UI smoke tests. Run with the desktop Python interpreter."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from fennec_desktop.app import FennecMainWindow, STYLE, _CommandPaletteDialog, ensure_windows_fonts_loaded


class ThreadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        ensure_windows_fonts_loaded()
        cls.app.setStyleSheet(STYLE)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.win = FennecMainWindow(state_dir=Path(tmp.name), skip_initial_async=True)
        self.addCleanup(self.win.close)
        self.addCleanup(self.win.shutdown_clean)
        self.home = self.win.screens["Home"]
        self.win.setAttribute(Qt.WA_DontShowOnScreen, True)
        self.win.show()
        self.app.processEvents()

    def test_workspace_menu(self):
        w = self.win
        with patch.object(w.screens["Pipeline"], "refresh"), patch.object(self.home, "refresh"):
            for index, mode in ((1, "lab"), (0, "fennec")):
                w.mode_dropdown_btn.click()
                actions = w.workspace_menu.actions()
                self.assertEqual([a.text() for a in actions], ["Fennec", "Harness Lab", "Local Tools"])
                actions[index].trigger()
                w.workspace_menu.close()
                self.app.processEvents()
                self.assertEqual(w.sidebar_mode, mode)
                self.assertEqual(w.nav_stack.currentIndex(), index)
                self.assertEqual(w.active_screen, "Pipeline" if index else "Home")

    def test_compact_and_wide(self):
        w = self.win
        for width, height in ((980,640),(1300,820)):
            w.resize(width,height)
            self.app.processEvents()
            self.assertFalse(w._right_panel.isVisible())
            self.assertTrue(self.home.welcome.isVisible())
            w.panel_button.click()
            self.assertTrue(w._right_panel.isVisible())
            self.assertEqual(w.sidebar.isVisible(),width>1140)
            w.panel_button.click()
            if w.sidebar.isHidden():
                w.toggle_sidebar()
            w.navigate("Pipeline", refresh=False)
            self.app.processEvents()
            b = w.screens["Pipeline"].kill_btn
            self.assertEqual(b.visibleRegion().boundingRect().width(), b.width())
            w.navigate("Home",refresh=False)

    def test_thread_drafts_and_search(self):
        h = self.home
        h.insert_command("/help")
        QTest.keyClick(h._composer_input, Qt.Key_Return)
        self.assertEqual(len(h.threads[0]), 2)
        self.assertFalse(h.welcome.isVisible())
        h.insert_command("unfinished")
        self.win.new_thread()
        h.insert_command("second")
        QTest.keyClick(h._composer_input, Qt.Key_Return, Qt.ShiftModifier)
        self.assertEqual(h._composer_input.toPlainText(), "second\n")
        palette = _CommandPaletteDialog(self.win)
        palette._search.setText("/help")
        self.win.open_thread(h.threads[0])
        self.assertEqual(h._composer_input.toPlainText(), "unfinished")
        self.win.new_thread()
        self.assertEqual(h._composer_input.toPlainText(), "second\n")

    def test_late_response_stays_in_its_thread(self):
        h = self.home
        with patch.object(self.win.runner, "submit") as send:
            h.insert_command("/status")
            h._on_composer_send()
            self.win.new_thread()
            send.call_args.args[1]({"connected": True})
            self.assertEqual(h._session_messages, [])
            self.assertEqual(h.threads[0][-1]["title"], "Quick status check")
            self.assertFalse(h._busy)
            h.insert_command("/budget")
            h._on_composer_send()
            self.win.root_generation += 1
            h.reset_project()
            send.call_args.args[2]("old project")
            self.assertFalse(h.threads)
            self.assertFalse(h._busy)


if __name__ == "__main__":
    unittest.main(verbosity=2)
