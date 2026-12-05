"""Send jobs/latest.md to Telegram (split into <=4000-character parts). Run by .github/workflows/jobs.yml."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import power4

text = open(os.path.join(os.path.dirname(__file__), "latest.md"), encoding="utf-8").read().strip()
if not text:
    print("nothing to send"); sys.exit(0)
parts, cur = [], ""
for line in text.splitlines(keepends=True):
    if len(cur) + len(line) > 4000:
        parts.append(cur); cur = ""
    cur += line
if cur: parts.append(cur)
ok = all(power4.telegram(p) for p in parts)
sys.exit(0 if ok else 1)
