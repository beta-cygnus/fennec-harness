import os,sys,time,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
os.environ["QT_QPA_PLATFORM"]="offscreen"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from fennec_desktop.app import QApplication,FennecMainWindow,STYLE
from fennec_desktop.chat_local import LocalChat,context
from fennec_desktop.cloud_chat import build,unpack
from fennec_desktop.model_prices import Book,google_rates,public_rates,DAY
from fennec_desktop.gemini_chat import chat_models,efforts
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

class Prices(unittest.TestCase):
    def test_price_feeds(self):
        source=b"## Gemini 4 Hydrogen {#gemini-4-hydrogen}\nStandard<table><tr><td>Input price</td><td>$1.50</td></tr><tr><td>Output price</td><td>$7.50</td></tr></table>"
        self.assertEqual(google_rates(source),{"Gemini/gemini-4-hydrogen":[1.5,7.5]})
        item=dict(litellm_provider="azure",input_cost_per_token=.000002,output_cost_per_token=.00001)
        raw=json.dumps({"azure/sol":item,"azure/bad":dict(item,input_cost_per_token=-1)})
        self.assertEqual(public_rates(raw),{"Azure/sol":[2,10]})

    def test_expiry(self):
        self.cache={"Google":{"time":time.time()-DAY*8,"prices":{"Gemini/foo":[1,2]}}}
        self.pending=set()
        self.assertIsNone(Book.lookup(self,"Gemini","foo")[0])
        self.cache["Google"]["time"]=time.time()-DAY*2
        self.assertIn("cached",Book.lookup(self,"Gemini","foo")[1])
        self.assertIsNone(Book.lookup(self,"Azure","foo")[0])

    def test_effort(self):
        msgs=context([],"Hi","Quick","ref")
        def payload(m,e):
            return json.loads(build({"provider":"Gemini"},m,msgs,"Quick",e,[1,2])["body"])
        self.assertEqual(payload("gemini-4-hydrogen","Extra")["generation_config"]["thinking_level"],"xhigh")
        self.assertFalse(payload("gemini-4-neon","Auto")["store"])
        self.assertNotIn("Extra",efforts("gemini-4-carbon"))
        self.assertEqual(payload("gemini-3.8-flash","High")["generationConfig"]["thinkingConfig"]["thinkingLevel"],"HIGH")
        self.assertEqual(payload("gemini-2.5-flash","Low")["generationConfig"]["thinkingConfig"]["thinkingBudget"],256)
        names={k:["generateContent"] for k in ["gemini-4-hydrogen","gemini-3.8-flash-tts","gemini-4-live","gemini-2.5-flash-image"]}
        self.assertEqual(chat_models(names),["gemini-4-hydrogen"])

    def test_interaction(self):
        u=[None,None]
        self.assertEqual(unpack("Gemini",dict(event_type="step.delta",delta=dict(type="text",text="answer")),u),("answer",False))
        self.assertEqual(unpack("Gemini",dict(event_type="interaction.completed",interaction=dict(usage=dict(total_tokens=12,total_input_tokens=5))),u),("",True))
        self.assertEqual(u,[5,7])

    def test_picker(self):
        app=QApplication.instance() or QApplication([])
        app.setStyleSheet(STYLE)
        with tempfile.TemporaryDirectory() as t, patch.object(LocalChat,"discover"):
            w=FennecMainWindow(state_dir=Path(t),skip_initial_async=True)
            try:
                h=w.screens["Home"]
                h.book.refresh=lambda *args:None
                h.discovery.start=lambda *args:None
                h.book.cache={"Google":{"time":time.time(),"prices":{"Gemini/gemini-4-hydrogen":[1.5,7.5]}}}
                ref="c"*32
                w.prefs.set(h.profile_key,{ref:dict(provider="Gemini",label="Test",models={"gemini-4-hydrogen":[],"gemini-3.8-flash":[]},source="vault")})
                w.show()
                h._refresh_sources(ref)
                app.processEvents()
                self.assertEqual(h.effort.count(),5)
                self.assertIn("Google",h.caption.text())
                h.models.showPopup()
                pop=h.models.price_menu
                pop.search.setText("flash")
                self.assertEqual(pop.listing.count(),1)
                QTest.keyClick(pop.search,Qt.Key_Return)
                app.processEvents()
                self.assertEqual(h.current_model(),"gemini-3.8-flash")
                self.assertEqual(h.effort.count(),4)
                self.assertIsNone(h._cloud_plan("Hi"))
            finally:
                w.close()

if __name__=="__main__":
    unittest.main(verbosity=2)
