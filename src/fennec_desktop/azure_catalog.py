"""Azure chat model browser. A model listing is not a deployment inventory."""
import json
import re
from datetime import datetime, timezone
from PySide6.QtCore import Qt,QUrl,QSize,QRectF,QAbstractListModel,QModelIndex
from PySide6.QtGui import QColor,QPainter,QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager,QNetworkProxy,QNetworkRequest
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QLineEdit,QListView,
    QStyledItemDelegate,QStyle,QButtonGroup,QAbstractItemView)
from .accounts import AZURE,MODEL,ENDPOINT,secret
from .theme import btn,hrow,make_label,hint,SafeDoubleSpinBox,svg_icon


def family(name):
    n=name.lower()
    for prefixes,title in [
        (("gpt-","chatgpt","o1","o3","o4","tts-","whisper","dall-e","text-embedding","codex-"),"OpenAI"),
        (("claude",),"Anthropic"),(("phi","mai-","microsoft"),"Microsoft"),
        (("llama","meta"),"Meta"),(("deepseek",),"DeepSeek"),
        (("mistral","ministral","codestral","pixtral"),"Mistral"),
        (("cohere","command-"),"Cohere"),(("grok",),"xAI"),(("qwen",),"Qwen")]:
        if n.startswith(prefixes):
            return title
    return "Azure catalog"


def cards(rows,account,current):
    items={}
    bindings=account.get("bindings",{})
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get("id"),str) or not row["id"]:
            continue
        name=row["id"]
        cap=row.get("capabilities") or {}
        n=name.lower()
        if re.search("image|dall-e|sora|video|flux|stable-diffusion",n):
            kind="Visual"
        elif re.search("realtime|audio|whisper|speech|tts-|transcribe",n):
            kind="Audio"
        elif cap.get("embeddings") or "embed" in n:
            kind="Embeddings"
        elif cap.get("chat_completion"):
            kind="Chat"
        elif cap.get("completion"):
            kind="Completion"
        else:
            kind="Other"
        status=str(row.get("lifecycle_status") or "Unspecified").replace("-"," ").capitalize()
        created=row.get("created_at",0)
        if not isinstance(created,int) or not 0<created<32503680000:
            created=0
        items[name]=dict(name=name,kind=kind,provider=row.get("owned_by") or family(name),
                         status=status,created=created,deployment="",rates=None)
    for dep,rates in account["models"].items():
        name=bindings.get(dep,dep)
        item=items.setdefault(name,dict(name=name,kind="Chat",provider=family(name),
                                        created=0,status="Custom deployment"))
        if item.get("deployment") and item["deployment"]!=dep:
            item=dict(item)
            items["alias:"+dep]=item
        item.update(deployment=dep,rates=rates)
    for item in items.values():
        item["active"]=bool(current and item["deployment"]==current)
    return sorted(items.values(),key=lambda x:(not x["active"],not x["deployment"],
        -x["created"],x["name"].casefold()))


class CatalogModel(QAbstractListModel):
    def __init__(self,parent):
        super().__init__(parent)
        self.rows=[]

    def rowCount(self,parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self,index,role=Qt.DisplayRole):
        if not index.isValid() or not 0<=index.row()<len(self.rows):
            return None
        item=self.rows[index.row()]
        if role==Qt.DisplayRole:
            return item["name"]
        if role in (Qt.ToolTipRole,Qt.AccessibleTextRole):
            return " · ".join(filter(None,[item["name"],item["provider"],item["kind"],item["status"],item["deployment"],item.get("price_source")]))
        if role==Qt.UserRole:
            return item

    def replace(self,rows):
        self.beginResetModel()
        self.rows=rows
        self.endResetModel()


class Tile(QStyledItemDelegate):
    def sizeHint(self,option,index):
        return self.parent().gridSize()

    def paint(self,p,o,index):
        v=index.data(Qt.UserRole)
        if not v:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r=QRectF(o.rect).adjusted(5,5,-5,-5)
        p.translate(r.topLeft())
        w=r.width()
        hover=o.state & (QStyle.State_MouseOver|QStyle.State_HasFocus)
        accent="#9de2c9"
        p.setBrush(QColor("#303635" if v["active"] else "#313131" if hover else "#272727"))
        p.setPen(QColor("#6fb29e" if v["active"] else "#777" if hover else "#383838"))
        p.drawRoundedRect(QRectF(1,1,w-2,r.height()-2),24,24)

        def text(s,x,y,width,size=13,color="#eee",bold=False,right=False):
            f=o.font
            f.setPixelSize(size)
            f.setBold(bold)
            p.setFont(f)
            p.setPen(QColor(color))
            p.drawText(QRectF(x,y,width,21),Qt.AlignVCenter|(Qt.AlignRight if right else Qt.AlignLeft),
                       p.fontMetrics().elidedText(s,Qt.ElideRight,int(width)))

        def box(x,y,width,height,color,rad):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(x,y,width,height),rad,rad)

        box(17,17,40,40,"#393f40" if v["active"] else "#353535",15)
        icon={"Chat":"Home","Visual":"Grid","Audio":"Sliders","Embeddings":"SIM"}.get(v["kind"],"Models")
        svg_icon(icon,"#e3e6e7",21).paint(p,26,26,21,21)
        text(v["name"],67,15,w-82,14,"#fafafa",True)
        text(v["provider"],67,36,w-82,12,"#bbb")
        x=17
        for label in (v["kind"],v["status"]):
            length=min(w-x-16,18+len(label)*6.3)
            box(x,71,length,23,"#1c1c1c",11)
            text(label,x+8,72,length-13,11,"#ddd")
            x+=length+6
        dep=v["deployment"]
        if v["rates"]:
            detail="$%g in   /   $%g out per 1M"%tuple(v["rates"])
        elif dep or v["kind"]=="Chat":
            detail="Price unavailable"
        elif v["created"]:
            detail="Added "+datetime.fromtimestamp(v["created"],timezone.utc).strftime("%b %d, %Y")
        else:
            detail="Hosted on Azure"
        text(detail,18,105,w-35,12,"#bcbcbc")
        text("Selected" if v["active"] else "Use deployment" if dep else "Connect deployment" if v["kind"]=="Chat" else "View in Foundry",
             18,138,w-59,13,accent if dep else "#e0e0e0",True)
        svg_icon("Check" if v["active"] else "ChevronRight",accent if dep else "#bbb",18).paint(p,int(w)-37,139,18,18)
        p.restore()


class Grid(QListView):
    def resizeEvent(self,event):
        super().resizeEvent(event)
        width=self.viewport().width()
        cols=max(1,min(5,width//280))
        size=QSize(max(1,(width-8)//cols),186)
        if size!=self.gridSize():
            self.setGridSize(size)


def foundry():
    QDesktopServices.openUrl(QUrl("https://ai.azure.com/explore/models"))


class Connect(QDialog):
    def __init__(self,parent,item):
        super().__init__(parent)
        self.setWindowTitle("Connect an Azure deployment")
        self.setMinimumWidth(495)
        ly=QVBoxLayout(self)
        ly.setSpacing(15)
        ly.setContentsMargins(24,24,24,24)
        ly.addWidget(make_label(item["name"],18,"#fff",600,True))
        ly.addWidget(hint("Enter the name of an existing Azure chat deployment for this model. Fennec saves a local mapping only. It cannot deploy a model or verify its pricing."))
        form=QFormLayout()
        self.dep=QLineEdit(item["name"])
        form.addRow("Deployment",self.dep)
        ly.addLayout(form)
        self.note=hint("Fennec checks public text rates automatically. An unknown price blocks paid chat.")
        ly.addWidget(self.note)
        ly.addLayout(hrow(btn("Open Foundry",foundry),1,btn("Cancel",self.reject),btn("Save and select",self.save,"primary")))

    def save(self):
        self.name=self.dep.text().strip()
        if not re.fullmatch(MODEL,self.name):
            self.note.setText("Enter a valid deployment name.")
        elif self.name in self.parent().account["models"]:
            self.note.setText("Already configured. Choose that deployment from the catalog.")
        else:
            self.accept()


class AzureCatalog(QDialog):
    def __init__(self,home,refresh=True):
        super().__init__(home)
        self.home=home
        self.ref=home.ref
        self.account=home.accounts[self.ref]
        self.current=home.current_model()
        self.setWindowTitle("Azure model catalog")
        bounds=home.screen().availableGeometry()
        self.resize(min(1260,bounds.width()-60),min(794,bounds.height()-90))
        self.setMinimumWidth(690)
        self.setStyleSheet("""
            QDialog{background:#1e1e1e}
            QListView#catalog{border:none;background:transparent;outline:none;padding:0}
            QPushButton#pill{min-height:20px;padding:5px 14px;border-radius:15px;border:1px solid #454545;background:#292929}
            QPushButton#pill:hover{background:#393939}
            QPushButton#filter{border:1px solid #434343;background:transparent;color:#ccc;border-radius:16px;padding:6px 14px}
            QPushButton#filter:hover{background:#373737}
            QPushButton#filter:checked{background:#eee;color:#171717;border-color:#eee}
        """)
        ly=QVBoxLayout(self)
        ly.setContentsMargins(24,22,24,18)
        ly.setSpacing(12)
        ly.addLayout(hrow(make_label("Azure model catalog",24,"#fafafa",600),1,
            btn("Refresh",self.fetch,"pill","Refresh"),btn("Close",self.reject,"pill")))
        self.status=hint("")
        ly.addWidget(self.status)
        self.search=QLineEdit()
        self.search.setPlaceholderText("Search by model, publisher, capability or deployment")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumHeight(40)
        ly.addWidget(self.search)
        self.filter="All"
        self.group=QButtonGroup(self)
        buttons=[]
        for title in ("All","Configured","Chat","Visual","Audio","Embeddings","Other"):
            b=btn(title,lambda t=title:self.filter_by(t),"filter")
            self.group.addButton(b)
            b.setCheckable(True)
            b.setChecked(title=="All")
            b.setAutoDefault(False)
            buttons.append(b)
        ly.addLayout(hrow(*buttons,1,gap=6))
        self.grid=Grid()
        self.grid.setObjectName("catalog")
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setMovement(QListView.Static)
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setUniformItemSizes(True)
        self.grid.setGridSize(QSize(290,186))
        self.grid.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.grid.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.grid.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.grid.setMouseTracking(True)
        self.grid.setCursor(Qt.PointingHandCursor)
        self.model=CatalogModel(self.grid)
        self.grid.setModel(self.model)
        self.grid.setItemDelegate(Tile(self.grid))
        self.grid.clicked.connect(self.pick)
        self.grid.activated.connect(self.keyboard_pick)
        ly.addWidget(self.grid,1)
        self.count=make_label("",12,"#bababf")
        ly.addLayout(hrow(self.count,1,btn("Open Foundry",foundry,"pill")))
        self.net=QNetworkAccessManager(self)
        self.net.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        self.reply=None
        self.search.textChanged.connect(self.apply_filter)
        self.search.returnPressed.connect(self.first)
        for b in self.findChildren(type(buttons[0])):
            b.setAutoDefault(False)
        home.book.updated.connect(self.reprice)
        self.load([],"Configured deployments")
        if refresh:
            self.fetch()
        self.search.setFocus()

    def first(self):
        if self.model.rowCount():
            self.grid.setCurrentIndex(self.model.index(0))
            self.grid.setFocus()

    def load(self,rows,status):
        self.status.setText(self.account["label"]+"   /   "+status+"   ·   Select a configured chat model or connect an existing deployment.")
        self.items=cards(rows,self.account,self.current)
        self.reprice()

    def reprice(self):
        for v in self.items:
            v["rates"],v["price_source"]=self.home.book.lookup("Azure",v["name"])
        self.apply_filter()

    def filter_by(self,title):
        self.filter=title
        self.apply_filter()

    def apply_filter(self):
        terms=self.search.text().casefold().split()
        rows=[]
        for v in self.items:
            if self.filter=="Configured" and not v["deployment"]:
                continue
            if self.filter=="Other" and v["kind"] not in ("Other","Completion"):
                continue
            if self.filter not in ("Configured","All","Other") and self.filter!=v["kind"]:
                continue
            haystack=" ".join(v[k] for k in ("name","provider","deployment","kind","status")).casefold()
            if all(term in haystack for term in terms):
                rows.append(v)
        self.model.replace(rows)
        self.grid.scrollToTop()
        self.count.setText(f"{len(rows)} of {len(self.items)} entries   ·   {len(self.account['models'])} configured" if rows else "No matches. Clear the search or try another filter.")

    def fetch(self):
        if self.reply:
            return
        url=self.account["url"]
        try:
            if not re.fullmatch(ENDPOINT,url):
                raise ValueError()
            key=secret(self.home.ctx.adapter.project_root,self.ref,self.account)
            if not key:
                raise ValueError()
            req=QNetworkRequest(QUrl(url+"/models"))
            req.setAttribute(QNetworkRequest.RedirectPolicyAttribute,QNetworkRequest.ManualRedirectPolicy)
            req.setTransferTimeout(15000)
            req.setRawHeader(b"api-key",key.encode())
        except Exception:
            self.status.setText("Check the Azure v1 endpoint and key in Manage API sources.")
            return
        self.status.setText("Loading Azure models…   ·   Configured deployments are available now.")
        self.reply=self.net.get(req)
        self.reply.finished.connect(self.received)

    def received(self):
        r,self.reply=self.reply,None
        if r is None:
            return
        code=r.attribute(QNetworkRequest.HttpStatusCodeAttribute)
        try:
            if code!=200:
                raise ValueError()
            rows=json.loads(bytes(r.readAll()))["data"]
            if not isinstance(rows,list):
                raise ValueError()
            self.load(rows,f"{len(rows)} Azure records")
        except (ValueError,KeyError,TypeError,AttributeError):
            self.status.setText(f"Azure list unavailable ({code or 'connection'}). Showing the last available entries.")
        finally:
            r.deleteLater()

    def done(self,result):
        if self.reply:
            self.reply.abort()
        super().done(result)

    def keyboard_pick(self,index):
        from PySide6.QtWidgets import QApplication
        if not QApplication.mouseButtons():
            self.pick(index)

    def pick(self,index):
        v=index.data(Qt.UserRole)
        if not v or not self.isVisible():
            return
        dep=v["deployment"]
        if not dep:
            if v["kind"]!="Chat":
                foundry()
                return
            dialog=Connect(self,v)
            if not dialog.exec():
                return
            dep=dialog.name
            self.account["models"][dep]=[]
            self.account.setdefault("bindings",{})[dep]=v["name"]
            self.home.saved[self.ref]=self.account
            self.home.ctx.prefs.set(self.home.profile_key,self.home.saved)
        self.home.ctx.prefs.set(self.home.profile_key+self.ref,dep)
        self.home._refresh_sources(self.ref)
        self.accept()
