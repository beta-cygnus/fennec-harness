import os,sys,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from PySide6.QtCore import Qt,QPoint
from PySide6.QtTest import QTest
from fennec_desktop.app import QApplication,FennecMainWindow,STYLE
from fennec_desktop.chat_local import LocalChat


class Controls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(STYLE)

    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        with patch.object(LocalChat,'discover'):
            self.w=FennecMainWindow(state_dir=Path(t.name),skip_initial_async=True)
        self.addCleanup(self.w.close)
        self.w.resize(1024,680)
        self.w.show()
        self.app.processEvents()
        self.h=self.w.screens['Home']

    def test_mouse_keyboard_and_corners(self):
        c=self.h.level
        QTest.mouseClick(c,Qt.LeftButton)
        m=c.popup_menu
        self.assertTrue(m.isVisible())
        self.assertEqual(m.actions()[1].property("detail"),"1,024 tokens")
        self.assertEqual(m.grab().toImage().pixelColor(0,0).alpha(),0)
        QTest.mouseClick(m,Qt.LeftButton,Qt.NoModifier,m.actionGeometry(m.actions()[2]).center())
        self.assertEqual(c.currentText(),"Thorough")
        self.assertIsNone(c.popup_menu)
        QTest.mouseClick(c,Qt.LeftButton)
        QTest.keyClick(c.popup_menu,Qt.Key_Escape)
        self.assertIsNone(c.popup_menu)
        self.assertEqual(c.currentText(),"Thorough")
        QTest.keyClick(c,Qt.Key_Down,Qt.AltModifier)
        m=c.popup_menu
        QTest.keyClick(m,Qt.Key_Home)
        QTest.keyClick(m,Qt.Key_Return)
        self.assertEqual(c.currentText(),"Quick")

    def test_data_and_editable(self):
        c=self.h.models
        self.h._models(["tiny:latest","llama3.1:8b"])
        c.showPopup()
        c.popup_menu.actions()[1].trigger()
        self.assertEqual(c.currentData(),"tiny:latest")
        self.assertEqual(self.w.prefs.get("chat_model"),"tiny:latest")
        c.hidePopup()
        b=self.w.screens["Builder"]
        b.model_combo.setEditText("custom")
        self.assertEqual(b.model_combo.currentText(),"custom")
        b.provider_combo.showPopup()
        self.assertEqual(len(b.provider_combo.popup_menu.actions()),2)
        b.provider_combo.hidePopup()

if __name__=="__main__":
    unittest.main(verbosity=2)
