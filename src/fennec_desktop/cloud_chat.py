"""Single user-initiated chat request, streamed directly to the selected API."""
import json
import math
import re
import uuid
from pathlib import Path
from PySide6.QtCore import QObject,QUrl,Signal,QTimer
from PySide6.QtNetwork import QNetworkAccessManager,QNetworkRequest,QNetworkProxy
from fennec_harness.config import load_effective_config
from fennec_harness.storage import SQLiteStateStore
from fennec_harness.budget import BudgetManager
from fennec_harness.operator_controls import check_dispatch_guardrails,load_operator_policy
from .accounts import ENDPOINT,HOSTS,MODEL,secret
from .chat_local import LEVELS


def build(a,model,messages,level,effort="",prices=None):
    provider=a["provider"]
    if not re.fullmatch(MODEL,model):
        raise ValueError("Invalid model")
    out=LEVELS[level][0]
    sys=messages[0]["content"]
    if provider=="Gemini" and model.startswith("gemini-4-"):
        url="https://generativelanguage.googleapis.com/v1beta/interactions"
        config={"max_output_tokens":out}
        if effort and effort!="Auto":
            config["thinking_level"]="xhigh" if effort=="Extra" else effort.lower()
        body=dict(model=model,store=False,stream=True,system_instruction=sys,generation_config=config,
                  input=[dict(type="user_input" if m["role"]=="user" else "model_output",
                              content=[dict(type="text",text=m["content"])]) for m in messages[1:]])
    elif provider=="Gemini":
        url=f"https://{HOSTS[provider]}/v1beta/models/{model}:streamGenerateContent?alt=sse"
        body=dict(systemInstruction={"parts":[{"text":sys}]},generationConfig={"maxOutputTokens":out},
            contents=[dict(role="model" if m["role"]=="assistant" else "user",parts=[{"text":m["content"]}]) for m in messages[1:]])
        if effort and effort!="Auto":
            if model.startswith("gemini-2.5"):
                budget={"Low":256,"Medium":1024,"High":4096}[effort]
                out+=budget
                body["generationConfig"]["maxOutputTokens"]=out
                thinking={"thinkingBudget":budget}
            else:
                thinking={"thinkingLevel":effort.upper()}
            body["generationConfig"]["thinkingConfig"]=thinking
    elif provider=="Claude":
        url=f"https://{HOSTS[provider]}/v1/messages"
        body=dict(model=model,system=sys,messages=messages[1:],max_tokens=out,stream=True)
    else:
        base="https://api.openai.com/v1"
        if provider=="Azure":
            base=a["url"]
            if not re.fullmatch(ENDPOINT,base):
                raise ValueError("Invalid Azure endpoint")
        elif provider!="OpenAI":
            raise ValueError("Unsupported source")
        url=base+"/chat/completions"
        body=dict(model=model,messages=messages,max_completion_tokens=out,stream=True,stream_options={"include_usage":True})
    rates=prices if prices is not None else a["models"][model]
    if len(rates)!=2 or any(not math.isfinite(v) or v<=0 for v in rates):
        raise ValueError("Missing rates")
    data=json.dumps(body,ensure_ascii=False).encode()
    inp=len(data)+512
    return dict(url=url,body=data,provider=provider,inp=inp,out=out,rates=rates,
                cap=(inp*rates[0]+out*rates[1])/1e6)


def reserve(root,plan):
    controls=load_operator_policy(root)["controls"]
    # Send or Retry authorizes one priced message. Experiment approvals are separate.
    ok,_=check_dispatch_guardrails(root,metered=True,estimated_cost_usd=plan["cap"],
                                  workers=1,uses_dense=False,live_approved=True)
    if not ok or controls["dry_run_mode"]:
        raise ValueError("Blocked by controls")
    store=SQLiteStateStore(root/"state"/"fennec_state.db",project_root=root)
    with store.connect() as conn:
        hourly=conn.execute("""SELECT COALESCE(SUM(CASE WHEN status='reserved' THEN reserved_usd
         ELSE actual_usd END),0) FROM budget_reservations WHERE status!='cancelled'
         AND datetime(created_utc)>=datetime('now','-1 hour')""").fetchone()[0]
    if hourly+plan["cap"]>controls["max_spend_usd_per_hour"]:
        raise ValueError("Hourly budget exhausted")
    manager=BudgetManager(store,load_effective_config(root)[0]["budgets"])
    rid=manager.reserve_max("chat-"+uuid.uuid4().hex,"desktop-chat",True,plan["cap"],1,plan["inp"],plan["out"])
    return manager,rid


def unpack(provider,obj,usage):
    if "error" in obj:
        raise ValueError("Provider error")
    if provider=="Gemini":
        if "event_type" in obj:
            event=obj["event_type"]
            if event in ("interaction.failed","error"):
                raise ValueError("Gemini request failed")
            u=obj.get("interaction",{}).get("usage") or obj.get("usage") or {}
            if u.get("total_input_tokens"):
                usage[0]=u["total_input_tokens"]
                usage[1]=u.get("total_tokens",0)-usage[0]
            delta=obj.get("delta",{})
            text=delta.get("text","") if event=="step.delta" and delta.get("type")=="text" else ""
            return text,event=="interaction.completed"
        u=obj.get("usageMetadata",{})
        if u.get("promptTokenCount"):
            usage[0]=u["promptTokenCount"]
            usage[1]=u.get("totalTokenCount",0)-usage[0]
        c=(obj.get("candidates") or [{}])[0]
        return "".join(x.get("text","") for x in c.get("content",{}).get("parts",[]) if not x.get("thought")),bool(c.get("finishReason"))
    if provider=="Claude":
        u=obj.get("message",{}).get("usage",{}) or obj.get("usage",{})
        usage[0]=u.get("input_tokens",usage[0])
        usage[1]=u.get("output_tokens",usage[1])
        return obj.get("delta",{}).get("text",""),obj.get("type")=="message_stop"
    u=obj.get("usage") or {}
    if u:
        usage[:]=[u.get("prompt_tokens"),u.get("completion_tokens")]
    c=(obj.get("choices") or [{}])[0]
    return c.get("delta",{}).get("content") or "",bool(c.get("finish_reason"))


class CloudChat(QObject):
    delta=Signal(str)
    finished=Signal(str,str)
    def __init__(self,parent):
        super().__init__(parent)
        self.net=QNetworkAccessManager(self)
        self.net.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        self.reply=None
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda:self.end("Cloud request timed out."))

    def start(self,root,ref,a,plan):
        self.plan=plan
        self.usage=[None,None]
        self.buffer=b""
        self.done=self.text=False
        self.ticket=None
        try:
            key=secret(root,ref,a)
            if not key:
                raise ValueError()
            req=QNetworkRequest(QUrl(plan["url"]))
            req.setAttribute(QNetworkRequest.RedirectPolicyAttribute,QNetworkRequest.ManualRedirectPolicy)
            req.setHeader(QNetworkRequest.ContentTypeHeader,"application/json")
            name={"Azure":"api-key","Gemini":"x-goog-api-key","Claude":"x-api-key","OpenAI":"Authorization"}[a["provider"]]
            req.setRawHeader(name.encode(),(("Bearer " if name=="Authorization" else "")+key).encode())
            if name=="x-api-key":
                req.setRawHeader(b"anthropic-version",b"2023-06-01")
        except Exception:
            self.finished.emit("Key unavailable. Review API sources.","")
            return
        try:
            self.ticket=reserve(Path(root),plan)
            r=self.reply=self.net.post(req,plan["body"])
            r.readyRead.connect(lambda:self.read(r))
            r.finished.connect(lambda:self.finish(r))
            self.timer.start(45000)
        except Exception:
            self.end("Cloud dispatch blocked. Check budget, project and operator controls.")

    def read(self,r):
        if self.reply is not r or r.attribute(QNetworkRequest.HttpStatusCodeAttribute)!=200:
            return
        self.buffer+=bytes(r.readAll())
        try:
            while b"\n" in self.buffer:
                line,self.buffer=self.buffer.split(b"\n",1)
                if not line.startswith(b"data:"):
                    continue
                data=line[5:].strip()
                if data==b"[DONE]":
                    self.done=True
                    continue
                chunk,done=unpack(self.plan["provider"],json.loads(data),self.usage)
                self.done|=done
                if chunk:
                    self.text=True
                    self.delta.emit(chunk)
        except (ValueError,TypeError,AttributeError,IndexError):
            self.end("Invalid stream from provider.")

    def finish(self,r):
        if self.reply is not r:
            return
        self.read(r)
        if self.reply is not r:
            return
        status=r.attribute(QNetworkRequest.HttpStatusCodeAttribute)
        if status!=200 or r.error()!=r.NetworkError.NoError:
            if status in (503,429):
                self.end("Provider busy (503). Retry later or choose another model." if status==503 else "Rate or quota limit (429). Check your provider plan or retry later.")
            else:
                self.end(f"Cloud request failed ({status or 'connection'}). Check key, model and quota.")
        elif not self.text or not self.done:
            self.end("No complete reply. Check model support or raise the length limit.")
        else:
            self.end("")

    def end(self,error):
        self.timer.stop()
        r,self.reply=self.reply,None
        if r:
            if r.isRunning():
                r.abort()
            r.deleteLater()
        meta=""
        if self.ticket:
            budget,rid=self.ticket
            self.ticket=None
            plan=self.plan
            i,o=self.usage
            known=all(type(n) is int and n>0 for n in (i,o))
            if not known:
                i,o=plan["inp"],plan["out"]
            cost=(i*plan["rates"][0]+o*plan["rates"][1])/1e6
            try:
                budget.reconcile(rid,cost,1,i,o)
                meta=f"{o} output tokens · est. ${cost:.5f}" if known else f"Usage unavailable · budgeted ${cost:.5f}"
            except Exception:
                error="Budget reconciliation failed. Check the ledger."
        self.plan=None
        self.finished.emit(error,meta)
