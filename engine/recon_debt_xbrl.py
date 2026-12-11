"""Throwaway recon: download the XBRL instance of a company's last 3 10-Ks so we can see how debt is tagged.
Usage: python3 recon_debt_xbrl.py BBWI   (needs data/BBWI.json from pull_sec_data.py)"""
import json, os, sys, time, urllib.request
from pull_sec_data import H

t = sys.argv[1].upper()
raw = json.load(open(f"data/{t}.json"))
tenks = sorted([f for f in raw["filings"] if f["form"] == "10-K"], key=lambda f: f["filed"])[-3:]
os.makedirs("data/xbrl", exist_ok=True)
for f in tenks:
    base = f["index_url"].rstrip("/") + "/"
    idx = json.loads(urllib.request.urlopen(urllib.request.Request(base + "index.json", headers={"User-Agent": H["User-Agent"]})).read())
    names = [i["name"] for i in idx["directory"]["item"]]
    inst = [n for n in names if n.endswith("_htm.xml")] or [n for n in names if n.endswith(".xml") and not n.startswith(("FilingSummary", "Financial_Report")) and "_" not in n]
    if not inst:
        print(f["filed"], "no instance file found; files:", names[:20]); continue
    time.sleep(0.2)
    data = urllib.request.urlopen(urllib.request.Request(base + inst[0], headers={"User-Agent": H["User-Agent"]})).read()
    out = f"data/xbrl/{t}_{f['report_date']}.xml"
    open(out, "wb").write(data)
    print("saved", out, len(data), "bytes")
