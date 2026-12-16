import json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from fennec_desktop.app import QApplication,FennecMainWindow,STYLE
from fennec_desktop.accounts import Accounts,profiles
from fennec_desktop.chat_local import context,LocalChat
from fennec_desktop.cloud_chat import build,unpack
from PySide6.QtWidgets import QMessageBox

class Sources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(STYLE)

    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        with patch.object(LocalChat,"discover"):
            self.w=FennecMainWindow(fennec_root=Path.cwd(),state_dir=Path(t.name),skip_initial_async=True)
        self.addCleanup(self.w.close)
        self.h=self.w.screens["Home"]
        self.h.book.refresh=lambda *args:None
        self.h.book.lookup=lambda provider,model:([1,2],"Fixture")
        self.h._models(["llama3.1:8b"])
        self.h.accounts["test"]=dict(provider="OpenAI",label="test",source="vault",models={"model1":[1,2],"model2":[2,4]})
        self.h.source.addItem("OpenAI · test","test")
        self.h.source.setCurrentIndex(self.h.source.findData("test"))
        self.h._select_source()

    def test_local_catalog_race(self):
        h=self.h
        h._models(["different"])
        self.assertEqual(h.current_model(),"model1")
        h.models.setCurrentIndex(1)
        h._remember_model()
        h.source.setCurrentIndex(0)
        h._select_source()
        self.assertEqual(h.current_model(),"different")
        h.source.setCurrentIndex(h.source.findData("test"))
        h._select_source()
        self.assertEqual(h.current_model(),"model2")

    def test_no_dispatch_without_price(self):
        self.h.book.lookup=lambda *_:(None,"Unavailable")
        self.h.insert_command("hello")
        with patch.object(QMessageBox,"question",return_value=QMessageBox.No),patch.object(self.h.cloud,"start") as start:
            self.h._on_composer_send()
            start.assert_not_called()
        self.assertEqual(self.h._composer_input.toPlainText(),"hello")
        self.assertFalse(self.h._busy)

    def test_direct_send_and_retry(self):
        h=self.h
        with patch.object(QMessageBox,"question",side_effect=AssertionError("Unexpected approval")),patch.object(h.cloud,"start") as start:
            for i in range(2):
                h.insert_command("hello")
                h._on_composer_send()
                self.assertEqual(start.call_count,i+1)
                self.assertGreater(start.call_args.args[-1]["cap"],0)
                h.cloud.delta.emit("hello")
                h.cloud.finished.emit("","done")
            h._retry()
            self.assertEqual(start.call_count,3)
            h.cloud.finished.emit("","done")

    def test_experiment_still_requests_approval(self):
        builder=self.w.screens["Builder"]
        builder.provider_combo.setCurrentText("azure_openai")
        builder._approved_preview_spec=builder.current_spec()
        builder._last_preview={"valid":True,"metered":True,"estimated_cost_usd":0.1}
        with patch.object(QMessageBox,"question",return_value=QMessageBox.No) as ask,patch.object(self.w.runner,"submit") as submit:
            builder._launch()
            ask.assert_called_once()
            submit.assert_not_called()

    def test_scope(self):
        h=self.h
        h.insert_command("cloud test")
        with patch.object(QMessageBox,"question",return_value=QMessageBox.Yes),patch.object(h.cloud,"start") as start:
            h._on_composer_send()
            self.assertEqual(start.call_args.args[1],"test")
        h.cloud.delta.emit("private answer")
        h.cloud.finished.emit("","done")
        self.assertNotIn("private answer",str(context(h._session_messages,"hi","Quick")))
        self.assertNotIn("private answer",str(context(h._session_messages,"hi","Quick","different")))
        self.assertIn("private answer",str(context(h._session_messages,"hi","Quick","test")))
        self.assertFalse(h._busy)

    def test_vault_reference(self):
        d=Accounts(self.h)
        d.existing.setCurrentIndex(0)
        d.provider.setCurrentText("Gemini")
        d.model.setText("demo")
        d.label.setText("Work")
        d.key.setText("dummy-value-example")
        self.assertFalse(hasattr(d,"rates"))
        with patch("fennec_desktop.accounts.vault") as vault:
            d.save()
            vault.assert_called_once()
        self.assertNotIn("dummy-value-example",json.dumps(self.h.saved))
        self.assertEqual(self.h.saved[d.chosen]["provider"],"Gemini")
        d.close()

    def test_request_boundaries(self):
        for provider,host in (("Azure","demo.openai.azure.com"),("OpenAI","api.openai.com"),
                              ("Claude","api.anthropic.com"),("Gemini","generativelanguage.googleapis.com")):
            a=dict(provider=provider,url="https://demo.openai.azure.com/openai/v1",models={"example":[1,2]})
            plan=build(a,"example",context([],"hello","Quick","key"),"Quick")
            self.assertTrue(plan["url"].startswith("https://"+host+"/"))
            self.assertGreater(plan["cap"],0)
            self.assertIn(b"hello",plan["body"])
        with self.assertRaises(ValueError):
            build(dict(a,provider="Azure",url="https://fake.example.com"),"example",context([],"hello","Quick"),"Quick")

    def test_streams(self):
        for provider,response in [
            ("Gemini",dict(candidates=[dict(content=dict(parts=[dict(text="hidden",thought=True),dict(text="yes")]),finishReason="STOP")],usageMetadata=dict(promptTokenCount=2,totalTokenCount=5))),
            ("Claude",dict(type="message_stop",delta=dict(text="yes"),usage=dict(input_tokens=2,output_tokens=3))),
            ("OpenAI",dict(choices=[dict(delta=dict(content="yes"),finish_reason="stop")],usage=dict(prompt_tokens=2,completion_tokens=3)))]:
            usage=[None,None]
            self.assertEqual(unpack(provider,response,usage),("yes",True))
            self.assertEqual(usage,[2,3])

if __name__=="__main__":
    unittest.main(verbosity=2)
