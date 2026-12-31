"""WebKit 预览面板。

一个标签页对应一个 PreviewPane，WebView 延迟创建（只有真正用到预览时才占用进程），
并在预览不可见（切到源码模式、切到别的标签、窗口最小化）超过 IDLE_RELEASE_SECONDS
后主动销毁，释放 WebKitWebProcess 占用的内存；再次需要预览时按需重建。
渲染完全离线：KaTeX / Mermaid 均为本地文件，且按内容需要加载。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("WebKit", "6.0")

from gi.repository import Adw, Gdk, GLib, GObject, Gtk, WebKit  # noqa: E402

from . import formats, markdown_render, paths  # noqa: E402


def _idle_seconds() -> int:
    """空闲回收阈值（秒）。环境变量仅用于测试与调试。"""
    try:
        return max(1, int(os.environ.get("GSCRATCHPAD_PREVIEW_IDLE", "90")))
    except ValueError:
        return 90


class PreviewPane(Gtk.Box):
    """Markdown 预览视图。"""

    __gsignals__ = {
        "rendered": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "fold-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    # 分屏滚动同步（1.18.30）：rAF 节流的滚动上报脚本，经 UserContentManager
    # 注入本面板后续每一次加载（md / html / txt 通吃，无需改渲染器）。
    # 报文：{idx: 视口顶端标题序号, prog: 段内进度, frac: 滚动比例}。
    #
    # 1.18.31 性能重构：初版 send() 每个滚动帧对所有标题逐个调
    # getBoundingClientRect()（强制同步布局），大文档几百标题 × 每帧 =
    # 布局抖动（layout thrashing），实测拖死整个 WebKit 进程（应用卡死）。
    # 现改为：页面加载后一次性缓存每个标题的文档坐标（offsetTop 链），
    # 滚动帧只做二分查找（零布局、O(log N)）；scrollHeight 变化（图片/
    # Mermaid/KaTeX 异步布局落定）或 resize 时重建缓存；
    # 上报再叠加 60ms 节流，滚动风暴下每秒至多 ~16 条消息。
    #
    # 1.18.32 连续映射：上报从「顶端标题序号」升级为「区段序号 + 段内
    # 进度」（与编辑器侧 scrollsync.section_progress 同式，互为逆映射），
    # 源码/预览双向按插值连续跟随，不再整段跳变。
    _SCROLL_REPORT_JS = (
        "(function(){"
        "if(window.__gsScrollHook)return;window.__gsScrollHook=true;"
        "var tops=null,builtH=-1;"
        "function build(){"
        "var nodes=document.querySelectorAll('h1,h2,h3,h4,h5,h6');"
        "tops=[];"
        "for(var i=0;i<nodes.length;i++){"
        "tops.push(nodes[i].getBoundingClientRect().top+window.scrollY);}"
        "builtH=document.documentElement.scrollHeight;}"
        "function ensure(){"
        "if(tops===null||document.documentElement.scrollHeight!==builtH)build();"
        "return tops;}"
        "window.__gsSyncTops=ensure;"
        "function pos(){"
        "var t=ensure();"
        "var dh=document.documentElement;"
        "var span=dh.scrollHeight-window.innerHeight;"
        "var y=window.scrollY;"
        "if(!t.length)return [-1,span>0?Math.min(1,Math.max(0,y/span)):0];"
        "if(y<=t[0])return [-1,t[0]>0?Math.max(0,y/t[0]):0];"
        "for(var i=0;i<t.length-1;i++){"
        "if(y<=t[i+1]){var seg=t[i+1]-t[i];"
        "return [i,seg>0?(y-t[i])/seg:0];}}"
        "var tail=Math.max(1,span-t[t.length-1]);"
        "return [t.length-1,Math.min(1,(y-t[t.length-1])/tail)];}"
        "function send(){"
        # 程序性滚动锁内不上报（合成器滞后帧全弃）
        "if(window.__gsSyncLock)return;"
        "var dh=document.documentElement;"
        "var span=dh.scrollHeight-window.innerHeight;"
        "var frac=span>0?Math.min(1,Math.max(0,window.scrollY/span)):0;"
        "var p=pos();"
        "try{window.webkit.messageHandlers.scroll.postMessage("
        "JSON.stringify({idx:p[0],prog:p[1],frac:frac}));}catch(e){}}"
        "var raf=null,last=0;"
        "window.addEventListener('scroll',function(){"
        "if(raf)return;"
        "raf=requestAnimationFrame(function(){raf=null;"
        "var t=Date.now();if(t-last<60)return;last=t;send();});"
        "},{passive:true});"
        "window.addEventListener('resize',function(){tops=null;},{passive:true});"
        "})();"
    )

    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._view: WebKit.WebView | None = None
        self._scroll = 0.0
        self._last_html: str | None = None
        self._last_base: str | None = None
        self._dark = False
        self._src_uri = (paths.data_root().as_uri() + "/")
        self._release_source: int | None = None
        self._pending_heading: int | None = None
        self._pending_heading_title: str | None = None
        self._pending_heading_flash = True
        self._ready = False  # 页面脚本就绪前，大纲滚动先挂起
        # 分屏滚动同步：由 EditorPage 注入的回调 (idx, frac)；None = 未接线
        self.scroll_listener = None
        # 代码块自动换行全局默认（1.18.43）：False = 现状（不折行，横向滚动）
        self._code_block_wrap = False
        self._code_wrap_script = None
        # 预览折叠单元数（1.18.49，由 JS foldstate 上报）
        self._fold_count = 0

        self._placeholder = Gtk.Label(
            label="预览将在此处显示", css_classes=["dim-label"], vexpand=True, hexpand=True
        )
        self.append(self._placeholder)

        # 预览不可见时启动倒计时；重新可见则取消（若已回收则重新载入上次内容）
        self.connect("unmap", lambda *_: self._arm_release())
        self.connect("map", lambda *_: self._on_map())

    # ------------------------------------------------------------------ 内部

    # 预览块工具条（代码块 / 引用块块内右上角悬浮按钮排）：
    # - 代码块：「换行」= 块内自动换行开关（white-space pre ↔ pre-wrap，长行折行不横滚）+「复制」；
    # - 引用块：仅「复制」（引用块本身自动换行，无换行按钮）；复制均为无格式纯文本，
    #   经 UserContentManager 消息回 Python 侧 Gdk.Clipboard（比 WebKit 内置 clipboard API 稳）。
    # mermaid 的 pre 会被运行时替换成 div，跳过 language-mermaid；脚本幂等
    # （__gsBlockTools 门闩 + closest('.gs-blockwrap') 跳过已处理块）。
    _BLOCK_TOOLBAR_JS = (
        "(function(){"
        "if(window.__gsBlockTools)return;window.__gsBlockTools=true;"
        "function mkbtn(label){var b=document.createElement('button');"
        "b.type='button';b.className='gs-blk-btn';b.textContent=label;return b;}"
        "function wrapAround(el){var w=document.createElement('div');"
        "w.className='gs-blockwrap';"
        "if(el.parentNode)el.parentNode.insertBefore(w,el);"
        "var bar=document.createElement('div');bar.className='gs-blockbtns';"
        "w.appendChild(bar);w.appendChild(el);return bar;}"
        "function copyVia(el,text,btn){"
        "try{window.webkit.messageHandlers.blockcopy.postMessage("
        "JSON.stringify({text:text||''}));"
        "var b=btn;b.textContent='已复制';"
        "setTimeout(function(){b.textContent='复制';},1200);}catch(e){}}"
        "function plainText(node){var c=node.cloneNode(true);"
        "var nq=c.querySelectorAll('blockquote');"
        "for(var j=0;j<nq.length;j++)nq[j].parentNode.removeChild(nq[j]);"
        "return c.textContent||'';}"
        # 1.18.49：预览折叠（逐块/逐段 + 一键全部）。纯 DOM/CSS 视觉隐藏，
        # 不改源码 buffer、不联动编辑器折叠态、不影响落盘全文。
        # 折叠单元分两类：代码块（.gs-blockwrap > pre）与标题段落
        # （h1..h6 与其后到下一同级/更高级标题之间的兄弟节点）。
        "window.__gsFoldUnits=[];"
        "function reportFold(){var n=0;for(var i=0;i<window.__gsFoldUnits.length;i++)"
        "if(window.__gsFoldUnits[i].on)n++;"
        "try{window.webkit.messageHandlers.foldstate.postMessage(JSON.stringify({count:n}));}"
        "catch(e){}}"
        "function addFoldUnit(btn,apply){var u={btn:btn,apply:apply,on:false};"
        "btn.addEventListener('click',function(ev){ev.stopPropagation();"
        "u.on=!u.on;apply(u.on);btn.classList.toggle('gs-blk-on',u.on);"
        "btn.textContent=u.on?'展开':'折叠';reportFold();});"
        "window.__gsFoldUnits.push(u);}"
        "window.__gsFoldAll=function(on){"
        "for(var i=0;i<window.__gsFoldUnits.length;i++){var u=window.__gsFoldUnits[i];"
        "u.on=!!on;u.apply(u.on);u.btn.classList.toggle('gs-blk-on',u.on);"
        "u.btn.textContent=u.on?'展开':'折叠';}reportFold();};"
        "function enhance(){"
        "var pres=document.querySelectorAll('pre');"
        "for(var i=0;i<pres.length;i++){var pre=pres[i];"
        "if(pre.closest('.gs-blockwrap'))continue;"
        "var code=pre.querySelector('code');"
        "if(!code)continue;"
        "if(/mermaid/.test(code.className||''))continue;"
        "var bar=wrapAround(pre);"
        "var wb=mkbtn('换行');"
        "(function(p){wb.addEventListener('click',function(ev){ev.stopPropagation();"
        "var on=p.style.whiteSpace==='pre-wrap';"
        "p.style.whiteSpace=on?'':'pre-wrap';"
        "ev.currentTarget.classList.toggle('gs-blk-on',!on);});})(pre);"
        "bar.appendChild(wb);"
        "if(window.__gsCodeWrap===true){pre.style.whiteSpace='pre-wrap';wb.classList.add('gs-blk-on');}"
        "var cb=mkbtn('复制');"
        "(function(c,b){cb.addEventListener('click',function(ev){ev.stopPropagation();"
        "copyVia(c,c.textContent||'',ev.currentTarget);});})(code,cb);"
        "bar.appendChild(cb);"
        "var fb=mkbtn('折叠');fb.classList.add('gs-fold-btn');"
        "var wrap=bar.parentNode;"
        "(function(w){addFoldUnit(fb,function(on){w.classList.toggle('gs-folded',on);});})(wrap);"
        "bar.appendChild(fb);}"
        "var qs=document.querySelectorAll('blockquote');"
        "for(var k=0;k<qs.length;k++){var q=qs[k];"
        "if(q.closest('.gs-blockwrap'))continue;"
        "var bar2=wrapAround(q);"
        "var cb2=mkbtn('复制');"
        "(function(n,b){cb2.addEventListener('click',function(ev){ev.stopPropagation();"
        "copyVia(n,plainText(n),ev.currentTarget);});})(q,cb2);"
        "bar2.appendChild(cb2);}"
        # 标题段落折叠：预览端采用非嵌套逐段语义（每个标题 + 其后直到
        # 下一个任意标题之间的兄弟节点），避免 DOM 包裹把子标题吞进父段、
        # 导致子标题无法独立折叠；与代码块按钮各自独立（Q2A）。
        "var hs=document.querySelectorAll('h1,h2,h3,h4,h5,h6');"
        "for(var h=0;h<hs.length;h++){(function(hd){"
        "if(hd.closest('.gs-fold-wrap')||hd.querySelector('.gs-fold-btn'))return;"
        "var nodes=[],sib=hd.nextElementSibling;"
        "while(sib){if(/^H[1-6]$/.test(sib.tagName))break;"
        "nodes.push(sib);sib=sib.nextElementSibling;}"
        "var hasContent=false;for(var m=0;m<nodes.length;m++)"
        "if((nodes[m].textContent||'').trim()){hasContent=true;break;}"
        "if(!hasContent)return;"
        "var fw=document.createElement('div');fw.className='gs-fold-wrap';"
        "if(hd.parentNode)hd.parentNode.insertBefore(fw,hd);"
        "fw.appendChild(hd);for(var m2=0;m2<nodes.length;m2++)fw.appendChild(nodes[m2]);"
        "var hb=mkbtn('折叠');hb.classList.add('gs-fold-btn');"
        "hd.appendChild(hb);"
        "addFoldUnit(hb,function(on){for(var q2=0;q2<nodes.length;q2++)"
        "nodes[q2].classList.toggle('gs-sec-folded',on);});"
        "})(hs[h]);}"
        "reportFold();}"
        "function boot(){enhance();"
        "var t=null;"
        "new MutationObserver(function(){if(t)clearTimeout(t);"
        "t=setTimeout(enhance,80);})"
        ".observe(document.documentElement,{childList:true,subtree:true});"
        "window.addEventListener('load',enhance);}"
        "boot();})();"
    )

    # 按钮样式：跟随预览页明暗 CSS 变量（--fg/--bg），半透明不抢眼。
    # 按钮排悬浮在块内右上角，块内容加 padding-top 让出顶部按钮带
    # （pre 横向滚动时垂直 padding 在整个滚动宽度上恒定保留，不会露底）。
    _BLOCK_TOOLBAR_CSS = (
        ".gs-blockwrap{position:relative;}"
        ".gs-blockbtns{position:absolute;top:6px;right:6px;display:flex;gap:4px;z-index:2;}"
        ".gs-blk-btn{font:11px/1 sans-serif;padding:3px 8px;border-radius:5px;cursor:pointer;"
        "border:1px solid var(--fg);background:var(--bg);color:var(--fg);opacity:.55;}"
        ".gs-blk-btn.gs-blk-on{opacity:1;background:var(--fg);color:var(--bg);}"
        ".gs-blockwrap > pre{padding-top:34px !important;}"
        ".gs-blockwrap > blockquote{padding-top:30px !important;}"
        # 1.18.49 预览折叠样式：代码块折叠隐藏 pre 内容但保留按钮排；
        # 标题段落折叠隐藏其后节点（gs-sec-folded），与代码块 class 隔离。
        ".gs-blockwrap.gs-folded > pre{display:none !important;}"
        ".gs-blockwrap.gs-folded{min-height:34px;}"
        ".gs-sec-folded{display:none !important;}"
        ".gs-fold-btn{margin-left:6px;vertical-align:middle;font-weight:normal;}"
        ".gs-fold-wrap > h1 > .gs-fold-btn,.gs-fold-wrap > h2 > .gs-fold-btn,"
        ".gs-fold-wrap > h3 > .gs-fold-btn,.gs-fold-wrap > h4 > .gs-fold-btn,"
        ".gs-fold-wrap > h5 > .gs-fold-btn,.gs-fold-wrap > h6 > .gs-fold-btn{float:right;}"
    )

    def _ensure_view(self) -> WebKit.WebView:
        if self._view is not None:
            return self._view

        settings = WebKit.Settings()
        settings.set_enable_javascript(True)
        settings.set_allow_file_access_from_file_urls(True)
        settings.set_allow_universal_access_from_file_urls(True)
        settings.set_enable_developer_extras(False)
        settings.set_enable_webaudio(False)
        # 注意：不要设置 hardware_acceleration_policy=NEVER。
        # 实测 WebKitGTK 2.52 + 强制软件渲染会导致 WebView 屏幕完全不绘制（空白），
        # 保持默认策略才能正常显示；离线快照（PDF 导出）不受影响。

        manager = WebKit.UserContentManager()
        manager.register_script_message_handler("ready")
        manager.connect("script-message-received::ready", self._on_ready)
        # 分屏滚动同步：滚动上报（UserScript 在每次文档加载结束时执行）
        manager.register_script_message_handler("scroll")
        manager.connect("script-message-received::scroll", self._on_scroll_message)
        manager.add_script(
            WebKit.UserScript.new(
                self._SCROLL_REPORT_JS,
                WebKit.UserContentInjectedFrames.ALL_FRAMES,
                WebKit.UserScriptInjectionTime.END,
                None,
                None,
            )
        )
        # 预览块工具条（代码块换行/复制、引用块复制）：每次加载结束时执行
        manager.register_script_message_handler("blockcopy")
        manager.connect("script-message-received::blockcopy", self._on_block_copy_message)
        # 预览折叠态上报（1.18.49）：用于窗口层状态栏折叠按钮标签与一键切换
        manager.register_script_message_handler("foldstate")
        manager.connect("script-message-received::foldstate", self._on_fold_state_message)
        # 代码块自动换行全局默认（1.18.43）：START 级脚本在每个文档加载前
        # 写入 window.__gsCodeWrap，块工具条 enhance() 据此设初始折行态；
        # 开关切换时用 set_code_block_wrap 换脚本并即时作用当前页面。
        self._code_wrap_script = None
        if self._code_block_wrap:
            self._code_wrap_script = WebKit.UserScript.new(
                "window.__gsCodeWrap=true;",
                WebKit.UserContentInjectedFrames.ALL_FRAMES,
                WebKit.UserScriptInjectionTime.START,
                None,
                None,
            )
            manager.add_script(self._code_wrap_script)
        manager.add_script(
            WebKit.UserScript.new(
                self._BLOCK_TOOLBAR_JS,
                WebKit.UserContentInjectedFrames.ALL_FRAMES,
                WebKit.UserScriptInjectionTime.END,
                None,
                None,
            )
        )
        manager.add_style_sheet(
            WebKit.UserStyleSheet.new(
                self._BLOCK_TOOLBAR_CSS,
                WebKit.UserContentInjectedFrames.ALL_FRAMES,
                WebKit.UserStyleLevel.USER,
                None,
                None,
            )
        )

        view = WebKit.WebView(user_content_manager=manager)
        view.set_settings(settings)
        view.set_hexpand(True)
        view.set_vexpand(True)
        view.connect("decide-policy", self._on_decide_policy)
        view.connect("load-changed", self._on_load_changed)

        self._placeholder.set_visible(False)
        self.append(view)
        self._view = view
        return view

    def _on_decide_policy(self, _view, decision, decision_type) -> bool:
        if decision_type == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            action = decision.get_navigation_action()
            if action.is_user_gesture():
                uri = action.get_request().get_uri()
                if uri.startswith(("http://", "https://", "mailto:")):
                    Gtk.UriLauncher.new(uri).launch(self.get_root(), None, None, None)
                    return True
                if uri.startswith("file://"):
                    return True
        return False

    def _on_load_changed(self, view, event) -> None:
        if event == WebKit.LoadEvent.FINISHED:
            # HTML 原文 / 纯文本预览不注入 ready 脚本消息，加载完成即为就绪
            if not self._ready:
                self._on_ready(None, None)
            elif self._scroll > 0:
                self._restore_scroll()

    def _restore_scroll(self) -> None:
        if self._view is None:
            return
        self._view.evaluate_javascript(
            f"window.scrollTo(0, {self._scroll});", -1, None, None, None, None, None
        )

    def set_code_block_wrap(self, on: bool) -> None:
        """代码块自动换行全局默认（1.18.43，设置「编辑与滚动」）。

        - 换 START 级 UserScript（window.__gsCodeWrap），后续每次文档加载
          由块工具条 enhance() 据此设初始折行态；
        - 同时即时作用当前页面：已增强的 pre 同步改 white-space 与按钮态。
        """
        on = bool(on)
        self._code_block_wrap = on
        view = self._view
        if view is None:
            return
        ucm = view.get_user_content_manager()
        if self._code_wrap_script is not None:
            ucm.remove_script(self._code_wrap_script)
        self._code_wrap_script = WebKit.UserScript.new(
            f"window.__gsCodeWrap={'true' if on else 'false'};",
            WebKit.UserContentInjectedFrames.ALL_FRAMES,
            WebKit.UserScriptInjectionTime.START,
            None,
            None,
        )
        ucm.add_script(self._code_wrap_script)
        ws = "'pre-wrap'" if on else "''"
        view.evaluate_javascript(
            "(function(){window.__gsCodeWrap=" + ("true" if on else "false") + ";"
            "var pres=document.querySelectorAll('.gs-blockwrap > pre');"
            "for(var i=0;i<pres.length;i++){var p=pres[i];"
            "var bar=p.parentNode?p.parentNode.firstChild:null;"
            "var b=bar&&bar.classList&&bar.classList.contains('gs-blockbtns')"
            "?bar.firstElementChild:null;"
            "if(!b||b.textContent!=='换行')continue;"
            "p.style.whiteSpace=" + ws + ";"
            "b.classList.toggle('gs-blk-on'," + ("true" if on else "false") + ");}})()",
            -1, None, None, None, None, None,
        )

    def _on_ready(self, _manager, _result) -> None:
        self._ready = True
        self._restore_scroll()
        self._apply_pending_heading()
        self.emit("rendered")

    def _on_fold_state_message(self, _manager, value) -> None:
        """预览折叠单元计数上报（1.18.49）。"""
        try:
            payload = json.loads(value.to_string())
            self._fold_count = int(payload.get("count", 0))
        except Exception:  # noqa: BLE001 - 非法报文直接丢弃
            return
        self.emit("fold-changed")

    def fold_all(self, on: bool) -> None:
        """一键折叠/展开预览页全部代码块与标题段落（1.18.49）。"""
        if self._view is None:
            return
        self._view.evaluate_javascript(
            "if(window.__gsFoldAll)window.__gsFoldAll(" + ("true" if on else "false") + ");",
            -1, None, None, None, None, None,
        )

    def has_folds(self) -> bool:
        return self._fold_count > 0

    def _on_block_copy_message(self, _manager, value) -> None:
        """预览块「复制」按钮回传：无格式纯文本 → 系统 Clipboard（text/plain）。"""
        try:
            payload = json.loads(value.to_string())
        except Exception:  # noqa: BLE001 - 非法报文直接丢弃
            return
        text = payload.get("text")
        if not isinstance(text, str) or not text:
            return
        display = Gdk.Display.get_default()
        if display is None:
            return
        clipboard = display.get_clipboard()
        provider = Gdk.ContentProvider.new_for_bytes(
            "text/plain;charset=utf-8", GLib.Bytes.new(text.encode("utf-8"))
        )
        clipboard.set_content(provider)

    def _on_scroll_message(self, _manager, value) -> None:
        """预览滚动上报（rAF 节流）：解包后交 scroll_listener（分屏同步）。

        1.18.32 起报文含 prog（段内进度），listener 签名为 (idx, prog, frac)。
        """
        try:
            payload = json.loads(value.to_string())
        except Exception:  # noqa: BLE001 - 非法报文直接丢弃
            return
        listener = self.scroll_listener
        if listener is not None:
            listener(
                int(payload.get("idx", -1)),
                float(payload.get("prog", 0.0)),
                float(payload.get("frac", 0.0)),
            )

    def scroll_to_anchor_pos(self, idx: int, prog: float) -> None:
        """连续同步（1.18.32）：按「区段序号 + 段内进度」滚动预览。

        与编辑器侧 scrollsync.anchor_target 同式：预览目标 = 锚点 idx
        的文档坐标 + prog × 相邻锚点间距；末锚点之后按剩余可滚动距离
        归一。锚点表复用上报脚本的缓存（__gsSyncTops，含 scrollHeight
        变化时自动重建）；页面未就绪时静默跳过（渲染完成钩子会按光标
        重新对齐）。
        """
        if self._view is None or not self._ready:
            return
        idx = int(idx)
        prog = min(1.0, max(0.0, float(prog)))
        js = (
            "(function(){"
            "var dh=document.documentElement;"
            "var span=dh.scrollHeight-window.innerHeight;"
            "var tops=(window.__gsSyncTops?window.__gsSyncTops():null);"
            "if(tops===null){"
            "var nodes=document.querySelectorAll('h1,h2,h3,h4,h5,h6');"
            "tops=[];"
            "for(var i=0;i<nodes.length;i++){"
            "tops.push(nodes[i].getBoundingClientRect().top+window.scrollY);}}"
            "if(!tops.length){"
            "window.scrollTo(0,span*Math.max(0,Math.min(1," + repr(prog) + ")));"
            "return true;}"
            "var idx=" + str(idx) + ",prog=" + repr(prog) + ";"
            "var target;"
            "if(idx<0){target=tops[0]*prog;}"
            "else if(idx>=tops.length-1){"
            "var tail=Math.max(1,span-tops[tops.length-1]);"
            "target=Math.min(span,tops[tops.length-1]+prog*tail);}"
            "else{target=tops[idx]+prog*(tops[idx+1]-tops[idx]);}"
            # 程序性滚动锁：WebKit 合成器异步滚动会让一次 scrollTo 产生
            # 多条滞后 scroll 事件，逐帧上报会与 Python 侧回声抑制打架
            # （1.18.32 实测：抑制窗首条命中即清除，后续滞后帧漏过、反向
            # 纠Src形成拉扯）。锁内 send() 直接丢弃上报；连续源码拖动
            # 不断续期锁，停手 200ms 后恢复 genuine 用户滚动的上报。
            "window.__gsSyncLock=true;"
            "clearTimeout(window.__gsSyncLockT);"
            "window.__gsSyncLockT=setTimeout(function(){window.__gsSyncLock=false;},200);"
            "window.scrollTo(0,target);"
            "return true;})();"
        )
        self._view.evaluate_javascript(js, -1, None, None, None, None, None)

    def scroll_to_heading(self, index: int, *, title: str | None = None,
                          flash: bool = True) -> None:
        """滚动到指定标题（大纲点击）。优先按标题文字匹配 DOM，避免序号偏移；页面未就绪时挂起。"""
        self._pending_heading = index
        self._pending_heading_title = title
        # flash 状态必须随 pending 挂起：_apply_pending_heading 在页面未就绪
        # 时会延迟执行，否则延迟分支拿不到 flash（1.18.31 修复 NameError
        # 导致源码→预览方向整条死掉的缺陷）。
        self._pending_heading_flash = bool(flash)
        if not self._ready:
            self.keep_alive()
            return
        self._apply_pending_heading()

    def _apply_pending_heading(self) -> None:
        if self._pending_heading is None or self._view is None or not self._ready:
            return
        index = self._pending_heading
        title = getattr(self, "_pending_heading_title", None)
        flash = self._pending_heading_flash
        self._pending_heading = None
        self._pending_heading_title = None
        # HTML 原文未注入 gscratchpadScrollToHeading，故内联等价逻辑：
        # 先按标题文字精确匹配，匹配不到再回退 h1..h6 DOM 序号。
        # flash=False 用于分屏同步的连续跟随（不闪黄底）。
        js = (
            "(function(){"
            "const nodes=document.querySelectorAll('h1,h2,h3,h4,h5,h6');"
            "if(!nodes.length)return false;"
            "const want=" + json.dumps(title or "") + ";"
            "let el=null;"
            "if(want){for(const n of nodes){if(n.textContent.trim()===want){el=n;break;}}}"
            "if(!el)el=nodes[Math.max(0,Math.min(" + str(index) + ",nodes.length-1))];"
            "el.scrollIntoView({block:'start',behavior:'auto'});"
            +("" if flash else "return true;")
            + "el.style.transition='background-color .9s';"
            "const original=el.style.backgroundColor;"
            "el.style.backgroundColor='rgba(255, 200, 60, 0.28)';"
            "setTimeout(function(){el.style.backgroundColor=original;},700);"
            "return true;})();"
        )
        self._view.evaluate_javascript(js, -1, None, None, None, None, None)

    def scroll_to_fraction(self, frac: float) -> None:
        """按滚动比例定位（无标题文档的分屏同步兜底）。"""
        frac = min(1.0, max(0.0, frac))
        if self._view is None:
            return
        self._view.evaluate_javascript(
            f"window.scrollTo(0, (document.documentElement.scrollHeight"
            f"-window.innerHeight)*{frac});",
            -1, None, None, None, None, None,
        )

    # ------------------------------------------------------------ 内存回收

    def _on_map(self) -> None:
        self.keep_alive()

    def keep_alive(self) -> None:
        """预览重新可见：取消回收倒计时；若已被回收则重建视图并载入上次内容。"""
        self._disarm_release()
        if self._view is None and self._last_html is not None and self.get_mapped():
            view = self._ensure_view()
            self._ready = False
            view.load_html(self._last_html, self._last_base or self._src_uri)

    def schedule_release(self) -> None:
        """预览不再可见：开始空闲倒计时（外部显式调用，如切换标签）。"""
        self._arm_release()

    def _arm_release(self) -> None:
        """预览不可见时开始倒计时，到点销毁 WebView（进程随之退出）。"""
        if self._view is None or self._release_source is not None:
            return
        self._release_source = GLib.timeout_add_seconds(
            _idle_seconds(), self._on_release_timeout
        )

    def _disarm_release(self) -> None:
        if self._release_source is not None:
            GLib.source_remove(self._release_source)
            self._release_source = None

    def _on_release_timeout(self) -> bool:
        self._release_source = None
        self.release_view()
        return False

    def release_view(self) -> None:
        """销毁 WebView，释放 WebKitWebProcess；下次预览时按需重建。"""
        self._disarm_release()
        view = self._view
        if view is None:
            return
        self._view = None
        try:
            view.stop_loading()
        except Exception:  # noqa: BLE001 - 已销毁的视图无需处理
            pass
        try:
            self.remove(view)
        except Exception:  # noqa: BLE001
            pass
        self._placeholder.set_visible(True)

    @property
    def has_view(self) -> bool:
        return self._view is not None

    def release_pending(self) -> bool:
        """是否已进入空闲回收倒计时（供测试断言）。"""
        return self._release_source is not None

    # ------------------------------------------------------------------ 对外

    def set_dark(self, dark: bool) -> None:
        if dark != self._dark:
            self._dark = dark

    @property
    def dark(self) -> bool:
        return self._dark

    def render(self, text: str, fmt: str, *, force: bool = False,
               base_uri: str | None = None) -> None:
        """渲染文本。html 直接载入原文；代码类 format 走 Pygments 整篇高亮；
        md 按 Markdown；txt 及无 lexer 的格式按纯文本。"""
        if fmt == "html":
            # 用户自己写的完整 HTML：原文载入，不做任何加工
            html = text
        elif formats.lexer_for_format(fmt):
            html = markdown_render.render_code(
                text, formats.lexer_for_format(fmt), dark=self._dark
            )
        elif fmt == "md":
            html = markdown_render.render_document(text, dark=self._dark)
        else:
            body = f"<pre style='white-space:pre-wrap;font-family:inherit'>{_escape(text)}</pre>"
            html = markdown_render.wrap_plain(body, dark=self._dark)

        self._last_html = html
        self._last_base = base_uri or self._src_uri

        if not self.get_mapped():
            # 面板当前不可见（标签切走了 / 已切到源码模式）：只缓存内容，
            # 不创建也不刷新 WebView；重新可见时由 map/keep_alive 载入。
            # 这样后台标签的延迟刷新不会把刚回收的进程又拉起来。
            if self._view is not None:
                self._arm_release()
            return

        self._disarm_release()
        view = self._ensure_view()
        # 记录滚动位置，避免每次重新加载跳回顶部；新页面 ready 前大纲滚动先挂起
        self._ready = False
        view.evaluate_javascript(
            "window.scrollY", -1, None, None, None, self._on_scroll_read, None
        )
        view.load_html(html, self._last_base)

    def _on_scroll_read(self, view, result, _data) -> None:
        try:
            value = view.evaluate_javascript_finish(result)
            if value is not None and not value.is_undefined() and not value.is_null():
                self._scroll = float(value.to_double())
        except GLib.Error:
            self._scroll = 0.0

    def scroll_to_top(self) -> None:
        self._scroll = 0.0
        if self._view is None:
            return
        # 平滑滚动（与源码视口补间一致的观感）
        self._view.evaluate_javascript(
            "window.scrollTo({top: 0, behavior: 'smooth'});",
            -1, None, None, None, None, None,
        )


def _escape(text: str) -> str:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )
