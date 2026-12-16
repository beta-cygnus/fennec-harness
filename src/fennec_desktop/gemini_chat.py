"""Gemini model discovery, thinking controls and scrollable cloud picker."""
import json,re,time
from urllib.parse import urlencode
from PySide6.QtCore import Qt,QPoint,QObject,QUrl,QEvent,QSize
from PySide6.QtNetwork import QNetworkAccessManager,QNetworkProxy,QNetworkRequest
from PySide6.QtWidgets import QFrame,QVBoxLayout,QLineEdit,QListWidget,QListWidgetItem
from .learning import Picker
from .theme import hrow,make_label,svg_icon
from .accounts import secret
from .model_prices import info


def chat_models(names):
    chosen=[m for m,methods in names.items() if "generateContent" in methods and
            re.fullmatch(r"gemini-(?:\d+(?:\.\d+)?-(?:flash|pro|hydrogen|carbon|argon|neon)(?:-[\w.-]+)?|(?:pro|flash|flash-lite)-latest)",m)
            and not re.search("image|tts|live|audio|transcribe|video|embedding|robotics",m)]
    return sorted(chosen,key=lambda m:(m=="gemini-4-hydrogen",m.startswith("gemini-4-"),m),reverse=True)


def efforts(m):
    if m in ("gemini-4-hydrogen","gemini-4-neon"):
        return ["Auto","Low","Medium","High","Extra"]
    if m in ("gemini-4-argon","gemini-4-carbon","gemini-3.8-flash","gemini-3.7-flash") or m.startswith("gemini-3.1-pro"):
        return ["Auto","Low","Medium","High"]
    if m.startswith("gemini-3") and "flash" in m:
        return ["Auto","Minimal","Low","Medium","High"]
    if m.startswith("gemini-2.5-"):
        return ["Auto","Low","Medium","High"]
    return ["Auto"]


def rate(home,model):
    a=home.accounts[home.ref]
    key=a.get("bindings",{}).get(model,model)
    return home.book.lookup(a["provider"],key)


class CloudPicker(Picker):
    def showPopup(self):
        if not getattr(self,"home",None) or not self.home.ref:
            return super().showPopup()
        h=self.home
        frame=QFrame(self,Qt.Popup|Qt.FramelessWindowHint)
        self.price_menu=frame
        frame.setAttribute(Qt.WA_TranslucentBackground)
        frame.setAttribute(Qt.WA_DeleteOnClose)
        outer=QVBoxLayout(frame)
        outer.setContentsMargins(0,0,0,0)
        panel=QFrame()
        panel.setObjectName("prices")
        panel.setStyleSheet("""QFrame#prices{background:#292929;border:1px solid #494949;border-radius:23px}
            QListWidget{background:transparent;border:none;outline:none;padding:0}
            QLineEdit{border:1px solid #484848;background:#202020;padding:7px 12px;border-radius:16px;min-height:18px}
            QListWidget::item{padding:0;border-radius:15px}
            QListWidget::item:selected{background:#414141;color:#fff}
            QListWidget::item:hover{background:#363636}""")
        outer.addWidget(panel)
        ly=QVBoxLayout(panel)
        ly.setContentsMargins(13,13,13,13)
        search=QLineEdit()
        search.setPlaceholderText("Find a model")
        search.setClearButtonEnabled(True)
        ly.addWidget(search)
        ly.addLayout(hrow(make_label("Model",12,"#bbb"),1,make_label("USD per 1M tokens",12,"#bbb")))
        listing=QListWidget()
        listing.setCursor(Qt.PointingHandCursor)
        listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        listing.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        ly.addWidget(listing)
        def rows():
            listing.clear()
            for i in range(self.count()):
                m=self.itemData(i)
                if not m or search.text().lower() not in m.lower():
                    continue
                prices,source=rate(h,m)
                row=QListWidgetItem(listing)
                row.setData(Qt.UserRole,i)
                row.setToolTip(source)
                widget=QFrame()
                mark=make_label("")
                mark.setFixedWidth(16)
                if i==self.currentIndex():
                    mark.setPixmap(svg_icon("Check","#b9d9cf",16).pixmap(16,16))
                layout=hrow(mark,make_label(m,13,"#eee"),1,
                            make_label(info(m,prices),12,"#b9d9cf"))
                widget.setLayout(layout)
                widget.setAttribute(Qt.WA_TransparentForMouseEvents)
                layout.setContentsMargins(10,0,12,0)
                row.setSizeHint(QSize(425,38))
                listing.setItemWidget(row,widget)
                if i==self.currentIndex():
                    listing.setCurrentItem(row)
            if listing.currentRow()<0 and listing.count():
                listing.setCurrentRow(0)
        def choose(row):
            if row and frame.isVisible():
                i=row.data(Qt.UserRole)
                frame.close()
                self.setCurrentIndex(i)
                self.activated.emit(i)
                self.textActivated.emit(self.itemText(i))
        listing.itemClicked.connect(choose)
        listing.itemActivated.connect(choose)
        search.textChanged.connect(rows)
        search.returnPressed.connect(lambda:choose(listing.currentItem()))
        frame.listing=listing
        frame.search=search
        frame.reload_rows=rows
        search.installEventFilter(self)
        rows()
        area=self.screen().availableGeometry()
        point=self.mapToGlobal(QPoint(0,0))
        above=point.y()-area.top()-9
        below=area.bottom()-point.y()-self.height()-9
        height=min(max(above,below),490,124+max(self.count(),1)*40)
        width=min(area.width(),492)
        frame.resize(width,height)
        frame.move(max(area.left(),min(point.x(),area.right()-width)),
                   point.y()+self.height()+7 if below>=height else max(area.top(),point.y()-height-7))
        frame.show()
        search.setFocus()

    def eventFilter(self,obj,ev):
        if ev.type()==QEvent.KeyPress and ev.key()==Qt.Key_Down and isinstance(obj,QLineEdit):
            self.price_menu.listing.setFocus()
            return True
        return super().eventFilter(obj,ev)

    def hidePopup(self):
        if getattr(self,"price_menu",None):
            try:
                self.price_menu.close()
            except RuntimeError:
                pass
        super().hidePopup()


class Discovery(QObject):
    def __init__(self,h):
        super().__init__(h)
        self.h=h
        self.active=set()
        self.net=QNetworkAccessManager(self)
        self.net.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))

    def start(self,force=False):
        h=self.h
        ref=h.ref
        a=h.accounts.get(ref,{})
        if a.get("provider")!="Gemini" or ref in self.active:
            return
        if not force and time.time()-a.get("listed",0)<86400:
            return
        root=h.ctx.adapter.project_root
        project=h.profile_key
        names={}
        self.active.add(ref)
        def fail():
            self.active.discard(ref)
            if h.ref==ref:
                h.ctx.toast("Gemini list unavailable. Check the key or refresh later.")
        def page(token="",n=0):
            try:
                key=secret(root,ref,a)
                if not key or n>15:
                    return fail()
                url="https://generativelanguage.googleapis.com/v1beta/models?"+urlencode(
                    {"pageSize":100,**({"pageToken":token} if token else {})})
                req=QNetworkRequest(QUrl(url))
                req.setTransferTimeout(15000)
                req.setAttribute(QNetworkRequest.RedirectPolicyAttribute,QNetworkRequest.ManualRedirectPolicy)
                req.setRawHeader(b"x-goog-api-key",key.encode())
                r=self.net.get(req)
            except Exception:
                return fail()
            def done():
                try:
                    if r.attribute(QNetworkRequest.HttpStatusCodeAttribute)!=200:
                        return fail()
                    data=json.loads(bytes(r.readAll()))
                    for item in data["models"]:
                        names[item["name"].removeprefix("models/")]=item.get("supportedGenerationMethods",[])
                    if data.get("nextPageToken"):
                        return page(data["nextPageToken"],n+1)
                    models=chat_models(names)
                    if not models:
                        return fail()
                    self.active.discard(ref)
                    if h.profile_key!=project or ref not in h.accounts:
                        return
                    account=h.accounts[ref]
                    account.update(models={m:[] for m in models},listed=time.time())
                    h.saved[ref]=account
                    h.ctx.prefs.set(project,h.saved)
                    if h.ref==ref and not h._busy:
                        h.models.hidePopup()
                        h._select_source()
                        h.ctx.toast(f"{len(models)} Gemini chat models listed")
                except (KeyError,ValueError,AttributeError,TypeError):
                    fail()
                finally:
                    r.deleteLater()
            r.finished.connect(done)
        page()
