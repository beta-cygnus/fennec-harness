"""Local paired replay. One asynchronous request at a time, preempted by chat."""
import copy
from PySide6.QtCore import Qt, QObject, Signal, QTimer, QPoint
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QLineEdit, QPlainTextEdit, QCheckBox,
    QTabWidget, QWidget, QListWidget, QMessageBox, QPushButton)
from fennec_harness import personal as p
from .theme import make_label, hint, btn, hrow, SafeComboBox, hr
from .chat_local import LocalChat, context, LEVELS


class Picker(SafeComboBox):
    def menu_detail(self,index):
        if self.accessibleName()=="Answer depth":
            return f"{LEVELS[self.itemText(index)][0]:,} tokens"
        return ""


class Learning(QObject):
    changed=Signal()
    def __init__(self,home):
        super().__init__(home)
        self.home=home
        self.client=LocalChat(self)
        self.client.paired=True
        self.client.delta.connect(self.collect)
        self.client.finished.connect(self.next)
        self.job=None
        self.reset()

    def reset(self):
        self.cancel()
        self.pref="learn1_"+self.home.history_key
        self.state=self.home.ctx.prefs.get(self.pref,p.empty())
        self.status=""

    def save(self, message):
        self.home.ctx.prefs.set(self.pref,self.state)
        self.update(message)

    def update(self,message):
        self.status=message
        self.changed.emit()

    def collect(self,text):
        self.answer+=text

    def cancel(self):
        if self.job is not None:
            self.client.end("Replay stopped. No changes applied.")

    def start(self,model,domain):
        if self.job is not None or self.home._busy or model not in self.home.available:
            self.update("Choose an installed model and wait for chat to finish.")
            return
        self.job=p.steps(copy.deepcopy(self.state),model,domain)
        self.answer=None
        self.model=model
        self.next("","")

    def next(self,error,meta):
        if self.job is None:
            return
        if error or "Length limit" in meta:
            self.job=None
            self.update(error or "Answer exceeded the replay limit. Trial discarded.")
            return
        try:
            label,prompt,instr=self.job.send(self.answer)
        except StopIteration as done:
            self.job=None
            t=done.value
            self.state["trials"].append(t)
            self.save(f'{t["status"]}   ·   {t["before"]}/{t["n"]} → {t["after"]}/{t["n"]} checks passed')
            self.home.ctx.toast(self.status)
            return
        except ValueError as exc:
            self.job=None
            self.update(str(exc))
            return
        history=context([],prompt,"Standard")
        history[0]["content"]+="\n"+instr
        self.answer=""
        self.update(label)
        self.client.start(self.model,history,"Standard",False)


class Lab(QDialog):
    def __init__(self,home,feedback=False):
        super().__init__(home)
        self.setWindowTitle("Fennec  ·  Learning")
        self.resize(758,650)
        self.setMinimumWidth(580)
        self.setStyleSheet("QDialog{background:#212121} QListWidget{background:#202020;border:1px solid #393939;border-radius:21px} QListWidget::item{padding:9px;border-radius:16px} QListWidget::item:selected{background:#374843;color:white}")
        self.h=home
        self.engine=home.learning
        self.s=self.engine.state
        self.model=home.current_model()
        self.domain=home.domain.currentText()
        outer=QVBoxLayout(self)
        outer.setContentsMargins(24,20,24,20)
        outer.setSpacing(13)
        outer.addLayout(hrow(make_label("Learning",24,"#fafafa",600),1,make_label(self.domain+"   /   "+self.model,13,"#9cdac8")))
        outer.addWidget(hint("Local experiment   ·   Only checks you save are replayed. New instructions require your approval."))
        tabs=self.tabs=QTabWidget()
        outer.addWidget(tabs,1)
        def tab(title):
            page=QWidget()
            tabs.addTab(page,title)
            ly=QVBoxLayout(page)
            ly.setSpacing(10)
            return ly
        ly=tab("Checks")
        ly.addWidget(make_label("What should a good answer do?",16,"#eee",600))
        self.prompt=QPlainTextEdit()
        self.prompt.setPlaceholderText("Enter a standalone task. Replays have no chat history or tools.")
        self.prompt.setMaximumHeight(82)
        if feedback:
            self.prompt.setPlainText(home._session_messages[-2]["text"])
        ly.addWidget(self.prompt)
        self.check=Picker()
        self.check.addItems(p.CHECKS)
        self.target=QLineEdit()
        self.target.setPlaceholderText("Expected text")
        self.check.currentTextChanged.connect(lambda v:self.target.setEnabled(v!="Valid JSON"))
        self.add=btn("Save check",self.add_case,"primary")
        ly.addLayout(hrow(self.check,self.target,self.add))
        self.cases=QListWidget()
        ly.addWidget(self.cases,1)
        self.remove=btn("Remove",self.delete)
        self.auto=QCheckBox("Test after saving a new check")
        self.auto.setChecked(self.s["auto"])
        self.auto.toggled.connect(self.toggle)
        self.run=btn("Compare",self.compare,"primary")
        self.advisor=QCheckBox("Model proposes edits")
        self.advisor.setToolTip("One extra local call with failure categories and up to 20 past trial summaries. Only predefined rules can be proposed.")
        self.advisor.setChecked(self.s.get("advisor",False))
        self.advisor.toggled.connect(self.advice)
        ly.addLayout(hrow(self.auto,self.advisor,1,self.remove,self.run))
        ly.addWidget(hint("Compares up to six recent checks twice on this PC at Standard length. Saved prompts and targets are stored locally without encryption, even with Save chats off."))
        ly=tab("Review")
        self.summary=make_label("",15,"#eee",600,True)
        ly.addWidget(self.summary)
        self.trials=QListWidget()
        self.trials.currentRowChanged.connect(self.inspect)
        ly.addWidget(self.trials,1)
        self.info=make_label("",13,"#ccc",400,True)
        ly.addWidget(self.info)
        self.undo=btn("Undo last change",self.rollback)
        self.apply_button=btn("Apply to this model",self.apply,"primary")
        ly.addLayout(hrow(self.undo,1,self.apply_button))
        ly.addWidget(hint("Only gains with zero lost checks qualify. Results are development evidence, not independent validation. A different model must pass its own comparison."))
        ly=tab("Instructions")
        ly.addWidget(make_label("Preferences across models",15,"#eee",600))
        self.personal=QLineEdit(self.s["personal"])
        self.personal.setMaxLength(600)
        self.personal.setPlaceholderText("Optional, e.g. use metric units. Do not enter secrets.")
        ly.addWidget(self.personal)
        ly.addLayout(hrow(make_label("Shared procedures",14),1,make_label("All tasks       "+self.domain,13,"#a8dacc")))
        self.choices={}
        for r,instr in p.RULES.items():
            a,b=QCheckBox(),QCheckBox()
            a.setChecked(r in self.s["shared"])
            b.setChecked(r in self.s["domains"].get(self.domain,[]))
            self.choices[r]=(a,b)
            row=hrow(make_label(instr,13,"#ddd",400,True),a,b,gap=22)
            row.setStretch(0,1)
            a.setFixedWidth(48)
            b.setFixedWidth(42)
            ly.addLayout(row)
        ly.addStretch()
        ly.addWidget(hint("Manual choices apply to new local messages. Model-specific changes are managed in Review. Preferences are stored in this project’s local UI database."))
        self.persist=btn("Save instructions",self.preferences,"primary")
        ly.addLayout(hrow(btn("Clear learning data",self.clear),1,self.persist))
        self.note=make_label("",13,"#a1dbc8",400,True)
        foot=hrow(self.note,btn("Close",self.accept_dialog))
        foot.setStretch(0,1)
        outer.addLayout(foot)
        self.engine.changed.connect(self.refresh)
        self.refresh()

    def accept_dialog(self):
        self.done(1)

    def refresh(self):
        busy=self.engine.job is not None
        for w in (self.add,self.remove,self.persist,self.undo,self.auto,self.advisor):
            w.setEnabled(not busy)
        self.run.setText("Stop" if busy else "Compare")
        self.note.setText(self.engine.status or "Save two checks for the same task type to start.")
        self.items=[c for c in self.s["cases"] if c["domain"]==self.domain][::-1]
        self.cases.clear()
        for c in self.items:
            self.cases.addItem(c["check"]+"    ·    "+c["prompt"].replace("\n"," ")[:64])
            self.cases.item(self.cases.count()-1).setToolTip(c["prompt"]+"\n"+c["target"])
        self.cases.setCurrentRow(0)
        self.records=[t for t in self.s["trials"][::-1] if t["domain"]==self.domain]
        self.trials.clear()
        for t in self.records:
            self.trials.addItem(f'{t["status"]}    ·    {t["model"]}    ·    {t["edit"]}    ·    {t["before"]}/{t["n"]} → {t["after"]}/{t["n"]}')
        self.trials.setCurrentRow(0)
        self.inspect(self.trials.currentRow())
        active=p.active(self.s,self.model,self.domain)
        self.summary.setText("Active instructions    /    "+(", ".join(p.rules(self.s,self.domain,active)) or "Default"))

    def inspect(self,i):
        t=self.records[i] if i>=0 else None
        self.apply_button.setEnabled(bool(t and t["status"]=="Review" and t["model"]==self.model and
            t["parent"]==p.fingerprint(self.s,self.model,self.domain) and self.engine.job is None))
        self.info.setText((t["reason"]+"   ·   "+", ".join(t["diagnosis"])+"\n"+p.RULES[t["edit"].lstrip("-")]+
            f'\nPredicted fixes {len(t["predicted"])}    ·    Actual fixes {len(t["fixed"])}    ·    Regressions {len(t["lost"])}') if t else "Run a comparison to see proposed changes here.")

    def advice(self,v):
        self.s["advisor"]=v
        self.engine.save("Local model proposals "+("on" if v else "off"))

    def toggle(self,v):
        self.s["auto"]=v
        self.engine.save("Automatic comparison "+("on" if v else "off"))

    def add_case(self):
        try:
            p.add_case(self.s,self.domain,self.model,self.prompt.toPlainText(),self.check.currentText(),self.target.text())
        except ValueError as exc:
            self.note.setText(str(exc))
            return
        self.prompt.clear()
        self.target.clear()
        self.engine.save("Check saved on this PC.")
        if self.s["auto"] and len(self.items)>=2:
            self.compare()

    def compare(self):
        if self.engine.job is not None:
            self.engine.cancel()
        else:
            self.engine.start(self.model,self.domain)

    def delete(self):
        i=self.cases.currentRow()
        if i>=0:
            self.s["cases"].remove(self.items[i])
            self.engine.save("Check removed.")

    def preferences(self):
        self.s["personal"]=self.personal.text()
        self.s["shared"]=[r for r,(a,b) in self.choices.items() if a.isChecked()]
        self.s["domains"][self.domain]=[r for r,(a,b) in self.choices.items() if b.isChecked()]
        self.engine.save("Instructions saved.")

    def apply(self):
        try:
            p.apply(self.s,self.records[self.trials.currentRow()])
            self.engine.save("Applied to future messages for this model and task type.")
        except ValueError as e:
            self.note.setText(str(e))

    def rollback(self):
        try:
            p.rollback(self.s,self.model,self.domain)
            self.engine.save("Previous configuration restored.")
        except ValueError as e:
            self.note.setText(str(e))

    def clear(self):
        if QMessageBox.question(self,"Clear learning data","Remove all checks, trials, preferences and overrides for this project?")==QMessageBox.Yes:
            self.engine.cancel()
            self.engine.state=p.empty()
            self.engine.save("Learning data cleared.")
            self.reject()
