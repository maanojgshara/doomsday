"""Alert on Telegram when new Avengers: Doomsday showtimes appear on incinemas.sg."""
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

MOVIE_ID = "6966"
DETAILS_URL = f"https://incinemas.sg/details/marvel-studios-avengers-doomsday--{MOVIE_ID}"
DATE_URL = "https://incinemas.sg/showtimes.aspx?mid=" + MOVIE_ID + "&date={}"
STATE_FILE = Path("seen.json")


def parse_dates(html):
    """Return the dates (MM/DD/YYYY) that have a clickable date tab."""
    soup = BeautifulSoup(html, "html.parser")
    return [b["data-date"] for b in soup.select("button.showtimes-date-tab[data-date]")]


def active_date(html):
    tab = BeautifulSoup(html, "html.parser").select_one(
        "button.showtimes-date-tab.active[data-date]")
    return tab["data-date"] if tab else None


def parse_showtimes(html, date):
    """Return {unique key: booking link} for every showtime on the page."""
    soup = BeautifulSoup(html, "html.parser")
    day = datetime.strptime(date, "%m/%d/%Y").strftime("%Y-%m-%d")
    found = {}
    for cinema in soup.select("div.showtimes-cinema"):
        name = cinema.select_one(".showtimes-cinema-title").get_text(strip=True)
        for group in cinema.select("div.showtimes-format-group"):
            fmt = group.select_one(".showtimes-format-label").get_text(strip=True)
            for link in group.select("a.showtimes-time"):
                key = "|".join([day, name, fmt, link.get_text(strip=True)])
                found[key] = link.get("href", DETAILS_URL)
    return found


def scrape():
    """Return (showtimes, list of problems)."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout
    from playwright.sync_api import sync_playwright

    found, problems = {}, []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(locale="en-SG", timezone_id="Asia/Singapore")

        def load(url):
            response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
            if response is None or not response.ok:
                raise RuntimeError(f"HTTP {response.status if response else 'none'}")
            try:
                page.wait_for_selector("a.showtimes-time", timeout=20000)
            except PlaywrightTimeout:
                print(f"No showtimes rendered: {url}")
            return page.content()

        try:
            dates = parse_dates(load(DETAILS_URL))
            if not dates:
                problems.append("No date tabs found")
            for date in dates:
                try:
                    html = load(DATE_URL.format(date.replace("/", "-")))
                    shown = active_date(html)
                    if shown and shown != date:
                        problems.append(f"{date}: page showed {shown} instead")
                        continue
                    day_shows = parse_showtimes(html, date)
                    if not day_shows:
                        problems.append(f"{date}: no showtimes read")
                    found.update(day_shows)
                    page.wait_for_timeout(2000)  # be gentle on the site
                except Exception as exc:
                    problems.append(f"{date}: {exc}")
        except Exception as exc:
            problems.append(f"Main page: {exc}")
        finally:
            browser.close()
    return found, problems


def send(text):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    reply = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text,
              "disable_web_page_preview": "true"},
        timeout=30,
    )
    if not reply.ok:  # do not print the URL, it contains the token
        raise RuntimeError(f"Telegram error {reply.status_code}: {reply.text}")


def chunks(lines, limit=3500):
    """Group lines into messages below Telegram's length limit."""
    block = ""
    for line in lines:
        if block and len(block) + len(line) + 1 > limit:
            yield block
            block = ""
        block += line + "\n"
    if block:
        yield block


def _day_order(time):
    t = datetime.strptime(time, "%I:%M%p")
    return ((t.hour - 6) % 24, t.minute)


def format_new(new):
    """One entry per date + cinema + format, with a single booking link."""
    grouped = {}
    for key in new:
        day, cinema, fmt, time = key.split("|")
        grouped.setdefault((day, cinema, fmt), []).append((time, new[key]))
    lines = []
    for (day, cinema, fmt), shows in sorted(grouped.items()):
        # The cinema day runs 6am to 5:59am, so after-midnight shows go last.
        shows.sort(key=lambda s: _day_order(s[0]))
        label = datetime.strptime(day, "%Y-%m-%d").strftime("%a %d %b")
        times = ", ".join(t for t, _ in shows)
        lines.append(f"{label} | {cinema} | {fmt}\n{times}\n{shows[0][1]}\n")
    return lines


def main():
    state = (json.loads(STATE_FILE.read_text()) if STATE_FILE.exists()
             else {"seen": None, "broken": False})
    found, problems = scrape()
    for problem in problems:
        print("WARNING:", problem)

    if not found:
        if not state["broken"]:
            send("Doomsday alert is NOT working: no showtimes could be read. "
                 "Check the GitHub Actions log.")
            state["broken"] = True
            STATE_FILE.write_text(json.dumps(state, indent=1))
        sys.exit("No showtimes read")

    first_run = state["seen"] is None
    seen = set(state["seen"] or [])
    new = {k: v for k, v in found.items() if k not in seen}

    if first_run:
        cinemas = sorted({k.split("|")[1] for k in found})
        days = sorted({k.split("|")[0] for k in found})
        send(f"Doomsday alert started. {len(found)} showtimes already listed, "
             f"{days[0]} to {days[-1]}, at:\n" + "\n".join(cinemas)
             + f"\n\nYou will be told about new ones.\n{DETAILS_URL}")
    elif new:
        for message in chunks(format_new(new)):
            send("NEW Avengers: Doomsday showtimes\n\n" + message)
    print(f"{len(found)} listed, {len(new)} new")

    # The first run and any manual run also send the full current list.
    manual = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
    if first_run or manual or os.environ.get("SHOW_ALL") == "true":
        for message in chunks(format_new(found)):
            send("ALL listed showtimes\n\n" + message)

    # Saved only after sending succeeds, so a failed alert is retried.
    STATE_FILE.write_text(json.dumps(
        {"seen": sorted(seen | set(found)), "broken": False}, indent=1))


if __name__ == "__main__":
    main()
