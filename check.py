"""Alert on Telegram about new Avengers: Doomsday showtimes in Singapore.

Sources: incinemas.sg, EagleWings and MY Cinemas.
"""
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup

MOVIE_ID = "6966"
DETAILS_URL = f"https://incinemas.sg/details/marvel-studios-avengers-doomsday--{MOVIE_ID}"
DATE_URL = "https://incinemas.sg/showtimes.aspx?mid=" + MOVIE_ID + "&date={}"
EW_URL = ("https://www.eaglewingscinematics.com.sg/movie/"
          "marvel-studios-avengers-doomsday/A000000727")
MY_URL = "https://mycinemas.sg/indexdesk"
STATE_FILE = Path("seen.json")
OLD_OTHERS_FILE = Path("others_seen.json")  # from the earlier two-script version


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


def parse_eaglewings(html):
    """Return {date|cinema|hall|time: link} for the date selected in each hall."""
    soup = BeautifulSoup(html, "html.parser")
    found = {}
    for table in soup.select("#movieschedules table.table-cinemas"):
        hall = table.select_one("th.cinema-title")
        label = table.select_one("th.cinema-days-content.active small")
        if not hall or not label:
            continue
        text = label.get_text(strip=True)  # e.g. "17 Dec"
        year = 2027 if text.endswith(("Jan", "Feb")) else 2026
        day = datetime.strptime(f"{text} {year}", "%d %b %Y").strftime("%Y-%m-%d")
        for row in table.select("tbody tr"):
            title = row.select_one("td.film-title")
            if not title or "doomsday" not in title.get_text().lower():
                continue
            for link in row.select("td.film-times a[href*='/ticket/']"):
                match = re.search(r"\d{1,2}:\d{2}", link.get_text())
                if not match:
                    continue
                time = datetime.strptime(match.group(), "%H:%M").strftime("%I:%M%p")
                key = "|".join([day, "EagleWings - KAP",
                                hall.get_text(strip=True), time.lstrip("0")])
                found[key] = link["href"]
    return found


def parse_mycinemas(html):
    """Return the booking page link once one exists, otherwise None."""
    soup = BeautifulSoup(html, "html.parser")
    for link in soup.select("a[href*='/movie/']"):
        if "doomsday" in link["href"].lower():
            return link["href"]
    return None


def scrape():
    """Return (showtimes, other showtimes, MY booking link, problems)."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout
    from playwright.sync_api import sync_playwright

    found, others, my_link, problems = {}, {}, None, []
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

        def load_movie(url):
            response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
            if response is None or not response.ok:
                raise RuntimeError(f"HTTP {response.status if response else 'none'}")
            page.wait_for_timeout(6000)
            html = page.content()
            if "doomsday" not in html.lower():
                raise RuntimeError("movie not found on page")
            return html

        try:
            others.update(parse_eaglewings(load_movie(EW_URL)))
            days = page.locator("#movieschedules th.cinema-days-content")
            for i in range(days.count()):  # open each date in each hall
                try:
                    days.nth(i).dispatch_event("click", timeout=5000)
                    page.wait_for_timeout(1000)
                    others.update(parse_eaglewings(page.content()))
                except Exception as exc:
                    problems.append(f"EagleWings date {i}: {exc}")
        except Exception as exc:
            problems.append(f"EagleWings: {exc}")
        try:
            my_link = parse_mycinemas(load_movie(MY_URL))
        except Exception as exc:
            problems.append(f"MY Cinemas: {exc}")
        browser.close()
    return found, others, my_link, problems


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


def load_state():
    state = {"seen": None, "broken": False, "failed": []}
    if STATE_FILE.exists():
        state.update(json.loads(STATE_FILE.read_text()))
    if state["seen"] is not None and OLD_OTHERS_FILE.exists():
        old = json.loads(OLD_OTHERS_FILE.read_text())
        extra = {k for k in old if not k.startswith("FAIL|")}
        state["seen"] = sorted(set(state["seen"]) | extra)
    return state


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=1))


def main():
    state = load_state()
    found, others, my_link, problems = scrape()
    for problem in problems:
        print("WARNING:", problem)

    broken = not found
    if broken and not state["broken"]:
        send("Doomsday alert is NOT working for incinemas.sg (GV/Shaw): "
             "no showtimes could be read. Check the GitHub Actions log.")
    state["broken"] = broken
    first_run = state["seen"] is None
    if broken and first_run:  # no starting point yet, try again next run
        save_state(state)
        sys.exit("No showtimes read")

    # Report a broken cinema page once, not on every run.
    failed = [name for name in ("EagleWings", "MY Cinemas")
              if any(p.startswith(name + ":") for p in problems)]
    for name in failed:
        if name not in state["failed"]:
            send(f"{name} could not be read. Check the GitHub Actions log.")
    state["failed"] = failed

    listed = {**found, **others}
    seen = set(state["seen"] or [])
    new = {k: v for k, v in listed.items() if k not in seen}

    if first_run:
        cinemas = sorted({k.split("|")[1] for k in listed})
        days = sorted({k.split("|")[0] for k in listed})
        send(f"Doomsday alert started. {len(listed)} showtimes already listed, "
             f"{days[0]} to {days[-1]}, at:\n" + "\n".join(cinemas)
             + f"\n\nYou will be told about new ones.\n{DETAILS_URL}")
    elif new:
        for message in chunks(format_new(new)):
            send("NEW Avengers: Doomsday showtimes\n\n" + message)

    current = set(listed)
    if my_link:
        current.add("MY|" + my_link)
        if "MY|" + my_link not in seen:
            send(f"MY Cinemas (Causeway Point) booking page is live:\n{my_link}")
    print(f"{len(listed)} listed, {len(new)} new. MY link: {my_link}")

    # Saved only after sending succeeds, so a failed alert is retried.
    state["seen"] = sorted(seen | current)
    save_state(state)
    if broken:
        sys.exit("No showtimes read from incinemas.sg")


if __name__ == "__main__":
    main()
