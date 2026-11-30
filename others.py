"""Watch EagleWings and MY Cinemas for Avengers: Doomsday booking."""
import json
import os
import re
from datetime import datetime
from pathlib import Path

from bs4 import BeautifulSoup

from check import chunks, format_new, send

EW_URL = ("https://www.eaglewingscinematics.com.sg/movie/"
          "marvel-studios-avengers-doomsday/A000000727")
MY_URL = "https://mycinemas.sg/indexdesk"
STATE_FILE = Path("others_seen.json")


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


def scrape_others():
    """Return (EagleWings showtimes, MY booking link, list of problems)."""
    from playwright.sync_api import sync_playwright

    shows, my_link, problems = {}, None, []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(locale="en-SG", timezone_id="Asia/Singapore")

        def load(url):
            response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
            if response is None or not response.ok:
                raise RuntimeError(f"HTTP {response.status if response else 'none'}")
            page.wait_for_timeout(6000)
            html = page.content()
            if "doomsday" not in html.lower():
                raise RuntimeError("movie not found on page")
            return html

        try:
            shows.update(parse_eaglewings(load(EW_URL)))
            days = page.locator("#movieschedules th.cinema-days-content")
            for i in range(days.count()):  # open each date in each hall
                try:
                    days.nth(i).dispatch_event("click", timeout=5000)
                    page.wait_for_timeout(1000)
                    shows.update(parse_eaglewings(page.content()))
                except Exception as exc:
                    problems.append(f"EagleWings date {i}: {exc}")
        except Exception as exc:
            problems.append(f"EagleWings: {exc}")
        try:
            my_link = parse_mycinemas(load(MY_URL))
        except Exception as exc:
            problems.append(f"MY Cinemas: {exc}")
        browser.close()
    return shows, my_link, problems


def main():
    first_run = not STATE_FILE.exists()
    seen = set() if first_run else set(json.loads(STATE_FILE.read_text()))
    shows, my_link, problems = scrape_others()
    for problem in problems:
        print("WARNING:", problem)
    failed = {p.split(":")[0] for p in problems
              if p.startswith(("EagleWings:", "MY Cinemas:"))}

    if first_run:
        send("Now also watching EagleWings and MY Cinemas.\n"
             f"EagleWings showtimes listed: {len(shows)}\n"
             f"MY Cinemas booking page: {my_link or 'not found'}")

    # Report a broken source once, not on every run.
    for name in sorted(failed):
        if "FAIL|" + name not in seen:
            send(f"{name} could not be read. Check the GitHub Actions log.")

    new = {k: v for k, v in shows.items() if k not in seen}
    show_all = os.environ.get("SHOW_ALL") == "true"
    wanted = shows if show_all else new
    if wanted:
        title = "ALL EagleWings" if show_all else "NEW EagleWings"
        for message in chunks(format_new(wanted)):
            send(f"{title} Doomsday showtimes\n\n{message}")

    current = set(shows) | {"FAIL|" + name for name in failed}
    if my_link:
        key = "MY|" + my_link
        current.add(key)
        if key not in seen:
            send(f"MY Cinemas (Causeway Point) booking page is live:\n{my_link}")
    print(f"EagleWings: {len(shows)} listed, {len(new)} new. MY link: {my_link}")

    kept = {k for k in seen if not k.startswith("FAIL|")}
    STATE_FILE.write_text(json.dumps(sorted(kept | current), indent=1))


if __name__ == "__main__":
    main()
