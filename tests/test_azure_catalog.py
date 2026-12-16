import os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from fennec_desktop.app import QApplication,FennecMainWindow,STYLE
from fennec_desktop.chat_local import LocalChat
from fennec_desktop.azure_catalog import AzureCatalog,Connect
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(STYLE)

    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        with patch.object(LocalChat,"discover"):
            w=FennecMainWindow(state_dir=Path(t.name),skip_initial_async=True)
        self.addCleanup(w.close)
        self.h=h=w.screens["Home"]
        h.saved={"a"*32:dict(label="Test",provider="Azure",url="https://example.openai.azure.com/openai/v1",source="vault",models={"first":[1,2],"second":[2,4]})}
        h.ctx.prefs.set(h.profile_key,h.saved)
        h._refresh_sources("a"*32)
        self.d=d=AzureCatalog(h,False)
        self.addCleanup(d.close)
        d.show()
        d.load([{"id":"gpt-test","capabilities":{"chat_completion":True}},{"id":"gpt-test"},{"id":"gpt-test","capabilities":{"chat_completion":True}},{"id":"gpt-image-1"}],"Mock")
        self.app.processEvents()

    def test_search_and_filter(self):
        d=self.d
        self.assertEqual(d.model.rowCount(),4)
        d.search.setText("OpenAI TEST")
        self.assertEqual(d.model.rowCount(),1)
        d.filter_by("Configured")
        self.assertEqual(d.model.rowCount(),0)
        d.search.clear()
        self.assertEqual(d.model.rowCount(),2)
        d.filter_by("Visual")
        self.assertEqual(d.model.rowCount(),1)

    def test_card_click_and_restore(self):
        d=self.d
        self.assertTrue(self.h.models.isHidden())
        self.assertFalse(self.h.catalog_button.isHidden())
        i=d.model.index(1)
        QTest.mouseClick(d.grid.viewport(),Qt.LeftButton,pos=d.grid.visualRect(i).center())
        self.assertEqual(self.h.current_model(),"second")
        self.h._refresh_sources()
        self.assertTrue(self.h.catalog_button.isHidden())
        self.assertFalse(self.h.models.isHidden())
        self.h._refresh_sources("a"*32)
        self.assertEqual(self.h.current_model(),"second")

    def test_connect(self):
        d=self.d
        d.search.setText("gpt-test")
        def setup(dialog):
            dialog.dep.setText("my-deployment")
            self.assertFalse(hasattr(dialog,"rates"))
            dialog.save()
            return dialog.result()
        with patch.object(Connect,"exec",setup):
            d.pick(d.model.index(0))
        self.assertEqual(self.h.current_model(),"my-deployment")
        self.assertEqual(self.h.accounts["a"*32]["bindings"]["my-deployment"],"gpt-test")

    def test_invalid_host(self):
        self.d.account["url"]="https://wrong.example.com"
        with patch("fennec_desktop.azure_catalog.secret") as mock:
            self.d.fetch()
            mock.assert_not_called()
        self.assertIsNone(self.d.reply)

    def test_layout(self):
        d=self.d
        for width,cols in [(740,2),(1260,4)]:
            d.resize(width,700)
            QTest.qWait(80)
            self.assertEqual(len({d.grid.visualRect(d.model.index(i)).x() for i in range(4)}),cols)

if __name__=="__main__":
    unittest.main(verbosity=2)
