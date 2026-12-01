# Avengers: Doomsday showtime alert (Singapore)

Checks incinemas.sg, EagleWings and MY Cinemas about every 10 minutes and sends
new showtimes to Telegram. MY Cinemas gets one alert when a booking link appears.
Carnival is not watched.

## Setup
1. In Telegram, message **@BotFather**, send `/newbot`, and copy the token.
2. Open your new bot and send it any message.
3. In a browser, open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy the number in `"chat":{"id": ...}`.
4. Create a **public** GitHub repository.
5. Add `check.py` and `requirements.txt` at the top level. Add the workflow with
   **Add file > Create new file**, name it `.github/workflows/check.yml`, and paste the contents.
6. In **Settings > Secrets and variables > Actions**, add `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
   Never put the token in a file.
7. In **Actions > Doomsday showtime check**, press **Run workflow**.

## Check it works
The first run should send "Doomsday alert started" with a list of cinemas.
If it says it is NOT working, open the run log.

## Limits
- A cinema day runs 6am to 5:59am: a 12:55AM show listed on 17 Dec is early on 18 Dec.
- Source is incinemas.sg, a listing site. It may lag the cinemas' own sites, and
  Carnival, MY Cinemas and EagleWings are not confirmed as covered by it.
- GitHub may delay or skip scheduled runs.
- A date that fails to load is only logged under WARNING.

## Stop
**Actions > Doomsday showtime check > ... > Disable workflow**.

