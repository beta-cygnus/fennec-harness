"""Local conversational transport. No credentials, subprocesses or provider fallback."""
import json
import math
import operator
import re
from datetime import datetime

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkRequest

BASE = "http://127.0.0.1:11434/api/"
LEVELS = {
    "Quick": (384, "Give a short direct answer."),
    "Standard": (1024, "Answer clearly and match the user's requested level of detail."),
    "Thorough": (2048, "Check assumptions carefully. Give a thorough answer with useful examples."),
}
OPS = {"add": operator.add, "subtract": operator.sub, "multiply": operator.mul, "divide": operator.truediv}
TOOLS = [
    {"type":"function","function":{"name":"calculate","description":"Calculate a binary arithmetic expression.",
        "parameters":{"type":"object","properties":{"operation":{"type":"string","enum":list(OPS)},
        "a":{"type":"number"},"b":{"type":"number"}},"required":["operation","a","b"]}}},
    {"type":"function","function":{"name":"local_time","description":"Get local date and time.",
        "parameters":{"type":"object","properties":{}}}}
]

def run_tool(call):
    fn = call["function"]
    name, args = fn["name"], fn.get("arguments", {})
    if name == "local_time":
        return name, datetime.now().astimezone().isoformat(timespec="seconds")
    if name == "calculate":
        a, b = float(args["a"]), float(args["b"])
        result = OPS[args["operation"]](a, b)
        if math.isfinite(result):
            return name, str(result)
    raise ValueError("Unsupported tool")


def local(name, meta):
    return bool(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,179}",name)
                and not re.search(r"(:cloud|-cloud)(:|$)", name, re.I)
                and not meta.get("remote_model") and not meta.get("remote_host"))


def context(thread, prompt, level, source=""):
    # Only complete pairs of ordinary chat messages can enter the model context.
    pairs = []
    available = max(0, 12000 - len(prompt))
    for a,b in reversed(list(zip(thread[:-1],thread[1:]))):
        if a.get("role") != "user" or b.get("role") != "agent" or not b.get("chat"):
            continue
        if b.get("source","") != source:
            continue
        n = len(a["text"]) + len(b["text"])
        if n > available or len(pairs) >= 12:
            break
        pairs.append((a["text"],b["text"]))
        available -= n
    instructions = ("You are Fennec, a helpful conversational assistant running locally in a Windows desktop app. "
                    "Respond naturally to greetings and typos. You cannot see files, the web, live harness data "
                    "or other threads. Never claim you performed actions you did not perform. "
                    "For live harness facts the user can enter /status or /budget. " + LEVELS[level][1])
    if source:
        instructions=instructions.replace("running locally in","accessed through")
    messages = [{"role":"system","content":instructions}]
    for question, answer in reversed(pairs):
        messages.extend([{"role":"user","content":question},{"role":"assistant","content":answer}])
    return messages + [{"role":"user","content":prompt}]


class LocalChat(QObject):
    catalog = Signal(list)
    delta = Signal(str)
    stage = Signal(str)
    finished = Signal(str, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.net = QNetworkAccessManager(self)
        self.net.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        self.reply = None
        self.buffer = b""
        self.watch = QTimer(self)
        self.watch.setSingleShot(True)
        self.watch.timeout.connect(lambda:self.end("Timed out. Check Ollama or try a smaller model."))

    def request(self, path, payload=None):
        req = QNetworkRequest(QUrl(BASE + path))
        req.setAttribute(QNetworkRequest.RedirectPolicyAttribute, QNetworkRequest.ManualRedirectPolicy)
        req.setHeader(QNetworkRequest.ContentTypeHeader,"application/json")
        if payload is None:
            return self.net.get(req)
        return self.net.post(req,json.dumps(payload).encode())

    def discover(self):
        r = self.request("tags")
        def done():
            try:
                models = json.loads(bytes(r.readAll()))["models"]
                names = [m["name"] for m in models if local(m.get("name"),m)]
            except (ValueError,KeyError,TypeError,AttributeError):
                names = []
            r.deleteLater()
            self.catalog.emit(names)
        r.finished.connect(done)
        QTimer.singleShot(3500, r, r.abort)

    def start(self, model, messages, level, tools):
        if not local(model,{}):
            self.finished.emit("Select an installed on-device model.","")
            return
        self.payload = dict(model=model,messages=messages,stream=True,keep_alive="90s",
                            options={"num_predict":LEVELS[level][0],"num_ctx":8192})
        if getattr(self, "paired", False):
            self.payload["options"].update(seed=42, temperature=0)
            self.payload["keep_alive"]="30s"
        self.want_tools = tools
        self.stats = []
        self.stage.emit("Connecting to Ollama…")
        self.begin("show",{"model":model})

    def begin(self,path,data):
        self.buffer = b""
        self.calls = []
        self.done_reason = None
        self.current = ""
        r = self.reply = self.request(path,data)
        self.watch.start(45000 if getattr(self,"paired",False) else 90000)
        if path=="chat":
            r.readyRead.connect(lambda:self.consume(r))
        r.finished.connect(lambda:self.complete(r,path))

    def end(self,error="",meta=""):
        self.watch.stop()
        r,self.reply = self.reply,None
        if r is not None:
            if r.isRunning():
                r.abort()
            r.deleteLater()
        self.finished.emit(error,meta)

    def consume(self,r,final=False):
        if self.reply is not r:
            return
        self.watch.start(90000)
        self.buffer += bytes(r.readAll())
        lines = self.buffer.split(b"\n")
        self.buffer = b"" if final else lines.pop()
        try:
            for line in lines:
                if not line.strip():
                    continue
                obj=json.loads(line)
                if obj.get("error"):
                    return self.end("Ollama could not generate a reply. Check the model and available RAM.")
                msg=obj.get("message") or {}
                self.calls.extend(msg.get("tool_calls") or [])
                text=msg.get("content","")
                if text:
                    self.current += text
                    self.delta.emit(text)
                if obj.get("done"):
                    self.done_reason=obj.get("done_reason","stop")
                    self.stats.append(int(obj.get("eval_count",0)))
        except (ValueError,TypeError,AttributeError):
            self.end("Ollama returned an unreadable response. Try again.")

    def complete(self,r,path):
        if r is not self.reply:
            return
        code=r.attribute(QNetworkRequest.HttpStatusCodeAttribute)
        if code!=200 or r.error()!=r.NetworkError.NoError:
            if code==404:
                return self.end("Model unavailable. Choose a model from the local model menu.")
            return self.end("Cannot reach the local model. Start Ollama, refresh the model list and retry." if not code else
                            "Ollama rejected this request. Check local memory and model support, or turn tools off.")
        if path=="show":
            try:
                info=json.loads(bytes(r.readAll()))
                if not isinstance(info,dict) or not local(self.payload["model"],info):
                    return self.end("Remote models are disabled for local chat.")
                if self.want_tools:
                    if "tools" not in info.get("capabilities",[]):
                        return self.end("This model does not support tools. Turn tools off or choose another model.")
                    self.payload["tools"]=TOOLS
                if "thinking" in info.get("capabilities",[]):
                    self.payload["think"]=False
            except (ValueError,TypeError):
                return self.end("Could not verify the local model.")
            self.stage.emit("Loading "+self.payload["model"]+"…")
        else:
            self.consume(r,True)
            if self.reply is not r:
                return
            if self.done_reason is None:
                return self.end("Connection ended before the response was complete.")
            if not self.calls:
                if not self.current.strip():
                    return self.end("Empty response. Try another model or a longer answer setting.")
                suffix=" · Length limit reached" if self.done_reason=="length" else ""
                return self.end("",f"{sum(self.stats)} output tokens"+suffix)
            if "tools" not in self.payload or len(self.calls)>3:
                return self.end("Unsupported tool request blocked.")
            try:
                results=[run_tool(call) for call in self.calls]
            except (ValueError,TypeError,KeyError,ArithmeticError,AttributeError):
                return self.end("Invalid local tool request. No further tools will run.")
            self.payload.pop("tools")
            self.payload["messages"].append({"role":"assistant","content":self.current,"tool_calls":self.calls})
            for name,value in results:
                self.payload["messages"].append({"role":"tool","tool_name":name,"content":value})
            self.stage.emit("Used "+", ".join(name for name,_ in results))
            if self.current:
                self.delta.emit("\n\n")
        r.deleteLater()
        self.begin("chat",self.payload)
