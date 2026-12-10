import sys, io
path = sys.argv[1] if len(sys.argv) > 1 else "index.html"
src = io.open(path, encoding="utf-8", newline=None).read()
io.open(path + ".bak", "w", encoding="utf-8", newline="\n").write(src)

CSS = r"""
/* brochure dropdown */
.dd{position:relative;display:inline-block}
.dd .chv{transform:rotate(90deg);transition:transform .25s}
.dd.open .chv,.dd.open .dd-btn:hover .chv{transform:rotate(-90deg)}
.dd-btn:hover .chv{transform:rotate(90deg)}
.dd-menu{position:absolute;left:0;top:calc(100% + 8px);min-width:240px;z-index:40;background:#fff;border:1px solid var(--line);border-radius:16px;box-shadow:0 20px 44px rgba(15,61,34,.2);padding:6px;display:none}
.dd.open .dd-menu{display:block;animation:regin .2s ease-out}
.dd-menu>*{display:flex;align-items:center;gap:10px;width:100%;padding:12px 14px;border:0;border-radius:10px;background:none;font:inherit;font-size:.92rem;font-weight:600;color:var(--gd);text-decoration:none;cursor:pointer;text-align:left}
.dd-menu>*:hover,.dd-menu>*:focus-visible{background:var(--bg2);outline:0}
.dd-menu .i{color:var(--g1)}
/* dropdown fixes: hero opens upward, hover bridge */
.hero .dd-menu{top:auto;bottom:calc(100% + 8px)}
.hero .dd{z-index:50}
.hero .cta,.hero .cta-sub{position:relative;z-index:5}
.dd-menu:before{content:"";position:absolute;left:0;right:0;top:-12px;height:12px}
.hero .dd-menu:before{top:auto;bottom:-12px}
/* PDF reader */
.pdfv{position:fixed;inset:0;z-index:130;display:none;flex-direction:column;background:rgba(10,30,18,.94);backdrop-filter:blur(4px)}
.pdfv.open{display:flex}
.pdfv-bar{display:flex;align-items:center;gap:10px;padding:10px max(14px,env(safe-area-inset-right)) 10px max(14px,env(safe-area-inset-left));padding-top:max(10px,env(safe-area-inset-top));background:var(--gd);color:#fff}
.pdfv-bar h3{font-size:.98rem;flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pdfv-bar small{font-size:.78rem;color:#cfe6d3;font-variant-numeric:tabular-nums;white-space:nowrap}
.pdfv-bar .pb{display:inline-flex;align-items:center;justify-content:center;gap:6px;min-width:40px;height:40px;padding:0 12px;border:0;border-radius:12px;background:rgba(255,255,255,.14);color:#fff;font:inherit;font-weight:700;font-size:.85rem;text-decoration:none;cursor:pointer}
.pdfv-bar .pb:hover{background:#fff;color:var(--gd)}
.pdfv-body{flex:1;overflow:auto;-webkit-overflow-scrolling:touch;padding:14px 10px calc(24px + env(safe-area-inset-bottom));text-align:center}
.pdfv-body canvas{display:block;margin:0 auto 14px;max-width:none;background:#fff;border-radius:6px;box-shadow:0 10px 30px rgba(0,0,0,.35)}
.pdfv-msg{color:#e3f2e6;padding:40px 16px;font-size:.95rem}
.pdfv-msg a{color:#ffb35c;font-weight:700}
@media(max-width:600px){
 .dd,.dd .dd-btn{width:100%}
 .dd-menu,.hero .dd-menu{left:0;right:0}
 .pdfv-bar{gap:6px}
 .pdfv-bar .lbl{display:none}
 .pdfv-body{padding:10px 6px 24px}
}
"""

def DD(cls):
    return ('<div class="dd"><button type="button" class="btn %s dd-btn" aria-haspopup="menu" aria-expanded="false">'
    '<svg class="i"><use href="#i-file"/></svg> %s <svg class="i chv"><use href="#i-chev"/></svg></button>'
    '<div class="dd-menu" role="menu"><button type="button" role="menuitem" data-pdf-open><svg class="i"><use href="#i-eye"/></svg> View brochure</button>'
    '<a role="menuitem" href="assets/farming-in-odisha-2-0-brochure.pdf" download><svg class="i"><use href="#i-dl"/></svg> Download PDF</a></div></div>') % (
    cls, "Brochure" if cls == "btn-ghost" else "Event brochure")

MODAL = r"""<div class="pdfv" id="pdfv" role="dialog" aria-modal="true" aria-label="Brochure viewer">
 <div class="pdfv-bar">
  <h3>Event brochure</h3>
  <small id="pdfPg"></small>
  <button type="button" class="pb" id="pdfOut" aria-label="Zoom out">&minus;</button>
  <button type="button" class="pb" id="pdfIn" aria-label="Zoom in">+</button>
  <a class="pb" href="assets/farming-in-odisha-2-0-brochure.pdf" download aria-label="Download"><svg class="i"><use href="#i-dl"/></svg><span class="lbl">Download</span></a>
  <button type="button" class="pb" id="pdfClose" aria-label="Close"><svg class="i"><use href="#i-x"/></svg></button>
 </div>
 <div class="pdfv-body" id="pdfBody"></div>
</div>
"""

JS = r"""
 // ---------- brochure dropdown + PDF reader ----------
 var PDF_URL='assets/farming-in-odisha-2-0-brochure.pdf',
     PDFJS='https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js',
     PDFW='https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js',
     pv=$('#pdfv'),pbody=$('#pdfBody'),ppg=$('#pdfPg'),pdoc=null,pzoom=1,ptoken=0,prt;
 function closeDD(){$$('.dd.open').forEach(function(d){d.classList.remove('open');$('.dd-btn',d).setAttribute('aria-expanded','false')})}
 $$('.dd-btn').forEach(function(b){b.addEventListener('click',function(e){
  e.stopPropagation();var d=b.parentNode,o=!d.classList.contains('open');closeDD();
  if(o){d.classList.add('open');b.setAttribute('aria-expanded','true')}})});
 document.addEventListener('click',function(e){if(!e.target.closest('.dd'))closeDD()});
 $$('.dd-menu a').forEach(function(a){a.addEventListener('click',closeDD)});
 // open on hover for mouse devices, tap/click for touch
 var hov=window.matchMedia('(hover:hover) and (pointer:fine)');
 $$('.dd').forEach(function(d){
  var b=$('.dd-btn',d),tm;
  function show(){closeDD();d.classList.add('open');b.setAttribute('aria-expanded','true')}
  d.addEventListener('mouseenter',function(){if(!hov.matches)return;clearTimeout(tm);show()});
  d.addEventListener('mouseleave',function(){if(!hov.matches)return;tm=setTimeout(closeDD,180)});
  b.addEventListener('click',function(e){if(!hov.matches)return;e.stopImmediatePropagation();e.stopPropagation();show()},true);
 });
 function pdfMsg(){pbody.innerHTML='<div class="pdfv-msg">Could not display the brochure here. <a href="'+PDF_URL+'" target="_blank" rel="noopener">Open the PDF</a> or <a href="'+PDF_URL+'" download>download it</a>.</div>'}
 function loadPdfJs(){return new Promise(function(res,rej){
  if(window.pdfjsLib)return res();
  var s=document.createElement('script');s.src=PDFJS;s.onload=res;s.onerror=rej;document.head.appendChild(s)})}
 function renderPdf(){
  if(!pdoc)return;var tk=++ptoken;pbody.innerHTML='';
  var w=Math.min(pbody.clientWidth-(window.innerWidth<600?12:28),900)*pzoom,dpr=Math.min(window.devicePixelRatio||1,2),np=pdoc.numPages;
  ppg.textContent=np+(np>1?' pages':' page');
  (function next(i){
   if(i>np||tk!==ptoken)return;
   pdoc.getPage(i).then(function(pg){
    var v1=pg.getViewport({scale:1}),sc=w/v1.width,v=pg.getViewport({scale:sc*dpr}),c=document.createElement('canvas');
    c.width=v.width;c.height=v.height;c.style.width=(v.width/dpr)+'px';c.style.height=(v.height/dpr)+'px';
    pbody.appendChild(c);
    return pg.render({canvasContext:c.getContext('2d'),viewport:v}).promise.then(function(){next(i+1)})
   }).catch(function(){if(i===1)pdfMsg()})
  })(1)}
 function openPdf(){
  pv.classList.add('open');document.body.classList.add('modal-open');closeDD();n.classList.remove('open');t.setAttribute('aria-expanded','false');
  if(pdoc){renderPdf();return}
  pbody.innerHTML='<div class="pdfv-msg">Loading brochure…</div>';
  loadPdfJs().then(function(){
   pdfjsLib.GlobalWorkerOptions.workerSrc=PDFW;
   return pdfjsLib.getDocument(PDF_URL).promise}).then(function(d){pdoc=d;renderPdf()}).catch(pdfMsg)}
 function closePdf(){ptoken++;pv.classList.remove('open');document.body.classList.remove('modal-open')}
 $$('[data-pdf-open]').forEach(function(b){b.addEventListener('click',openPdf)});
 $('#pdfClose').addEventListener('click',closePdf);
 $('#pdfIn').addEventListener('click',function(){pzoom=Math.min(2.5,pzoom+.25);renderPdf()});
 $('#pdfOut').addEventListener('click',function(){pzoom=Math.max(.5,pzoom-.25);renderPdf()});
 document.addEventListener('keydown',function(e){if(e.key==='Escape'){closeDD();if(pv.classList.contains('open'))closePdf()}});
 window.addEventListener('resize',function(){clearTimeout(prt);prt=setTimeout(function(){if(pv.classList.contains('open'))renderPdf()},250)});
"""

def swap(s, old, new, label):
    if s.count(old) != 1:
        sys.exit("Anchor not found exactly once: " + label)
    return s.replace(old, new)

PDF = 'href="assets/farming-in-odisha-2-0-brochure.pdf"'
src = swap(src, "</style>\n</head>", CSS + "</style>\n</head>", "css")
src = swap(src, '<a class="btn btn-ghost" ' + PDF + ' target="_blank" rel="noopener"><svg class="i"><use href="#i-dl"/></svg> Download brochure</a>', DD("btn-ghost"), "hero button")
src = swap(src, '<a class="btn btn-primary" ' + PDF + ' download><svg class="i"><use href="#i-dl"/></svg> Download brochure (PDF)</a>', DD("btn-primary"), "brochure section button")
src = swap(src, '<div class="lb" id="lb"', MODAL + '<div class="lb" id="lb"', "modal")
src = swap(src, "})();\n</script>\n</body>", JS + "})();\n</script>\n</body>", "javascript")

io.open(path, "w", encoding="utf-8", newline="\n").write(src)
print("Done. Updated", path, "(backup:", path + ".bak)")