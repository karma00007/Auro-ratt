# tg_ig_abuse_bot

Automatic Instagram group DM abuse bot controlled from Telegram.

## Files
- `tg_ig_abuse_bot.py` — main bot
- `requirements.txt` — dependencies
- `runtime.txt` — Python version

## Render
- Service type: Web Service
- Build command: `pip install -r requirements.txt`
- Start command: `python tg_ig_abuse_bot.py`
- Environment variable: `BOT_TOKEN`

## Telegram commands
- `/setig <sessionid> | <group> | <target>`
- `/auto on|off`
- `/status`
- `/stop`

## Notes
- `sessionid` can be extracted from Instagram cookies.
- Replies are rate-limited (random 4–9s delay, max 12/min).
- Account can be temporarily restricted if abused at high volume.
