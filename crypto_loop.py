"""
Keeps the crypto bot (BTC, ETH) running 24/7 on GitHub Actions: checks every 5 minutes and saves
docs/btc and docs/eth status. Before GitHub's 6-hour job limit it starts its own next run, so the chain continues.
"""
import os, sys, time, json, subprocess, urllib.request, datetime as dt
import crypto_bot, power4, importlib

IST = power4.IST
JOB_LIMIT = 5 * 3600 + 40 * 60           # hand over before GitHub's 6 h limit
OPEN, CLOSE = (9, 10), (23, 40)

def now(): return dt.datetime.now(IST)

def in_session(t): return True                 # crypto never closes

def next_open(t):
    d = t
    while True:
        cand = d.replace(hour=OPEN[0], minute=OPEN[1], second=0, microsecond=0)
        if cand > t and cand.weekday() < 5: return cand
        d = (d + dt.timedelta(days=1)).replace(hour=0, minute=0)

def git(*a):
    return subprocess.run(["git", *a], capture_output=True, text=True)

def save_status():
    git("add", "docs/btc/status.json", "docs/eth/status.json")
    if git("diff", "--cached", "--quiet").returncode != 0:
        git("commit", "-q", "-m", "Crypto status update")
        for _ in range(3):
            git("pull", "--rebase", "-q", "origin", "main")
            if git("push", "-q", "origin", "HEAD:main").returncode == 0: return
            time.sleep(5)
        print("status push failed", file=sys.stderr)

def dispatch_next():
    repo, tok = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not repo or not tok:
        print("no GITHUB_TOKEN - cannot chain"); return
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/workflows/crypto.yml/dispatches",
        data=json.dumps({"ref": "main", "inputs": {"mode": "loop"}}).encode(), method="POST",
        headers={"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json"})
    try:
        urllib.request.urlopen(req, timeout=30).read(); print("next run requested")
    except Exception as e:
        print("dispatch failed:", e, file=sys.stderr)

def main():
    start = time.time()
    while time.time() - start < JOB_LIMIT:
        t = now()
        if in_session(t):
            try:
                git("pull", "--rebase", "-q", "origin", "main")   # pick up code updates without a restart
                importlib.reload(power4); importlib.reload(crypto_bot)
                crypto_bot.main()
                save_status()
            except SystemExit as e:
                print("check skipped:", e, file=sys.stderr)
            except Exception as e:
                print("check failed:", e, file=sys.stderr)
            t = now()
            nxt = (t + dt.timedelta(minutes=5)).replace(second=40, microsecond=0)
            nxt = nxt.replace(minute=(nxt.minute // 5) * 5)
            if nxt <= t: nxt += dt.timedelta(minutes=5)
            wait = (nxt - t).total_seconds()
        else:
            wait = (next_open(t) - t).total_seconds()
            print(f"{t:%a %H:%M} IST - market closed, next session {next_open(t):%a %d %b %H:%M}")
        left = JOB_LIMIT - (time.time() - start)
        if left <= 0: break
        time.sleep(max(5, min(wait, left)))
    dispatch_next()

if __name__ == "__main__":
    main()
