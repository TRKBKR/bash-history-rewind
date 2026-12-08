#!/usr/bin/env python3
"""
BASH REWIND 2026 - your shell history, but make it a Spotify Wrapped meme.

Usage:
    python3 bash_rewind.py                  # auto-detects ~/.zsh_history or ~/.bash_history
    python3 bash_rewind.py -f ~/.bash_history
    python3 bash_rewind.py --year 2026      # only count commands from 2026 (needs timestamps)
    python3 bash_rewind.py --html rewind.html   # also write a shareable HTML card page
    python3 bash_rewind.py --fast           # no typing delays / slide pauses

Tip for bash users: add `export HISTTIMEFORMAT="%F %T "` to ~/.bashrc so future
history has timestamps (needed for hour/day stats).

Nothing leaves your machine. It only reads the file you point it at.
"""
import argparse
import html
import os
import re
import shlex
import sys
import time
from collections import Counter
from datetime import datetime

# ----------------------------- parsing ------------------------------------

ZSH_RE = re.compile(r"^: (\d+):\d+;(.*)$")


def parse_history(path):
    """Return list of (timestamp|None, command). Handles zsh extended + bash #epoch."""
    entries = []
    pending_ts = None
    with open(path, "r", errors="replace") as fh:
        buf = None  # multi-line zsh commands end lines with backslash
        for raw in fh:
            line = raw.rstrip("\n")
            if buf is not None:
                buf[1] += "\n" + line
                if not line.endswith("\\"):
                    entries.append((buf[0], buf[1]))
                    buf = None
                continue
            m = ZSH_RE.match(line)
            if m:
                ts, cmd = int(m.group(1)), m.group(2)
                if cmd.endswith("\\"):
                    buf = [ts, cmd]
                else:
                    entries.append((ts, cmd))
                continue
            if re.fullmatch(r"#\d{9,11}", line):  # bash timestamp line
                pending_ts = int(line[1:])
                continue
            if line.strip():
                entries.append((pending_ts, line))
                pending_ts = None
    return entries


def find_history():
    home = os.path.expanduser("~")
    for name in (".zsh_history", ".bash_history", ".local/share/fish/fish_history"):
        p = os.path.join(home, name)
        if os.path.exists(p):
            return p
    return None


def base_cmd(cmd):
    """First real word of a command, skipping sudo/env vars/time."""
    try:
        parts = shlex.split(cmd, posix=True)
    except ValueError:
        parts = cmd.split()
    for p in parts:
        if "=" in p and not p.startswith("-") and p.split("=")[0].isidentifier():
            continue
        if p in ("sudo", "time", "nohup", "command", "builtin", "doas"):
            continue
        return os.path.basename(p)
    return ""


# ----------------------------- stats --------------------------------------

TYPOS = {
    "gti": "git", "got": "git", "gi": "git", "sl": "ls", "l": "ls", "lss": "ls",
    "claer": "clear", "clea": "clear", "celar": "clear", "grpe": "grep",
    "pythno": "python", "pyhton": "python", "cd..": "cd ..", "suod": "sudo",
    "sudp": "sudo", "dc": "cd", "ks": "ls", "mkdr": "mkdir", "nmp": "npm",
    "dokcer": "docker", "ndoe": "node", "vmi": "vim", "mvi": "vim",
}


def analyze(entries):
    cmds = [c for _, c in entries]
    bases = [base_cmd(c) for c in cmds]
    bases_nz = [b for b in bases if b]
    top = Counter(bases_nz).most_common(5)
    typo_counter = Counter(b for b in bases_nz if b in TYPOS)

    def count(pred):
        return sum(1 for c in cmds if pred(c))

    ts = [t for t, _ in entries if t]
    hours = Counter(datetime.fromtimestamp(t).hour for t in ts)
    days = Counter(datetime.fromtimestamp(t).date() for t in ts)
    weekdays = Counter(datetime.fromtimestamp(t).strftime("%A") for t in ts)

    # longest streak of consecutive active days
    streak = best = 0
    prev = None
    for d in sorted(days):
        streak = streak + 1 if prev and (d - prev).days == 1 else 1
        best = max(best, streak)
        prev = d

    longest = max(cmds, key=len) if cmds else ""
    return {
        "total": len(cmds),
        "unique": len(set(cmds)),
        "top": top,
        "typos": typo_counter.most_common(3),
        "typo_total": sum(typo_counter.values()),
        "sudo": count(lambda c: re.match(r"\s*sudo\b", c) is not None),
        "git": count(lambda c: base_cmd(c) == "git"),
        "git_push": count(lambda c: re.search(r"\bgit\s+push\b", c) is not None),
        "force_push": count(lambda c: re.search(r"git\s+push.*(--force|-f\b)", c) is not None),
        "commit_wip": count(lambda c: re.search(r"git\s+commit.*-m\s+['\"]?(wip|fix|asdf|test|\.|stuff|update)['\"]?\s*$", c, re.I) is not None),
        "rm_rf": count(lambda c: re.search(r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f|\brm\s+-[a-zA-Z]*f[a-zA-Z]*r", c) is not None),
        "chmod777": count(lambda c: "chmod 777" in c or "chmod -R 777" in c),
        "clear": count(lambda c: c.strip() in ("clear", "cls", "reset")),
        "ls": count(lambda c: base_cmd(c) in ("ls", "ll", "la", "exa", "eza")),
        "cd": count(lambda c: base_cmd(c) == "cd"),
        "vim": count(lambda c: base_cmd(c) in ("vim", "vi", "nvim")),
        "exit_vim": count(lambda c: c.strip() in (":q", ":wq", ":q!", ":wq!", ":x")),
        "stackoverflow": count(lambda c: "stackoverflow" in c.lower()),
        "curl_pipe_sh": count(lambda c: re.search(r"curl.*\|\s*(sudo\s+)?(ba|z)?sh", c) is not None),
        "ai": count(lambda c: base_cmd(c) in ("claude", "aider", "ollama", "gemini", "codex")),
        "docker": count(lambda c: base_cmd(c) in ("docker", "docker-compose", "podman")),
        "history_cmd": count(lambda c: base_cmd(c) == "history"),
        "ctrl_c_ish": count(lambda c: base_cmd(c) in ("killall", "pkill", "kill")),
        "longest": longest,
        "has_ts": bool(ts),
        "peak_hour": hours.most_common(1)[0][0] if hours else None,
        "night_pct": (sum(v for h, v in hours.items() if h < 5 or h >= 23) / len(ts) * 100) if ts else 0,
        "active_days": len(days),
        "busiest_day": days.most_common(1)[0] if days else None,
        "busiest_weekday": weekdays.most_common(1)[0][0] if weekdays else None,
        "streak": best,
    }


def persona(s):
    if s["total"] and s["rm_rf"] > 20:
        return "The Chaos Goblin", "🗑️", "You rm -rf first and ask questions in the postmortem."
    if s["sudo"] / max(s["total"], 1) > 0.15:
        return "The Sudo Addict", "👑", "You don't have permission issues. Permission has YOU issues."
    if s["typo_total"] > 50:
        return "The Fat-Finger Poet", "🫠", "Your keyboard and your brain are in a toxic relationship."
    if s["night_pct"] > 40:
        return "The 3AM Goblin", "🦉", "Production breaks at night because you're awake."
    if s["force_push"] > 10:
        return "The Force-Push Menace", "💣", "Your teammates have a group chat about you."
    if s["docker"] / max(s["total"], 1) > 0.1:
        return "The Container Hoarder", "🐳", "It works on your machine. And in 40 other machines."
    if s["vim"] > 100:
        return "The Vim Hostage", "🔒", "Nobody knows if you're coding or just trapped."
    if s["git"] / max(s["total"], 1) > 0.25:
        return "The Commit Machine", "🌳", "Your commit messages? 'fix'. 'fix2'. 'fix FINAL'."
    return "The Terminal Wanderer", "🧭", "cd, ls, cd, ls... where are you even going?"


def terminal_age(s):
    # pure joke metric
    age = 18 + (s["rm_rf"] * 0.5) + (s["typo_total"] * 0.05) + (s["vim"] * 0.02)
    return min(int(age), 99)


def slides(s, who):
    """Build slides as (title, big, sub) triples. Shared by terminal + HTML."""
    out = []
    out.append(("BASH REWIND 2026", "🎧", f"You ran {s['total']:,} commands.\nThat's a lot of 'it works on my machine'."))

    if s["top"]:
        name, n = s["top"][0]
        roast = {
            "git": "Version control? More like version obsession.",
            "cd": "You spent the year walking in circles.",
            "ls": "Still looking for the file. Still not there.",
            "docker": "You live in containers. Rent is cheap, at least.",
            "python": "import antigravity (didn't help)",
            "python3": "import antigravity (didn't help)",
            "npm": "node_modules weighs more than your soul.",
            "vim": "Have you tried leaving? Asking for you.",
            "ssh": "Touching grass, but remotely.",
            "claude": "Ok but who's writing the code, you or me?",
        }.get(name, "A bold choice. We respect it.")
        out.append(("YOUR #1 COMMAND", name, f"{n:,} plays. {roast}"))
        rest = " · ".join(f"{i+2}. {b} ({c:,})" for i, (b, c) in enumerate(s["top"][1:]))
        if rest:
            out.append(("YOUR TOP 5 'ARTISTS'", " ".join(b for b, _ in s["top"]), rest))

    out.append(("SUDO ENERGY", f"{s['sudo']:,}", "times you begged the computer for permission.\nNo means no. Unless sudo."))

    if s["typo_total"]:
        t = ", ".join(f"'{k}' ({v}x)" for k, v in s["typos"])
        out.append(("TYPO OF THE YEAR", f"{s['typo_total']:,}", f"fat-finger incidents. Hall of fame: {t}"))

    if s["has_ts"] and s["peak_hour"] is not None:
        h = s["peak_hour"]
        label = f"{h:02d}:00"
        vibe = "Go to bed." if (h < 5 or h >= 23) else ("Respect the grind." if 5 <= h < 9 else "Productive. Suspicious.")
        out.append(("PEAK LISTENING HOUR", label, f"{s['night_pct']:.0f}% of your commands happened after 11pm. {vibe}"))
        if s["busiest_day"]:
            d, n = s["busiest_day"]
            out.append(("BIGGEST BINGE", d.strftime("%b %d"), f"{n:,} commands in ONE day. Hope that was a deadline."))
        out.append(("STREAK", f"{s['streak']} days", f"in a row. {s['active_days']} active days total. Busiest: {s['busiest_weekday']}s."))

    if s["git_push"]:
        extra = f" {s['force_push']} were --force. Your team knows." if s["force_push"] else ""
        out.append(("GIT PUSH ENJOYER", f"{s['git_push']:,}", f"pushes to main(ish).{extra}"))

    chaos = []
    if s["rm_rf"]: chaos.append(f"💀 rm -rf: {s['rm_rf']}x")
    if s["chmod777"]: chaos.append(f"🔓 chmod 777: {s['chmod777']}x")
    if s["curl_pipe_sh"]: chaos.append(f"🎲 curl | sh: {s['curl_pipe_sh']}x")
    if s["clear"]: chaos.append(f"🧼 clear: {s['clear']}x (hiding evidence)")
    if s["exit_vim"]: chaos.append(f"😵 typed ':q' in the shell: {s['exit_vim']}x")
    if s["ai"]: chaos.append(f"🤖 asked an AI: {s['ai']}x")
    if chaos:
        out.append(("CRIMES AGAINST THE FILESYSTEM", "🚨", "\n".join(chaos)))

    out.append(("LONGEST COMMAND", f"{len(s['longest'])} chars", (s["longest"][:140] + "…") if len(s["longest"]) > 140 else s["longest"]))
    out.append(("YOUR TERMINAL AGE", f"{terminal_age(s)}", "Based on scientifically meaningless data."))
    name, emoji, line = who
    out.append(("YOUR 2026 PERSONA", f"{emoji} {name}", line))
    out.append(("SEE YOU IN 2027", "exit", "Press Ctrl+D to leave. Or just close the tab like everyone else."))
    return out


# ----------------------------- terminal output ----------------------------

C = {"r": "\033[0m", "b": "\033[1m", "d": "\033[2m"}
PALETTE = [35, 36, 33, 32, 31, 34, 95, 96]


def color(i):
    return f"\033[{PALETTE[i % len(PALETTE)]}m"


def render_terminal(sl, fast):
    width = 62
    for i, (title, big, sub) in enumerate(sl):
        col = color(i)
        os.system("cls" if os.name == "nt" else "clear")
        print(col + "█" * width + C["r"])
        print(f"{col}{C['b']}  {title}{C['r']}")
        print(col + "█" * width + C["r"])
        print("\n")
        print(f"{col}{C['b']}    {big}{C['r']}\n")
        for line in sub.split("\n"):
            print(f"    {line}")
        print("\n" * 2)
        print(f"{C['d']}  [{i+1}/{len(sl)}]  BASH REWIND 2026{C['r']}")
        if not fast and i < len(sl) - 1:
            time.sleep(2.4)
    print()


# ----------------------------- HTML output --------------------------------

GRADS = [
    ("#ff3cac", "#784ba0", "#2b86c5"), ("#f9d423", "#ff4e50", "#8e2de2"),
    ("#00f260", "#0575e6", "#0b0b3b"), ("#fc466b", "#3f5efb", "#0f0c29"),
    ("#f7971e", "#ffd200", "#ff512f"), ("#11998e", "#38ef7d", "#0f2027"),
]


def render_html(sl, path):
    cards = []
    for i, (title, big, sub) in enumerate(sl):
        a, b, c = GRADS[i % len(GRADS)]
        sub_html = "<br>".join(html.escape(x) for x in sub.split("\n"))
        cards.append(f"""
<section class="card" style="background:linear-gradient(145deg,{a},{b} 55%,{c})">
  <div class="title">{html.escape(title)}</div>
  <div class="big">{html.escape(big)}</div>
  <div class="sub">{sub_html}</div>
  <div class="foot">$ bash_rewind --year 2026 &nbsp;·&nbsp; {i+1}/{len(sl)}</div>
</section>""")
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>BASH REWIND 2026</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{ margin:0; background:#0a0a0a; font-family:'Courier New',ui-monospace,monospace; color:#fff;
         display:flex; flex-direction:column; align-items:center; gap:28px; padding:28px 12px; }}
  h1 {{ font-size:14px; letter-spacing:.3em; opacity:.6; margin:0; }}
  .card {{ width:min(92vw,420px); aspect-ratio:9/14; border-radius:28px; padding:34px 28px; box-sizing:border-box;
          display:flex; flex-direction:column; justify-content:space-between;
          box-shadow:0 20px 60px rgba(0,0,0,.6); text-shadow:0 2px 12px rgba(0,0,0,.35); }}
  .title {{ font-weight:800; letter-spacing:.12em; font-size:15px; text-transform:uppercase; }}
  .big {{ font-weight:900; font-size:clamp(34px,11vw,58px); line-height:1.05; word-break:break-word; }}
  .sub {{ font-size:15px; line-height:1.5; opacity:.95; word-break:break-word; }}
  .foot {{ font-size:11px; opacity:.7; }}
</style></head><body>
<h1>▮ BASH REWIND 2026 ▮</h1>
{''.join(cards)}
</body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)


# ----------------------------- main ---------------------------------------

def main():
    ap = argparse.ArgumentParser(description="BASH REWIND 2026: Wrapped for your shell history")
    ap.add_argument("-f", "--file", help="history file (default: auto-detect)")
    ap.add_argument("--year", type=int, default=None, help="only count this year (needs timestamps)")
    ap.add_argument("--html", metavar="OUT.html", help="also write shareable HTML cards")
    ap.add_argument("--fast", action="store_true", help="no pauses between slides")
    args = ap.parse_args()

    path = args.file or find_history()
    if not path or not os.path.exists(path):
        sys.exit("No history file found. Use -f /path/to/history")

    entries = parse_history(path)
    if args.year:
        filtered = [(t, c) for t, c in entries if t and datetime.fromtimestamp(t).year == args.year]
        if filtered:
            entries = filtered
        else:
            print(f"(no timestamped entries for {args.year}, using the whole file)")
    if not entries:
        sys.exit("History file is empty. Go run some commands, then come back.")

    s = analyze(entries)
    sl = slides(s, persona(s))
    render_terminal(sl, args.fast)
    if args.html:
        render_html(sl, args.html)
        print(f"Saved shareable cards to {args.html}. Screenshot and post responsibly.")


if __name__ == "__main__":
    main()
