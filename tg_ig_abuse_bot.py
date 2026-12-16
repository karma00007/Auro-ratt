# language: Python 3, file: tg_ig_abuse_bot.py, target: Render Web Service
# depends: python-telegram-bot>=21.0, instagrapi>=3.2.26
# Auto IG GC abuse bot. Config via Telegram commands or env vars.

import json
import os
import random
import threading
import time

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from instagrapi import Client
from instagrapi.exceptions import (
    ChallengeRequired,
    ClientError,
    DirectThreadNotFound,
    LoginRequired,
    PleaseWaitFewMinutes,
)

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
IG_SESSIONID = os.environ.get("IG_SESSIONID", "")
IG_GROUP = os.environ.get("IG_GROUP", "")
IG_TARGET = os.environ.get("IG_TARGET", "")

CONFIG_FILE = "config.json"

DEFAULT_LINES = [
    "abe @{target} teri maa ki chut, teri maa ko maine kothe pe bithake choda tha, tu bhi wahi se paida hua bsdke",
    "@{target} maderchod, teri maa ki chut mein aag laga dunga, teri behan ko bhi chodunga, tu dekh raha hoga",
    "@{target} bhosdike, teri maa ka bhosda, teri maa rndi hai aur tu rndi ke bacche ki tarah ghum raha hai",
    "@{target} chutiye, teri maa ki chut mein mera lund ghusa hua tha jab tu paida hua, ab chup reh bsdke",
    "@{target} kutti ke bachche, teri maa ki chut, teri behan ki chut, teri maa ko bazar mein bech dunga",
]

KEYWORD_MAP = {
    "teri maa": [
        "@{target} haan teri maa hi kothe pe hai, maine hi bithaya hai, tu bhi wahi se paida hua bsdke",
        "@{target} teri maa ki chut, tu bolta hai kothe wali? haan wahi hai, aur tu uska baccha hai rndi ke",
    ],
    "kothe": [
        "@{target} haan kothe pe teri maa hai, maine hi bithaya hai, tu bhi wahi se aaya hai rndi ke bacche",
        "@{target} teri maa ko kothe pe bithake choda hai maine, tu dekh raha hoga bsdke",
    ],
    "rndi": [
        "@{target} rndi teri maa hai, tu rndi ka baccha hai, teri maa ki chut, chup reh",
        "@{target} apni maa ko rndi bol raha hai? haan wahi hai, kothe pe chudti hai",
    ],
    "maa": [
        "@{target} teri maa ki chut, teri maa ko chodunga, teri behan ko bhi, tu dekh raha hoga",
        "@{target} maa ko gaali mat de, teri maa ki chut, warna teri maa ko kothe pe bithake chodunga",
    ],
    "bsdk": [
        "@{target} bsdke, tu hi bhosdike hai, teri maa ki chut, teri maa ko chod chod ke pagal kar dunga",
        "@{target} apne baap ko bol, teri maa ki chut, tera baap bhi teri maa ko kothe pe bhejta hai",
    ],
    "gali": [
        "@{target} gaali mat de, teri maa ki chut, warna teri maa ko kothe pe bithake chodunga",
        "@{target} gali dega to teri maa ki chut, teri behan ki chut, sabki chut",
    ],
    "chup": [
        "@{target} chup reh maderchod, teri maa ki chut, teri maa ko chodunga tab samjhega",
        "@{target} chup kar bsdke, teri maa rndi hai, tu rndi ka baccha hai",
    ],
}

cfg = {
    "sessionid": IG_SESSIONID,
    "group": IG_GROUP,
    "target": IG_TARGET,
    "auto": False,
}

stop_evt = threading.Event()
seen_lock = threading.Lock()
seen_ids = set()
bot_reply_ids = set()
bot_username = ""
chat_thread = None


def load_cfg():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE) as f:
                data = json.load(f)
            for k in ("sessionid", "group", "target"):
                if data.get(k):
                    cfg[k] = data[k]
            print("[*] config loaded from file", flush=True)
        except Exception as e:
            print(f"[!] config load failed: {e}", flush=True)


def save_cfg():
    try:
        with open(CONFIG_FILE, "w") as f:
            json.dump({k: cfg[k] for k in ("sessionid", "group", "target")}, f)
    except Exception as e:
        print(f"[!] config save failed: {e}", flush=True)


def start_dummy_server():
    import http.server, socketserver
    port = int(os.environ.get("PORT", "10000"))

    class H(http.server.SimpleHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *a):
            pass

    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("0.0.0.0", port), H)
    print(f"[*] dummy HTTP on :{port}", flush=True)
    httpd.serve_forever()


def make_client(sessionid: str) -> Client:
    cl = Client()
    cl.login_by_sessionid(sessionid)
    return cl


def find_thread(cl: Client, ref: str) -> str:
    ref_l = ref.strip().lower()
    for t in cl.direct_threads(amount=50):
        title = (getattr(t, "thread_title", "") or "").strip().lower()
        if title == ref_l:
            print(f"[*] exact thread match: {getattr(t, 'thread_title', '')} -> {t.id}", flush=True)
            return t.id
    if ref.lstrip("-").isdigit():
        return ref
    for t in cl.direct_threads(amount=50):
        title = getattr(t, "thread_title", "") or ""
        if ref_l in title.lower():
            print(f"[*] substring match: '{title}' -> {t.id}", flush=True)
            return t.id
    raise DirectThreadNotFound(f"no thread matched '{ref}'")


def pick_line(target_username: str, incoming_text: str = "") -> str:
    low = incoming_text.lower()
    for kw, options in KEYWORD_MAP.items():
        if kw in low:
            template = random.choice(options)
            return template.replace("{target}", target_username)
    template = random.choice(DEFAULT_LINES)
    return template.replace("{target}", target_username)


def chat_loop(cl: Client, thread_id: str, target: str, target_id):
    global seen_ids, bot_reply_ids
    try:
        old = cl.direct_messages(thread_id, amount=20)
        with seen_lock:
            for m in old:
                if getattr(m, "id", None):
                    seen_ids.add(str(m.id))
    except Exception as e:
        print(f"[x] initial load failed: {e}", flush=True)

    reply_times = []
    print(f"[*] auto chat loop started. thread={thread_id} target=@{target} bot={bot_username}", flush=True)

    while not stop_evt.is_set():
        try:
            msgs = cl.direct_messages(thread_id, amount=20)
        except PleaseWaitFewMinutes:
            print("[!] rate limited, sleep 30s", flush=True)
            time.sleep(30)
            continue
        except Exception as e:
            print(f"[x] poll error: {e}", flush=True)
            time.sleep(5)
            continue

        for m in reversed(msgs):
            mid = str(getattr(m, "id", ""))
            if not mid:
                continue
            with seen_lock:
                if mid in seen_ids:
                    continue
                seen_ids.add(mid)

            text = (getattr(m, "text", "") or "").strip()
            uid = str(getattr(m, "user_id", ""))
            if uid == str(cl.user_id):
                continue

            is_target = bool(target_id and uid == str(target_id))
            mentions_target = target and target.lower() in text.lower()
            mentions_bot = bot_username and ("@" + bot_username).lower() in text.lower()
            reply_to_bot = False
            rt = getattr(m, "reply_to", None)
            if rt is not None:
                rt_uid = getattr(rt, "user_id", None)
                if rt_uid is not None and str(rt_uid) == str(cl.user_id):
                    reply_to_bot = True
                elif getattr(rt, "id", None) and str(getattr(rt, "id")) in bot_reply_ids:
                    reply_to_bot = True

            if not (is_target or mentions_target or mentions_bot or reply_to_bot):
                continue

            now = time.time()
            reply_times = [t for t in reply_times if now - t < 60]
            if len(reply_times) >= 12:
                time.sleep(3)
                continue

            line = pick_line(target or "bhai", text)
            try:
                resp = cl.direct_answer(thread_id, line)
                if resp is not None and getattr(resp, "id", None):
                    with seen_lock:
                        bot_reply_ids.add(str(resp.id))
                reply_times.append(now)
                print(f"[+] auto replied {mid}: {line[:60]}", flush=True)
            except Exception as e:
                print(f"[x] reply fail: {e}", flush=True)
            time.sleep(random.uniform(4.0, 9.0))

        time.sleep(3.0)


def start_auto():
    global chat_thread, bot_username
    if not cfg["sessionid"] or not cfg["group"]:
        print("[!] sessionid/group missing", flush=True)
        return
    cl = make_client(cfg["sessionid"])
    try:
        bot_username = cl.account_info().username
    except Exception:
        bot_username = ""
    try:
        tid = find_thread(cl, cfg["group"])
    except Exception as e:
        print(f"[x] thread error: {e}", flush=True)
        return
    target_id = None
    if cfg["target"]:
        try:
            target_id = cl.user_id_from_username(cfg["target"].lstrip("@"))
        except Exception:
            target_id = None
    print(f"[*] bot_username={bot_username!r} target_id={target_id!r}", flush=True)
    stop_evt.clear()
    chat_thread = threading.Thread(target=chat_loop, args=(cl, tid, cfg["target"].lstrip("@"), target_id), daemon=True)
    chat_thread.start()
    print("[*] auto started", flush=True)


async def c_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "commands:\n"
        "/setig <sessionid> | <group> | <target>\n"
        "/auto on|off\n"
        "/status\n"
        "/stop"
    )


async def c_setig(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args:
        await update.message.reply_text("usage: /setig <sessionid> | <group> | <target>")
        return
    raw = " ".join(ctx.args)
    parts = [p.strip() for p in raw.split("|")]
    if len(parts) < 2:
        await update.message.reply_text("need at least sessionid | group")
        return
    cfg["sessionid"] = parts[0]
    cfg["group"] = parts[1]
    cfg["target"] = parts[2] if len(parts) >= 3 else ""
    save_cfg()
    await update.message.reply_text(
        f"stored: group={cfg['group']} target=@{cfg['target']} sessionid={'set' if cfg['sessionid'] else 'empty'}"
    )


async def c_auto(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not ctx.args or ctx.args[0].lower() not in ("on", "off"):
        await update.message.reply_text("usage: /auto on|off")
        return
    if ctx.args[0].lower() == "off":
        stop_evt.set()
        cfg["auto"] = False
        await update.message.reply_text("auto OFF")
        return
    cfg["auto"] = True
    await update.message.reply_text("starting auto...")
    threading.Thread(target=start_auto, daemon=True).start()


async def c_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"auto: {'ON' if cfg['auto'] else 'OFF'}\n"
        f"group: {cfg['group']}\n"
        f"target: @{cfg['target']}\n"
        f"sessionid: {'set' if cfg['sessionid'] else 'empty'}"
    )


async def c_stop(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    stop_evt.set()
    cfg["auto"] = False
    await update.message.reply_text("stopped.")


def main():
    if not BOT_TOKEN:
        print("set BOT_TOKEN env var")
        return

    load_cfg()
    threading.Thread(target=start_dummy_server, daemon=True).start()

    if cfg["sessionid"] and cfg["group"] and cfg["auto"]:
        threading.Thread(target=start_auto, daemon=True).start()

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", c_start))
    app.add_handler(CommandHandler("setig", c_setig))
    app.add_handler(CommandHandler("auto", c_auto))
    app.add_handler(CommandHandler("status", c_status))
    app.add_handler(CommandHandler("stop", c_stop))

    print("[*] bot up", flush=True)
    app.run_polling()


if __name__ == "__main__":
    main()
