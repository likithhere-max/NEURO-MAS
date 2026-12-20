import json, re, sys
raw = json.load(open(sys.argv[1]))["result"]
m = re.findall(r"<untrusted-data-[^>]+>\s*(\[.*?)\s*</untrusted-data", raw, re.S)
cur = json.loads(m[-1])[0]["data"]
exp = json.load(open("/home/claude/nc/p11int/backup_audit/backup_export.UNTOUCHED.json"))
canon = lambda r: json.dumps(r, sort_keys=True)
ok = True
for t in sorted(k for k in cur):
    e = exp.get(t, [])
    keys = set().union(*[r.keys() for r in e]) if e else set()
    c = [{k: v for k, v in r.items() if k in keys} for r in cur[t]]
    added = sorted(set().union(*[r.keys() for r in cur[t]]) - keys) if cur[t] else []
    same = sorted(map(canon, c)) == sorted(map(canon, e))
    ok &= same
    print(f"{'SAME' if same else 'DIFF'} {t}: {len(cur[t])} rows (backup {len(e)}); new columns ignored: {added}")
    if not same:
        for a, b in zip(sorted(map(canon, c)), sorted(map(canon, e))):
            if a != b: print("   now:", a[:300]); print("   bak:", b[:300]); break
print("ALL ORIGINAL ROWS AND VALUES UNCHANGED" if ok else "DIFFERENCES FOUND")
