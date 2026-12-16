"""USD standard text list prices. Fetch whole public feeds without any account identifier."""
import json
import math
import re
import time
from datetime import datetime
from PySide6.QtCore import QObject,QTimer,QUrl,Signal
from PySide6.QtNetwork import QNetworkAccessManager,QNetworkProxy,QNetworkRequest

DAY=86400
GOOGLE="https://aistudio.google.com/docs/pricing.md"
PUBLIC="https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
SOURCES={"Google":GOOGLE,"LiteLLM":PUBLIC}


def valid(values):
    return isinstance(values,(tuple,list)) and len(values)==2 and all(
        type(v) in (int,float) and math.isfinite(v) and 0<v<=10000 for v in values)


def public_rates(raw):
    result={}
    providers={"azure":"Azure","openai":"OpenAI","gemini":"Gemini","anthropic":"Claude"}
    for key,info in json.loads(raw).items():
        if not isinstance(info,dict):
            continue
        source=info.get("litellm_provider")
        if source not in providers:
            continue
        model=key.removeprefix(source+"/")
        if not re.fullmatch("[a-zA-Z0-9_.-]{1,120}",model):
            continue
        prices=[info.get(x+"_cost_per_token") for x in ("input","output")]
        if valid(prices):
            values=[round(x*1e6,6) for x in prices]
            if valid(values):
                result[providers[source]+"/"+model]=values
    return result


def google_rates(raw):
    result={}
    for section in re.split(r"(?m)^## ",raw.decode()):
        match=re.search(r"\{#(gemini-[\w.-]+)\}",section.split("\n")[0])
        if not match or "Standard" not in section:
            continue
        table=section.split("Standard",1)[1].split("</table>",1)[0]
        prices=[]
        for row in table.split("</tr>"):
            line=" ".join(re.sub("<[^>]+>"," ",row).split())
            if re.match(r"(Input|Output) price",line):
                vals=re.findall(r"\$(\d+(?:\.\d+)?)",line)
                if vals:
                    prices.append(float(vals[0]))
        if valid(prices):
            result["Gemini/"+match[1]]=prices
    return result


def info(model,rates):
    if not valid(rates):
        return "Price unavailable"
    return "$%g in   /   $%g out"%tuple(rates)


class Book(QObject):
    updated=Signal()
    def __init__(self,home):
        super().__init__(home)
        self.home=home
        self.cache=home.ctx.prefs.get("public_prices_v1",{})
        self.pending=set()
        self.tried={}
        self.net=QNetworkAccessManager(self)
        self.net.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        self.clock=QTimer(self)
        self.clock.timeout.connect(self.tick)
        self.clock.start(3600000)

    def tick(self):
        if self.home.ref:
            self.refresh()

    def lookup(self,provider,model):
        now=time.time()
        for source in SOURCES:
            item=self.cache.get(source,{})
            ts=item.get("time",0)
            rates=item.get("prices",{}).get(provider+"/"+model)
            if valid(rates) and 0<=now-ts<7*DAY:
                stamp=datetime.fromtimestamp(ts).strftime("%b %d %H:%M")
                return rates,source+" · "+("cached " if now-ts>DAY else "")+stamp
        return None,"Checking prices…" if self.pending else "No recent list price"

    def refresh(self,force=False):
        for source,url in SOURCES.items():
            if source in self.pending:
                continue
            if not force and (time.time()-self.cache.get(source,{}).get("time",0)<DAY or
                              time.time()-self.tried.get(source,0)<3600):
                continue
            self.pending.add(source)
            self.tried[source]=time.time()
            req=QNetworkRequest(QUrl(url))
            req.setTransferTimeout(16000)
            req.setAttribute(QNetworkRequest.RedirectPolicyAttribute,QNetworkRequest.NoLessSafeRedirectPolicy)
            reply=self.net.get(req)
            reply.downloadProgress.connect(lambda n,_,r=reply:r.abort() if n>16000000 else None)
            reply.finished.connect(lambda r=reply,s=source:self.received(r,s))

    def received(self,r,source):
        self.pending.discard(source)
        try:
            if r.attribute(QNetworkRequest.HttpStatusCodeAttribute)!=200:
                return
            raw=bytes(r.readAll())
            prices=(google_rates if source=="Google" else public_rates)(raw)
            if len(prices)<3:
                return
            self.cache[source]={"time":time.time(),"prices":prices}
            self.home.ctx.prefs.set("public_prices_v1",self.cache)
        except (TypeError,ValueError,AttributeError,OverflowError):
            pass
        finally:
            r.deleteLater()
            self.updated.emit()
