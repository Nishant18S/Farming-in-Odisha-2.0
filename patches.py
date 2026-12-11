#!/usr/bin/env python3
"""Patches index.html so a pass is only issued after the sheet confirms the save.
Usage: put this file next to index.html, then run:  python patch_index.py
A backup is saved as index.backup.html."""
import re, shutil, sys, os
path = sys.argv[1] if len(sys.argv) > 1 else "index.html"
if not os.path.exists(path): sys.exit("index.html not found next to this script.")
s = open(path, encoding="utf-8").read()
if "_pendingId" in s: sys.exit("Already patched. Nothing to do.")

# 1) retry-safe ID
a = "var rec={id:newRegId(),"
if s.count(a) != 1: sys.exit("Could not find the 'var rec=' line (expected exactly 1). No changes made.")
s = s.replace(a, "window._pendingId=window._pendingId||newRegId();\n  var rec={id:window._pendingId,")

# 2) wait for the server's answer
pat = re.compile(r"fetch\(REG_URL,\{method:'POST',body:body,mode:'no-cors'\}\).*?\.then\(function\(\)\{rbtn\.disabled=false;rbtn\.classList\.remove\('busy'\)\}\);", re.S)
if len(pat.findall(s)) != 1: sys.exit("Could not find the registration fetch block (expected exactly 1). No changes made.")
new = """fetch(REG_URL,{method:'POST',body:body})
   .then(function(r){return r.json()})
   .then(function(j){
     if(!j||!j.ok)throw new Error((j&&j.error)||'server did not confirm');
     rec.id=j.id;window._pendingId=null;
     savePass(rec);rf.reset();syncCategory();showPass(rec);bumpCounts(rec);
   })
   .catch(function(e){
     regErr('Your registration was NOT saved, so no pass was issued. Please try again or call +91 94370 03344. ('+e.message+')');
   })
   .then(function(){rbtn.disabled=false;rbtn.classList.remove('busy')});"""
s = pat.sub(lambda m: new, s)

shutil.copy(path, "index.backup.html")
open(path, "w", encoding="utf-8").write(s)
print("Done. index.html patched (backup: index.backup.html).")