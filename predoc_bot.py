#!/usr/bin/env python3
"""Watch https://www.predoc.org/opportunities and email new postings.

Postings that mention macro, finance, household finance, monetary, public
finance / fiscal, international trade or international finance topics get an
[IMPORTANT] tag and go to the top of the email.

Environment variables
---------------------
SMTP_USER, SMTP_PASSWORD   login for the sending account (Gmail: use an App Password)
EMAIL_TO                   comma-separated recipients (defaults to SMTP_USER)
SMTP_HOST / SMTP_PORT      default smtp.gmail.com / 465
STATE_FILE                 default seen.json
DRY_RUN=1                  print the email instead of sending it
SEED_SILENT=1              on the very first run, record postings without emailing
HTML_FILE                  parse a local file instead of fetching (for testing)
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import smtplib
import sys
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

import requests
from bs4 import BeautifulSoup, NavigableString, Tag

URL = "https://www.predoc.org/opportunities"
STATE = Path(os.environ.get("STATE_FILE", "seen.json"))
MIN_EXPECTED = 5  # fewer postings than this means the page changed or we got blocked

# Edit these to taste. Patterns are case-insensitive regexes, matched against
# the posting's title, researchers, institution and fields.
IMPORTANT = {
    "Macro": [r"\bmacro", r"business cycles?", r"\binflation"],
    "Finance": [r"\bfinanc", r"asset pricing", r"capital markets", r"banking", r"fintech"],
    "Household finance": [r"household (?:and consumer )?finance", r"consumer finance",
                          r"retirement", r"mortgage"],
    "Monetary": [r"monetary", r"central bank", r"federal reserve", r"interest rates?"],
    "Public finance": [r"public financ", r"public economics", r"fiscal", r"\btax",
                       r"federal budget"],
    "International trade": [r"\btrade\b(?!-off)", r"globali[sz]ation", r"tariffs?",
                            r"supply chains?"],
    "International finance": [r"international (?:finance|financial|macro)",
                              r"exchange rates?", r"capital flows?", r"\bcurrenc"],
}
# Phrases removed before matching a given category, so that "public finance"
# and "international finance" get their own tags instead of also counting as "Finance".
EXCLUDE = {
    "Finance": [r"public financ\w*", r"international financ\w*"],
}

BLOCK_TAGS = {"p", "div", "li", "br", "ul", "ol", "section", "article"}
LABEL_RE = re.compile(r"^\s*([A-Za-z()/ ]{4,40}?)\s*:\s*(.*)$")


# ---------------------------------------------------------------- scraping
def fetch() -> str:
    if os.environ.get("HTML_FILE"):
        return Path(os.environ["HTML_FILE"]).read_text(encoding="utf-8")
    r = requests.get(
        URL,
        timeout=30,
        headers={"User-Agent": "Mozilla/5.0 (predoc-watch personal bot)"},
    )
    r.raise_for_status()
    return r.text


def text_lines_after(h2: Tag) -> list[str]:
    """Text following a posting heading, split into lines, up to the next <h2>."""
    buf: list[str] = []
    for el in h2.next_elements:
        if isinstance(el, Tag):
            if el.name == "h2":
                break
            if el.name in BLOCK_TAGS:
                buf.append("\n")
        elif isinstance(el, NavigableString) and el.parent is not None:
            if h2 in el.parents:  # skip the heading's own text
                continue
            buf.append(str(el))
    lines = [" ".join(l.split()) for l in "".join(buf).split("\n")]
    return [l for l in lines if l]


def parse(page: str) -> list[dict]:
    soup = BeautifulSoup(page, "html.parser")
    postings = []
    for h2 in soup.find_all("h2"):
        a = h2.find("a")
        if a is None:
            continue
        title = " ".join(a.get_text(" ").split())
        link = (a.get("href") or "").strip()
        info = {"researchers": "", "institution": "", "fields": "", "deadline": ""}
        body = []
        for line in text_lines_after(h2):
            if line == title:  # the repeated title link marks the end of the card
                break
            body.append(line)
            m = LABEL_RE.match(line)
            if not m:
                continue
            label, value = m.group(1).lower(), m.group(2).strip()
            if "field" in label:
                key = "fields"
            elif "institution" in label:
                key = "institution"
            elif "researcher" in label:
                key = "researchers"
            elif "deadline" in label or "review date" in label:
                key = "deadline"
            else:
                continue
            if not info[key]:
                info[key] = value
        if not (info["institution"] or info["fields"]):
            continue  # some other h2 on the page, not a posting
        real_link = link if link.startswith("http") and not link.endswith("#") else ""
        key_src = real_link or "|".join([title, info["institution"], info["researchers"]])
        postings.append({
            "id": hashlib.sha1(key_src.encode()).hexdigest()[:16],
            "title": title,
            "link": real_link,
            **info,
            "tags": tag(" ".join([title, *body])),
        })
    return postings


def tag(text: str) -> list[str]:
    tags = []
    for name, pats in IMPORTANT.items():
        t = text
        for ex in EXCLUDE.get(name, []):
            t = re.sub(ex, " ", t, flags=re.I)
        if any(re.search(p, t, flags=re.I) for p in pats):
            tags.append(name)
    return tags


# ---------------------------------------------------------------- email
def render(new: list[dict], intro: str) -> tuple[str, str]:
    new = sorted(new, key=lambda p: not p["tags"])  # important first

    def txt(p):
        flag = f"[IMPORTANT: {', '.join(p['tags'])}] " if p["tags"] else ""
        rows = [p["institution"]] + [f"{k}: {p[f]}" for k, f in
                (("Researchers", "researchers"), ("Fields", "fields"), ("Deadline", "deadline"))]
        rows = [r for r in rows if r and not r.endswith(": ")]
        return f"{flag}{p['title']}\n" + "".join(f"  {r}\n" for r in rows) + f"  {p['link'] or URL}\n"

    def htm(p):
        e = html.escape
        badge = (f'<span style="background:#c0392b;color:#fff;padding:2px 6px;border-radius:4px;'
                 f'font-size:12px">IMPORTANT · {e(", ".join(p["tags"]))}</span><br>'
                 if p["tags"] else "")
        return (f'<div style="margin:0 0 18px">{badge}'
                f'<a href="{e(p["link"] or URL)}" style="font-size:16px;font-weight:bold">'
                f'{e(p["title"])}</a><br>{e(p["institution"])}<br><small>'
                + "".join(f"<b>{k}:</b> {e(p[f])}<br>" for k, f in
                          (("Researchers", "researchers"), ("Fields", "fields"),
                           ("Deadline", "deadline")) if p[f])
                + "</small></div>")

    plain = intro + "\n\n" + "\n".join(txt(p) for p in new) + f"\nFull list: {URL}\n"
    rich = (f"<p>{html.escape(intro)}</p>" + "".join(htm(p) for p in new)
            + f'<p><a href="{URL}">Full list on predoc.org</a></p>')
    return plain, rich


def send(subject: str, plain: str, rich: str) -> None:
    if os.environ.get("DRY_RUN"):
        print(f"--- DRY RUN ---\nSubject: {subject}\n\n{plain}")
        return
    user, pw = os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"]
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ.get("EMAIL_FROM", user)
    msg["To"] = os.environ.get("EMAIL_TO", user)
    msg.set_content(plain)
    msg.add_alternative(rich, subtype="html")
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    with smtplib.SMTP_SSL(host, port, timeout=30) as s:
        s.login(user, pw)
        s.send_message(msg)


# ---------------------------------------------------------------- main
def main() -> int:
    postings = parse(fetch())
    if len(postings) < MIN_EXPECTED:
        print(f"Only parsed {len(postings)} postings; page layout may have changed.",
              file=sys.stderr)
        return 1  # fails the GitHub Action, which emails you

    first_run = not STATE.exists()
    seen = {} if first_run else json.loads(STATE.read_text())
    new = [p for p in postings if p["id"] not in seen]
    n_imp = sum(bool(p["tags"]) for p in new)

    if first_run:
        if not os.environ.get("SEED_SILENT"):
            imp = [p for p in postings if p["tags"]]
            plain, rich = render(imp, f"Predoc watcher is live and tracking {len(postings)} "
                                      f"postings. These {len(imp)} currently listed ones match "
                                      f"your fields. From now on you'll only hear about new ones.")
            send(f"Predoc watcher started: {len(imp)} matching postings open now", plain, rich)
    elif new:
        others = len(new) - n_imp
        if n_imp:
            subject = f"⭐ Predoc: {n_imp} priority posting(s)" + (
                f" + {others} other" if others else "")
        else:
            subject = f"Predoc: {len(new)} new posting(s)"
        plain, rich = render(new, f"{len(new)} new posting(s) on predoc.org.")
        send(subject, plain, rich)

    # Only record state after the email went out, so a failed send is retried.
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for p in new:
        seen[p["id"]] = {"title": p["title"], "institution": p["institution"], "first_seen": now}
    STATE.write_text(json.dumps(seen, indent=1, ensure_ascii=False))
    print(f"Parsed {len(postings)} postings; {len(new)} new ({n_imp} important).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
