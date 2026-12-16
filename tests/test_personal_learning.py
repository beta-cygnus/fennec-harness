import sys,os,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from fennec_harness import personal as p


class Paired(unittest.TestCase):
    def setUp(self):
        self.s=p.empty()
        for prompt in ("A","B"):
            p.add_case(self.s,"Coding","one",prompt,"Exact answer","secret")
    def evaluate(self,model="one"):
        def generate(prompt,inst):
            self.assertNotIn("secret",prompt+inst)
            return "secret" if inst or prompt=="B" else "bad"
        trial=p.evaluate(self.s,model,"Coding",generate)
        self.s["trials"].append(trial)
        return trial

    def test_scope_and_transfer(self):
        t=self.evaluate()
        p.apply(self.s,t)
        self.assertEqual(p.active(self.s,"one","Coding"),["format"])
        self.assertFalse(p.active(self.s,"one","General"))
        self.assertFalse(p.active(self.s,"two","Coding"))
        t2=self.evaluate("two")
        self.assertIn("Transfer",t2["reason"])
        p.rollback(self.s,"one","Coding")
        self.assertFalse(p.active(self.s,"one","Coding"))
    def test_stale(self):
        t=self.evaluate()
        self.s["personal"]="changed"
        with self.assertRaises(ValueError):
            p.apply(self.s,t)
    def test_advisor_is_bounded(self):
        self.s["advisor"]=True
        for response,expected in [('{"edit":"brief","fixes":[0]}',"brief"),
                                  ('{"edit":"execute","fixes":[0]}',"format")]:
            def generate(prompt,instr):
                self.assertNotIn("secret",prompt+instr)
                if "Select one edit" in instr:
                    return response
                return "secret" if instr else "bad"
            trial=p.evaluate(self.s,"one","Coding",generate)
            self.assertEqual(trial["edit"],expected)
            self.assertEqual(len(trial["predicted"]),1 if expected=="brief" else 2)
    def test_regression(self):
        t=p.evaluate(self.s,"one","Coding",lambda q,i:"secret" if bool(i)==(q=="B") else "bad")
        self.assertTrue(t["lost"])
        with self.assertRaises(ValueError):
            p.apply(self.s,t)
    def test_checks(self):
        for check,target,yes,no in (("Valid JSON","","{}","NaN"),("Contains","Cat","CAT","dog"),("Excludes","Cat","dog","CAT")):
            c=dict(check=check,target=target)
            self.assertTrue(p.passes(c,yes))
            self.assertFalse(p.passes(c,no))


class Desktop(unittest.TestCase):
    def test_replay_accept_restart_undo(self):
        os.environ["QT_QPA_PLATFORM"]="offscreen"
        from fennec_desktop.app import QApplication,FennecMainWindow
        from fennec_desktop.learning import Lab,LocalChat
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as d,patch.object(LocalChat,"discover"):
            w=FennecMainWindow(state_dir=Path(d),skip_initial_async=True)
            try:
                h=w.screens["Home"]
                h._models(["llama3.1:8b"])
                lab=Lab(h)
                for q in ("test","another"):
                    lab.prompt.setPlainText(q)
                    lab.target.setText("ok")
                    lab.add_case()
                client=h.learning.client
                def reply(m,history,l,t):
                    self.assertNotIn("ok",history[-1]["content"])
                    client.delta.emit("ok" if p.RULES["format"] in history[0]["content"] else "miss")
                    client.finished.emit("","")
                client.start=reply
                lab.compare()
                self.assertTrue(lab.apply_button.isEnabled())
                lab.apply_button.click()
                h.learning.reset()
                seen=[]
                h.transport.start=lambda m,hist,l,t:seen.append(hist[0]["content"])
                h.insert_command("Hello")
                h._on_composer_send()
                self.assertIn(p.RULES["format"],seen[0])
                h._complete("Stopped","")
                lab.close()
                lab=Lab(h)
                lab.undo.click()
                self.assertFalse(p.active(h.learning.state,h.current_model(),"General"))
                lab.close()
                b=w.screens["Builder"]
                b.track_combo.setCurrentText("TextClsHarness")
                b.provider_combo.setCurrentText("azure_openai")
                b.sim_strategy.setCurrentIndex(3)
                b.selector.setChecked(True)
                b.source_policy.setCurrentIndex(1)
                spec=b.current_spec()
                self.assertEqual(spec["sim_strategy"],"hybrid")
                self.assertTrue(spec["llm_selector"])
                b._reset_defaults()
                self.assertFalse(b.current_spec()["sim_strategy"])
            finally:
                w.close()
if __name__=="__main__":
    unittest.main(verbosity=2)
