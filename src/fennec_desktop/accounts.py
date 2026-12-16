"""Project account references. Secrets never go into preferences or message transcripts."""
import ctypes as ct
from ctypes import wintypes as w
import os
import re
import uuid
from pathlib import Path

from PySide6.QtWidgets import QDialog,QVBoxLayout,QLineEdit,QMessageBox,QFormLayout
from .learning import Picker
from .theme import btn,hrow,hint,make_label,SafeDoubleSpinBox

VARIABLES={"Azure":"AZURE_OPENAI_API_KEY","OpenAI":"OPENAI_API_KEY",
           "Gemini":"GEMINI_API_KEY","Claude":"ANTHROPIC_API_KEY"}
AZURE={"gpt-6.2-astra":[8,40],"gpt-6.2-sol":[10,40],"gpt-5.4-mini":[.85,5]}
HOSTS={"OpenAI":"api.openai.com","Gemini":"generativelanguage.googleapis.com","Claude":"api.anthropic.com"}
MODEL=r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}"
ENDPOINT=r"https://[a-zA-Z0-9-]+\.openai\.azure\.com/openai/v1"

class Credential(ct.Structure):
    _fields_=[("flags",w.DWORD),("type",w.DWORD),("target",w.LPWSTR),("comment",w.LPWSTR),
              ("time",w.FILETIME),("size",w.DWORD),("blob",ct.c_void_p),("persist",w.DWORD),
              ("count",w.DWORD),("attrs",ct.c_void_p),("alias",w.LPWSTR),("user",w.LPWSTR)]


def vault(ref, value=None, remove=False):
    if not re.fullmatch("[a-f0-9]{32}",ref):
        raise ValueError("Invalid key reference")
    api=ct.WinDLL("advapi32",use_last_error=True)
    target="Fennec/Chat/"+ref
    if remove:
        if not api.CredDeleteW(ct.c_wchar_p(target),1,0) and ct.get_last_error()!=1168:
            raise OSError("Credential could not be removed")
    elif value is not None:
        buf=ct.create_string_buffer(value.encode())
        try:
            cred=Credential(type=1,target=target,size=len(buf)-1,blob=ct.addressof(buf),persist=2,user="Fennec")
            if not api.CredWriteW(ct.byref(cred),0):
                raise OSError("Credential could not be stored")
        finally:
            ct.memset(buf,0,len(buf))
    else:
        ptr=ct.POINTER(Credential)()
        if not api.CredReadW(ct.c_wchar_p(target),1,0,ct.byref(ptr)):
            raise ValueError("Key unavailable in Windows Credential Manager")
        try:
            return ct.string_at(ptr.contents.blob,ptr.contents.size).decode()
        finally:
            api.CredFree(ptr)


def setting(root,name,source):
    if source=="env":
        return os.getenv(name,"").strip()
    if root and (Path(root)/".env").is_file():
        for line in (Path(root)/".env").read_text(encoding="utf-8-sig").splitlines():
            k,_,v=line.strip().removeprefix("export ").partition("=")
            if k.strip()==name:
                return v.strip().strip("'\"")
    return ""


def profiles(root,saved):
    entries={}
    for provider,var in VARIABLES.items():
        for src,label in (("file","project"),("env","environment")):
            if not setting(root,var,src):
                continue
            url=setting(root,"AZURE_OPENAI_ENDPOINT",src).rstrip("/") if provider=="Azure" else ""
            entries[src+provider]=dict(provider=provider,label=label,source=src,url=url,
                                        models=AZURE.copy() if provider=="Azure" else {})
    for ref,entry in saved.items():
        if entry.get("source")=="vault":
            entries[ref]=entry
        elif ref in entries and entries[ref]["url"]==entry.get("url"):
            entries[ref]["models"].update(entry["models"])
            entries[ref]["bindings"]=entry.get("bindings",{})
    return entries


def secret(root,ref,account):
    if account["source"]=="vault":
        return vault(ref)
    return setting(root,VARIABLES[account["provider"]],account["source"])


class Accounts(QDialog):
    def __init__(self,home):
        super().__init__(home)
        self.h=home
        self.setWindowTitle("Fennec · API sources")
        self.resize(560,500)
        ly=QVBoxLayout(self)
        ly.setContentsMargins(24,22,24,22)
        ly.setSpacing(12)
        ly.addWidget(make_label("API sources",23,"#eee",600))
        ly.addWidget(hint("Add a named key or attach a model to an existing key. App subscriptions and sign-ins are separate."))
        self.existing=Picker()
        self.existing.addItem("Add a new key","")
        for ref,a in home.accounts.items():
            self.existing.addItem(a["provider"]+" · "+a["label"],ref)
        ly.addWidget(self.existing)
        form=QFormLayout()
        form.setSpacing(10)
        self.provider=Picker()
        self.provider.addItems(list(VARIABLES))
        self.label=QLineEdit()
        self.label.setPlaceholderText("Personal, work, …")
        self.key=QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("Stored in Windows Credential Manager")
        self.endpoint=QLineEdit()
        self.endpoint.setPlaceholderText("https://…openai.azure.com/openai/v1")
        self.model=QLineEdit()
        self.model.setPlaceholderText("API model ID or Azure deployment name")
        for title,wid in (("Provider",self.provider),("Key label",self.label),("API key",self.key),
                          ("Azure endpoint",self.endpoint),("Model",self.model)):
            form.addRow(title,wid)
        ly.addLayout(form)
        ly.addWidget(hint("Fennec checks public text prices daily. Gemini discovers available chat models automatically. Missing prices block paid sends."))
        self.notice=make_label("",13,"#edba83",400,True)
        ly.addWidget(self.notice)
        self.remove=btn("Remove key",self.drop)
        ly.addLayout(hrow(self.remove,1,btn("Cancel",self.reject),btn("Save",self.save,"primary")))
        self.existing.currentIndexChanged.connect(self.refresh)
        self.provider.currentTextChanged.connect(self.provider_changed)
        self.existing.setCurrentIndex(max(0,self.existing.findData(home.source.currentData())))
        self.refresh()

    def provider_changed(self):
        self.endpoint.setEnabled(self.provider.currentText()=="Azure" and not self.existing.currentData())
        self.model.clear()
        self.model.setEnabled(self.provider.currentText()!="Gemini")

    def refresh(self):
        ref=self.existing.currentData()
        a=self.h.accounts.get(ref,{})
        self.key.clear()
        self.label.setText(a.get("label",""))
        self.provider.setCurrentText(a.get("provider","Azure"))
        self.endpoint.setText(a.get("url",""))
        for w in (self.provider,self.key,self.label):
            w.setEnabled(not ref)
        self.provider_changed()
        self.remove.setEnabled(a.get("source")=="vault")
        self.notice.setText(f"{len(a['models'])} models" if a.get("models") else "")

    def drop(self):
        ref=self.existing.currentData()
        if QMessageBox.question(self,"Remove API key","Delete this Fennec key and its model list from this PC?")!=QMessageBox.Yes:
            return
        try:
            vault(ref,remove=True)
        except OSError:
            self.notice.setText("Windows could not remove that key.")
            return
        self.h.saved.pop(ref)
        self.chosen=""
        self.accept()

    def save(self):
        provider=self.provider.currentText()
        ref=self.existing.currentData()
        model=self.model.text().strip()
        if provider=="Gemini":
            model="gemini-4-hydrogen"
        url=self.endpoint.text().strip().rstrip("/") if provider=="Azure" else ""
        label=self.label.text().strip()
        if provider=="Azure" and not re.fullmatch(ENDPOINT,url):
            self.notice.setText("Use the Azure OpenAI v1 endpoint for your resource.")
            return
        if not re.fullmatch(MODEL,model):
            self.notice.setText("Enter the model or deployment name.")
            return
        if ref:
            a=self.h.accounts[ref]
        else:
            if not re.fullmatch(r"[\w .-]{1,22}",label) or any(a["provider"]==provider and a["label"].casefold()==label.casefold() for a in self.h.accounts.values()):
                self.notice.setText("Choose a unique short label for this provider.")
                return
            key=self.key.text().strip()
            if not re.fullmatch(r"[!-~]{12,2000}",key) or key in (label,model):
                self.notice.setText("Enter an API key only in the masked key field.")
                return
            ref=uuid.uuid4().hex
            try:
                vault(ref,key)
            except OSError:
                self.notice.setText("Windows could not store the key.")
                return
            self.key.clear()
            a=dict(provider=provider,label=label,source="vault",url=url,models={})
        a["models"].setdefault(model,[])
        self.chosen=ref
        self.chosen_model=model
        self.h.saved[ref]=a
        self.accept()
