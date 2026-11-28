"""Build the JARVIS tool-calling dataset for fine-tuning a local Qwen.

    .venv\\Scripts\\python.exe training\\make_dataset.py

Writes training/data/: train.jsonl, test.jsonl, tools.json. Every example is OpenAI/Qwen chat format:
{"messages": [...], "tools": [...]}. Names, songs and messages are invented; no personal data.
The test set uses different names / songs / apps / phrasings than training, so its score shows real
generalisation, not memorisation.
"""

import json
import random
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "data"
OUT.mkdir(exist_ok=True)
sys.path.insert(0, str(HERE.parent))

# ------------------------------------------------------------------ the real tool definitions
TOOLS_FILE = OUT / "tools.json"
if "--from-server" in sys.argv or not TOOLS_FILE.exists():
    import local  # noqa: E402
    import server as S  # noqa: E402
    tools = []
    for full in S.LOCAL_TOOLS:
        t = S.SDK_TOOLS.get(full)
        if t:  # the same 320-character descriptions the local brain is given at run time
            tools.append({"type": "function", "function": {"name": full.split("__")[-1], "description": t.description[:320],
                                                           "parameters": local.json_schema(t.input_schema)}})
    TOOLS_FILE.write_text(json.dumps(tools, indent=1, ensure_ascii=False), encoding="utf-8")
TOOLS = {t["function"]["name"]: t for t in json.loads(TOOLS_FILE.read_text(encoding="utf-8"))}

GROUPS = {
    "phone": [n for n in TOOLS if n.startswith(("phone_", "call_guard"))],
    "tv": [n for n in TOOLS if n.startswith("tv_")],
    "pc": ["set_volume", "media_control", "open_app", "close_app", "list_windows", "focus_window", "lock_pc",
           "get_clipboard", "set_clipboard", "type_text", "press_keys", "play_on_pc", "youtube_search", "pc_health"],
    "brain": ["save_note", "list_notes", "search_brain", "search_history", "add_task", "complete_task", "list_tasks",
              "remember", "forget", "list_memories", "find_files", "read_file"],
    "life": ["habit", "mission_status", "plan_day", "journal", "briefing_data", "recall_day", "focus_start",
             "focus_stop", "focus_status", "study_next", "study_decks", "crt_progress", "money_summary", "money_budget"],
}

# ------------------------------------------------------------------ entity pools: train / test kept apart
POOLS = {
    "person": (["Amma", "Nanna", "Rahul", "Priya", "Arjun", "Sneha", "Vikram", "Ananya", "Kiran", "Meera", "Rohit", "Divya",
                "Akka", "Anna", "Teja", "Harsha", "Sai", "Lakshmi", "Varun", "Pooja", "Ravi sir", "Manoj", "Bhavya", "Nikhil"],
               ["Mom", "Dad", "Karthik", "Swathi", "Abhi", "Ramya", "Chintu", "Deepak", "Navya", "Suresh uncle"]),
    "song": (["lo-fi beats", "Believer", "Kesariya", "Naatu Naatu", "Shape of You", "Arijit Singh songs", "Blinding Lights",
              "Butta Bomma", "Levitating", "rain sounds", "Samajavaragamana", "Tum Hi Ho", "Interstellar theme", "Perfect by Ed Sheeran",
              "Srivalli", "old Telugu melodies", "Coldplay Yellow", "Kun Faya Kun", "study music", "Pushpa songs"],
             ["Apna Bana Le", "Hukum", "Faded by Alan Walker", "Chaleya", "Inkem Inkem", "Night Changes", "white noise",
              "AR Rahman hits", "Kaavaalaa", "Starboy"]),
    "app": (["Spotify", "VS Code", "Chrome", "Notepad", "Calculator", "Android Studio", "Discord", "Word", "Excel",
             "File Explorer", "Settings", "PowerPoint", "Telegram", "Paint", "Edge", "Task Manager", "IntelliJ", "Teams"],
            ["Brave", "OneNote", "Zoom", "Steam", "Postman", "Figma", "Obsidian", "Notion"]),
    "phone_app": (["WhatsApp", "camera", "YouTube", "settings", "Instagram", "Spotify", "Google Maps", "PhonePe", "gallery"],
                  ["Snapchat", "Paytm", "clock", "Swiggy", "Gmail"]),
    "tv_app": (["YouTube", "Netflix", "Prime Video", "Hotstar"], ["JioCinema", "Spotify", "Zee5"]),
    "msg": (["I'll be home by 8", "running 10 minutes late", "call me when free", "happy birthday!", "reached safely",
             "can you send the notes?", "on my way", "don't wait for dinner", "class is cancelled today", "ok see you at 5",
             "sent the money", "bring my charger please", "leaving college now", "good night"],
            ["will call you after the exam", "please pick me up at the station", "lunch at 1?", "thanks a lot",
             "I'm in a meeting, call later"]),
    "city": (["Hyderabad", "Bangalore", "Chennai", "Mumbai", "Delhi", "Vizag", "Pune", "Warangal", "Vijayawada", "Kolkata"],
             ["Tirupati", "Goa", "Nagpur", "Kochi", "Jaipur"]),
    "topic": (["Java inheritance", "DBMS normalization", "COA pipelining", "OS deadlocks", "React hooks", "Python decorators",
               "TCP handshake", "graph theory", "SQL joins", "linked lists", "recursion", "software testing", "cache memory"],
              ["binary search trees", "process scheduling", "REST APIs", "exception handling", "DNS"]),
    "task": (["submit the DBMS assignment", "pay the electricity bill", "call the bank", "revise COA unit 3", "buy groceries",
              "book train tickets", "send the project report", "recharge my phone", "return the library book",
              "prepare for the CRT test", "fill the scholarship form", "practice two LeetCode problems"],
             ["renew my bus pass", "email the HOD", "finish the mini project", "buy a birthday gift", "attend the placement talk"]),
    "site": (["youtube", "gmail", "github", "instagram", "amazon", "leetcode", "linkedin", "netflix", "chatgpt", "flipkart",
              "wikipedia", "stackoverflow"], ["hackerrank", "reddit", "spotify web", "google drive", "whatsapp web"]),
    "query": (["who won the IPL final", "latest news on ISRO", "price of iPhone 17 in India", "GATE 2027 exam date",
               "best laptops under 70000", "who is the CEO of Google", "petrol price in Hyderabad today", "India vs Australia score",
               "how to reverse a linked list in java", "TS EAMCET results date", "weather in Shimla next week", "new movies this Friday"],
              ["Bitcoin price today", "when is the next solar eclipse", "Python 3.14 new features", "Chandrayaan 4 launch date",
               "best budget phones 2026"]),
    "file": (["my resume pdf", "java project report", "DBMS lab record", "COA question bank", "internship certificate",
              "aadhaar scan", "semester timetable", "mini project ppt"], ["fee receipt", "hall ticket", "marks memo"]),
    "deck": (["Java Unit 1", "DBMS Unit 2", "COA Unit 3", "SE Unit 4", "DM Unit 1"], ["Java Unit 5", "COA Unit 1"]),
    "habit": (["drink water", "gym", "read 20 pages", "meditate", "LeetCode daily", "walk 5000 steps"], ["sleep by 11", "no phone after 10"]),
}
SPLIT = "train"


def P(kind):
    return random.choice(POOLS[kind][0 if SPLIT == "train" else 1])


NOW = datetime(2026, 11, 23, 18, 30)


def when():
    """(spoken phrase, YYYY-MM-DDTHH:MM) relative to NOW."""
    h = random.choice([7, 8, 9, 10, 14, 16, 18, 19, 20, 21])
    m = random.choice([0, 0, 0, 30, 15])
    day, spoken = random.choice([(0, "today"), (1, "tomorrow"), (2, "day after tomorrow"), (2, "on Wednesday"),
                                 (4, "on Friday"), (5, "on Saturday")])
    if day == 0 and h <= NOW.hour:
        h = 21
    d = NOW.date() + timedelta(days=day)
    t12 = f"{h % 12 or 12}{':%02d' % m if m else ''} {'am' if h < 12 else 'pm'}"
    return random.choice([f"{spoken} at {t12}", f"at {t12} {spoken}"]), f"{d}T{h:02d}:{m:02d}"


# ------------------------------------------------------------------ intents: phrasings + correct call + fake result + reply
# Each intent: (group, [train templates], [test-only templates], build) where build(fill) -> (calls, result, reply)
INTENTS = []


def intent(group, train, test, build):
    INTENTS.append((group, train, test, build))


intent("phone", ["call {p}", "ring {p}", "can you call {p} for me", "phone {p}", "dial {p}", "{p} ko call karo",
                 "make a call to {p}", "call {p} on my phone", "{p} ki call cheyyi", "jarvis call {p} please"],
       ["give {p} a call", "connect me to {p}", "i need to talk to {p}, call"],
       lambda f: ([("phone_call", {"to": f["p"]})], f"Calling {f['p']} (+91 9xxxxxx{random.randint(100, 999)}).",
                  f"Calling {f['p']}, {f['sir']}."))
intent("phone", ["send {p} a whatsapp saying {m}", "whatsapp {p}: {m}", "message {p} on whatsapp that {m}",
                 "text {p} on whatsapp {m}", "{p} ko whatsapp karo ki {m}", "tell {p} on whatsapp {m}"],
       ["drop {p} a whatsapp: {m}", "ping {p} on whatsapp saying {m}"],
       lambda f: ([("phone_send_message", {"app": "whatsapp", "to": f["p"], "text": f["m"]})],
                  f"WhatsApp sent to {f['p']}.", f"Sent it to {f['p']} on WhatsApp, {f['sir']}."))
intent("phone", ["sms {p} {m}", "send a text to {p} saying {m}", "text {p}: {m}", "send an sms to {p} that {m}"],
       ["shoot {p} a text, {m}"],
       lambda f: ([("phone_send_message", {"app": "sms", "to": f["p"], "text": f["m"]})], f"SMS sent to {f['p']}.",
                  f"Text sent to {f['p']}, {f['sir']}."))
intent("phone", ["any new notifications", "what's on my phone", "did i get any messages", "check my phone notifications",
                 "any missed calls", "what notifications do i have", "phone lo emaina notifications unnaya"],
       ["anything new on my mobile", "catch me up on my phone"],
       lambda f: ([("phone_notifications", {})], "WhatsApp: Rahul - 'bro notes?'; Missed call: +91 98xxxx1234; Swiggy: order delivered.",
                  f"Rahul asked for the notes on WhatsApp, there's one missed call, and your Swiggy order was delivered, {f['sir']}."))
intent("phone", ["how much battery does my phone have", "phone battery", "is my phone charging", "phone status",
                 "how's my phone doing"], ["is my mobile charged"],
       lambda f: ([("phone_status", {})], "Pixel 8: battery 46%, not charging, Wi-Fi connected, 22 GB free.",
                  f"Your phone is at 46 percent and not charging, {f['sir']}."))
intent("phone", ["open {pa} on my phone", "launch {pa} on the phone", "phone lo {pa} open cheyyi", "start {pa} on mobile"],
       ["bring up {pa} on my phone"],
       lambda f: ([("phone_open", {"target": f["pa"]})], f"Opened {f['pa']} on the phone.", f"{f['pa']} is open on your phone, {f['sir']}."))
intent("phone", ["answer the call", "pick up", "answer it on speaker", "receive the call"], ["take this call"],
       lambda f: ([("phone_call_control", {"action": "answer"})], "Answered, on speaker.", f"You're connected, {f['sir']}."))
intent("phone", ["hang up", "end the call", "cut the call"], ["disconnect"],
       lambda f: ([("phone_call_control", {"action": "end"})], "Call ended.", f"Call ended, {f['sir']}."))
intent("phone", ["reject this call", "decline the call", "i don't want to take this call"], ["ignore this caller"],
       lambda f: ([("phone_call_control", {"action": "decline"})], "Declined.", f"Declined, {f['sir']}."))
intent("phone", ["read my last {n} texts", "show my latest sms", "what texts did i get", "read my messages"],
       ["any new sms"],
       lambda f: ([("phone_texts", {"count": f["n"]})], "1. AX-HDFCBK: Rs 450 debited for UPI. 2. JIO: data 80% used.",
                  f"You spent 450 rupees on UPI, and Jio says 80 percent of your data is used, {f['sir']}."))
intent("phone", ["what's {p}'s number", "find {p} in my contacts", "do i have {p}'s number"], ["look up {p}'s contact"],
       lambda f: ([("phone_contacts", {"query": f["p"]})], f"{f['p']}: +91 9xxxxx{random.randint(1000, 9999)}",
                  f"Found {f['p']} in your contacts, {f['sir']}."))
intent("phone", ["go home on my phone", "press back on the phone", "lock my phone"], ["phone home screen"],
       lambda f: ([("phone_key", {"key": {"go home on my phone": "home", "press back on the phone": "back",
                                          "lock my phone": "lock", "phone home screen": "home"}[f["_t"]]})], "Done.", f"Done, {f['sir']}."))
intent("phone", ["answer my calls for me while i'm busy", "turn on call guard", "handle my calls jarvis"],
       ["screen my calls"],
       lambda f: ([("call_guard", {"mode": "jarvis"})], "Call guard: JARVIS answers calls.", f"I'll handle your calls, {f['sir']}."))
intent("phone", ["turn off call guard", "stop answering my calls"], ["let calls ring normally"],
       lambda f: ([("call_guard", {"mode": "off"})], "Call guard off.", f"Calls will ring normally again, {f['sir']}."))

intent("tv", ["play {s} on the tv", "put {s} on the television", "tv pe {s} chalao", "play {s} on tv",
              "tv lo {s} pettu", "i want {s} on the big screen", "cast {s} to the tv"],
       ["throw {s} on the tv", "{s} on the bravia please"],
       lambda f: ([("tv_play_youtube", {"query": f["s"]})], f"Playing '{f['s']} (Official Video)' on the TV.",
                  f"{f['s']} is playing on the TV, {f['sir']}."))
intent("tv", ["turn off the tv", "switch off the television", "tv band karo"], ["kill the tv"],
       lambda f: ([("tv_power", {"action": "off"})], "TV off.", f"TV's off, {f['sir']}."))
intent("tv", ["turn on the tv", "switch on the television", "tv on karo"], ["wake up the tv"],
       lambda f: ([("tv_power", {"action": "on"})], "TV on.", f"TV's on, {f['sir']}."))
intent("tv", ["set the tv volume to {v}", "tv volume {v}", "make the tv volume {v}"], ["television sound to {v}"],
       lambda f: ([("tv_volume", {"level": f["v"]})], f"TV volume {f['v']}.", f"TV volume at {f['v']}, {f['sir']}."))
intent("tv", ["mute the tv", "tv mute karo"], ["silence the television"],
       lambda f: ([("tv_volume", {"mute": True})], "TV muted.", f"TV muted, {f['sir']}."))
intent("tv", ["open {ta} on the tv", "launch {ta} on tv", "tv lo {ta} open cheyyi"], ["start {ta} on the television"],
       lambda f: ([("tv_open", {"target": f["ta"]})], f"{f['ta']} opened on the TV.", f"{f['ta']} is up on the TV, {f['sir']}."))
intent("tv", ["what's playing on the tv", "is the tv on", "tv status"], ["what's the tv doing"],
       lambda f: ([("tv_status", {})], "TV on, volume 18, YouTube: 'Kesariya - Brahmastra'.",
                  f"The TV is on YouTube playing Kesariya at volume 18, {f['sir']}."))
intent("tv", ["search {s} on the tv", "show {s} results on tv youtube"], ["find {s} on the television"],
       lambda f: ([("tv_search", {"query": f["s"], "where": "youtube"})], "Search results shown on the TV.",
                  f"Results for {f['s']} are on the TV, {f['sir']}."))

intent("pc", ["play {s}", "play {s} on my laptop", "i want to listen to {s}", "put on some {s}", "{s} chalao",
              "{s} play cheyyi", "play {s} on youtube"], ["blast {s}", "queue up {s} on the pc"],
       lambda f: ([("play_on_pc", {"query": f["s"]})], f"Playing '{f['s']}' on YouTube in Chrome.", f"Playing {f['s']}, {f['sir']}."))
intent("pc", ["pause", "pause the music", "resume", "play it again", "stop the song for a sec"], ["hold the music"],
       lambda f: ([("media_control", {"action": "play_pause"})], "Toggled play/pause.", f"Done, {f['sir']}."))
intent("pc", ["next song", "skip this", "next track", "change the song"], ["skip ahead"],
       lambda f: ([("media_control", {"action": "next"})], "Next track.", f"Skipped, {f['sir']}."))
intent("pc", ["previous song", "go back a song", "play the last song again"], ["previous track please"],
       lambda f: ([("media_control", {"action": "previous"})], "Previous track.", f"Going back, {f['sir']}."))
intent("pc", ["open {a}", "launch {a}", "start {a} for me", "can you open {a}", "{a} kholo", "{a} open cheyyi"],
       ["fire up {a}", "get {a} running"],
       lambda f: ([("open_app", {"name": f["a"]})], f"Opened {f['a']}.", f"{f['a']} is open, {f['sir']}."))
intent("pc", ["close {a}", "quit {a}", "kill {a}", "{a} band karo"], ["shut {a}"],
       lambda f: ([("close_app", {"name": f["a"]})], f"Closed {f['a']}.", f"Closed {f['a']}, {f['sir']}."))
intent("pc", ["set volume to {v}", "volume {v} percent", "make the volume {v}", "laptop volume {v}"], ["sound at {v}"],
       lambda f: ([("set_volume", {"level": f["v"]})], f"Volume {f['v']}%.", f"Volume at {f['v']}, {f['sir']}."))
intent("pc", ["louder", "turn it up", "volume up", "increase the volume"], ["crank it up a bit"],
       lambda f: ([("set_volume", {"change": 10})], "Volume 60%.", f"Turned it up to 60, {f['sir']}."))
intent("pc", ["quieter", "volume down", "lower the volume", "too loud"], ["bring the sound down"],
       lambda f: ([("set_volume", {"change": -10})], "Volume 40%.", f"Down to 40, {f['sir']}."))
intent("pc", ["mute", "mute the laptop"], ["silence the pc"],
       lambda f: ([("set_volume", {"mute": True})], "Muted.", f"Muted, {f['sir']}."))
intent("pc", ["lock my pc", "lock the laptop", "lock the computer, i'm leaving"], ["secure the laptop"],
       lambda f: ([("lock_pc", {})], "Locked.", f"Locked, {f['sir']}."))
intent("pc", ["what did i copy", "read my clipboard", "what's on the clipboard"], ["what's copied right now"],
       lambda f: ([("get_clipboard", {})], "Clipboard: https://leetcode.com/problems/two-sum/",
                  f"You copied the LeetCode Two Sum link, {f['sir']}."))
intent("pc", ["save this file", "undo that", "select all", "new tab", "close this tab", "copy that"], ["refresh the page"],
       lambda f: ([("press_keys", {"keys": {"save this file": "ctrl+s", "undo that": "ctrl+z", "select all": "ctrl+a",
                                             "new tab": "ctrl+t", "close this tab": "ctrl+w", "copy that": "ctrl+c",
                                             "refresh the page": "f5"}[f["_t"]]})], "Pressed.", f"Done, {f['sir']}."))
intent("pc", ["type {m}", "write {m} here"], ["type out: {m}"],
       lambda f: ([("type_text", {"text": f["m"]})], "Typed.", f"Typed it, {f['sir']}."))
intent("pc", ["which windows are open", "what apps are running"], ["list my open windows"],
       lambda f: ([("list_windows", {})], "Chrome - LeetCode; VS Code - jarvis; Spotify", f"Chrome, VS Code and Spotify are open, {f['sir']}."))
intent("pc", ["switch to {a}", "go to {a}", "bring {a} to the front"], ["show me {a}"],
       lambda f: ([("focus_window", {"title": f["a"]})], f"Switched to {f['a']}.", f"Here's {f['a']}, {f['sir']}."))
intent("pc", ["how is my laptop doing", "check my pc health", "why is my laptop slow", "how much ram is free",
              "what's eating my cpu"], ["is my system ok"],
       lambda f: ([("pc_health", {})], "CPU 34%, RAM 81% (Chrome 3.1 GB, VS Code 1.4 GB), disk 51% used, battery 78%.",
                  f"RAM is at 81 percent, mostly Chrome and VS Code. Closing a few tabs would help, {f['sir']}."))

intent("info", ["weather in {c}", "will it rain in {c} today", "how hot is it in {c}", "{c} weather"],
       ["is it cold in {c} right now"],
       lambda f: ([("get_weather", {"city": f["c"]})], f"{f['c']}: 27 C, partly cloudy, 20% chance of rain.",
                  f"It's 27 degrees and partly cloudy in {f['c']}, with a small chance of rain, {f['sir']}."))
intent("info", ["what's the weather", "do i need an umbrella today", "how's the weather outside"], ["weather update"],
       lambda f: ([("get_weather", {})], "Hyderabad: 24 C, 70% chance of rain this evening.",
                  f"24 degrees with a 70 percent chance of rain this evening. Take an umbrella, {f['sir']}."))
intent("info", ["open {site}", "go to {site}", "take me to {site}", "{site} kholo"], ["pull up {site}"],
       lambda f: ([("open_url", {"target": f["site"]})], f"Opened {f['site']}.", f"{f['site'].capitalize()} is open, {f['sir']}."))
intent("info", ["{q}", "search {q}", "google {q}", "look up {q}"], ["find out {q}"],
       lambda f: ([("web_search", {"query": f["q"]})], f"Top results for '{f['q']}': ...", None))
intent("info", ["what time is it", "time please", "what's the date today"], ["what day is it"],
       lambda f: ([("current_time", {})], "Monday 23 November 2026, 18:30.", f"It's 6:30 pm, Monday the 23rd, {f['sir']}."))

intent("brain", ["remind me to {task} {w}", "add a task: {task}, {w}", "set a reminder {w} to {task}",
                 "{w} remind me to {task}"], ["don't let me forget to {task} {w}"],
       lambda f: ([("add_task", {"title": f["task"], "due": f["due"]})], "Task added.", f"I'll remind you {f['w']}, {f['sir']}."))
intent("brain", ["what are my tasks", "show my reminders", "what do i have pending", "my to-do list"], ["what's on my plate"],
       lambda f: ([("list_tasks", {})], "1. [a1b2] Submit DBMS assignment (due tomorrow 9:00) 2. [c3d4] Pay electricity bill",
                  f"Two things: the DBMS assignment due tomorrow at 9, and the electricity bill, {f['sir']}."))
intent("brain", ["remember that {fact}", "save this: {fact}", "note that {fact}"], ["keep in mind {fact}"],
       lambda f: ([("remember", {"fact": f["fact"]})], "Saved.", f"Got it, {f['sir']}."))
intent("brain", ["save a note about {top}: {m}", "make a note on {top} saying {m}"], ["jot down for {top}: {m}"],
       lambda f: ([("save_note", {"title": f["top"], "content": f["m"]})], "Note saved.", f"Saved to your notes, {f['sir']}."))
intent("brain", ["do i have any notes on {top}", "search my files for {top}", "find my documents about {top}",
                 "what do my notes say about {top}"], ["anything in my brain about {top}"],
       lambda f: ([("search_brain", {"query": f["top"]})], f"3 matches: '{f['top']} notes.pdf' p.2 ...", None))
intent("brain", ["find {file}", "where is my {file}", "search my pc for {file}"], ["locate {file}"],
       lambda f: ([("find_files", {"query": f["file"]})], f"Found: C:\\Users\\me\\Documents\\{f['file'].replace(' ', '_')}.pdf",
                  f"It's in your Documents folder, {f['sir']}."))
intent("brain", ["what do you remember about me", "list my memories"], ["what do you know about me"],
       lambda f: ([("list_memories", {})], "[m1] Exam on Monday. [m2] Likes Java.", f"I know your exam is on Monday and that you like Java, {f['sir']}."))

intent("life", ["start a {mins} minute focus session", "pomodoro for {mins} minutes", "focus mode {mins} minutes",
                "{mins} min study timer"], ["lock in for {mins} minutes"],
       lambda f: ([("focus_start", {"minutes": f["mins"]})], f"Focus {f['mins']} min started.",
                  f"Focus timer on for {f['mins']} minutes. You've got this, {f['sir']}."))
intent("life", ["stop the timer", "end focus mode"], ["cancel the pomodoro"],
       lambda f: ([("focus_stop", {})], "Stopped.", f"Timer stopped, {f['sir']}."))
intent("life", ["how much time is left", "focus status"], ["time remaining on my session"],
       lambda f: ([("focus_status", {})], "12 min left.", f"12 minutes to go, {f['sir']}."))
intent("life", ["quiz me on {deck}", "flashcards for {deck}", "next card from {deck}"], ["test me on {deck}"],
       lambda f: ([("study_next", {"deck": f["deck"]})], "Q: What is method overriding?", "Here's your question: what is method overriding?"))
intent("life", ["show my flashcard decks", "how many cards are due"], ["study stats"],
       lambda f: ([("study_decks", {})], "Java Unit 1: 6 due; DBMS Unit 2: 4 due.", f"10 cards are due, 6 in Java and 4 in DBMS, {f['sir']}."))
intent("life", ["how much did i spend this month", "my spending this month"], ["monthly expenses"],
       lambda f: ([("money_summary", {"period": "month"})], "Nov: Rs 6,240 (Food 2,900, Transport 1,100, Shopping 2,240).",
                  f"6,240 rupees so far this month, mostly on food, {f['sir']}."))
intent("life", ["how much did i spend today", "today's expenses"], ["spent anything today"],
       lambda f: ([("money_summary", {"period": "today"})], "Today: Rs 320 (Food).", f"320 rupees today, all on food, {f['sir']}."))
intent("life", ["set my monthly budget to {amt} rupees", "budget {amt} per month"], ["cap my spending at {amt}"],
       lambda f: ([("money_budget", {"amount": f["amt"]})], f"Budget Rs {f['amt']}.", f"Budget set to {f['amt']} rupees, {f['sir']}."))
intent("life", ["plan my day", "what should i do today"], ["organise my day"],
       lambda f: ([("plan_day", {})], "Tasks: DBMS assignment (due tomorrow). Habits: gym. Cards due: 10.", None))
intent("life", ["mark {hb} done", "i did {hb} today", "add a habit {hb}"], ["track {hb}"],
       lambda f: ([("habit", {"action": "add" if f["_t"].startswith(("add", "track")) else "done", "name": f["hb"]})],
                  "Habit updated.", f"Logged, {f['sir']}."))
intent("life", ["how's my crt practice going", "my coding practice progress"], ["crt progress"],
       lambda f: ([("crt_progress", {})], "Solved 24/60. Weak: recursion, strings.", f"24 of 60 solved; recursion and strings need work, {f['sir']}."))

intent("security", ["turn on sentry mode, i'm leaving", "guard the room", "activate sentry"], ["watch my room while i'm out"],
       lambda f: ([("sentry_mode", {"mode": "on"})], "Sentry armed in 30 s.", f"Sentry mode arms in 30 seconds, {f['sir']}."))
intent("security", ["turn off sentry mode", "disarm sentry"], ["stand down sentry"],
       lambda f: ([("sentry_mode", {"mode": "off"})], "Sentry off.", f"Sentry's off, {f['sir']}."))
intent("security", ["lock the pc when i walk away", "turn on presence lock"], ["auto lock when i leave"],
       lambda f: ([("presence_lock", {"mode": "on"})], "Presence lock on.", f"I'll lock it when you walk away, {f['sir']}."))
intent("security", ["switch to fast mode", "use the fast brain"], ["go fast mode"],
       lambda f: ([("switch_brain", {"mode": "fast"})], "Brain: fast.", f"Fast mode, {f['sir']}."))
intent("security", ["switch back to claude", "normal mode", "balanced brain please"], ["back to the main brain"],
       lambda f: ([("switch_brain", {"mode": "balanced"})], "Brain: balanced.", f"Back on the main brain, {f['sir']}."))

# tools that only make sense together with an earlier turn ("louder" after playing on the TV)
CONTEXT = [
    ("play {s} on the tv", [("tv_play_youtube", {"query": "{s}"})], "Playing on the TV.", "{s} is on the TV, {sir}.",
     ["louder", "turn it up", "volume up"], [("tv_volume", {"change": 5})], "TV volume 25.", "Turned the TV up, {sir}."),
    ("play {s} on the tv", [("tv_play_youtube", {"query": "{s}"})], "Playing on the TV.", "{s} is on the TV, {sir}.",
     ["mute it", "mute"], [("tv_volume", {"mute": True})], "TV muted.", "TV muted, {sir}."),
    ("play {s}", [("play_on_pc", {"query": "{s}"})], "Playing in Chrome.", "Playing {s}, {sir}.",
     ["louder", "turn it up"], [("set_volume", {"change": 10})], "Volume 60%.", "Turned it up, {sir}."),
    ("play {s}", [("play_on_pc", {"query": "{s}"})], "Playing in Chrome.", "Playing {s}, {sir}.",
     ["pause it", "stop it for a minute"], [("media_control", {"action": "play_pause"})], "Paused.", "Paused, {sir}."),
    ("call {p}", [("phone_call", {"to": "{p}"})], "Calling {p}.", "Calling {p}, {sir}.",
     ["hang up", "cut it"], [("phone_call_control", {"action": "end"})], "Call ended.", "Call ended, {sir}."),
    ("open {a}", [("open_app", {"name": "{a}"})], "Opened {a}.", "{a} is open, {sir}.",
     ["close it", "actually close that"], [("close_app", {"name": "{a}"})], "Closed {a}.", "Closed {a}, {sir}."),
]

# a tool fails, JARVIS fixes the input and tries again
RETRY = [
    ("call {p}", ("phone_call", {"to": "{p}"}), "Tool failed: no contact named '{p}'. Close matches: '{p} College', '{p} New'.",
     ("phone_call", {"to": "{p} New"}), "Calling {p} New.", "Calling {p} New, {sir}."),
    ("open {a}", ("open_app", {"name": "{a}"}), "Tool failed: no app called '{a}' found. Installed: '{a} (Microsoft Store)'.",
     ("open_app", {"name": "{a} (Microsoft Store)"}), "Opened.", "{a} is open, {sir}."),
    ("weather in {c}", ("get_weather", {"city": "{c}"}), "Tool failed: city not found: '{c}'.",
     ("get_weather", {"city": "{c}, India"}), "{c}, India: 29 C, clear.", "29 degrees and clear in {c}, {sir}."),
]

# not enough information: ask instead of guessing
CLARIFY = [("send a message", "Who should I send it to, and what should it say, {sir}?"),
           ("call", "Who should I call, {sir}?"), ("set a reminder", "What should I remind you about, and when, {sir}?"),
           ("play something on the tv", "What would you like on the TV, {sir}?"),
           ("open that app", "Which app, {sir}?"), ("text her", "Who should I text, and what should I say, {sir}?"),
           ("remind me", "Sure. What, and when, {sir}?"), ("whatsapp him that i'm late", "Who should I message, {sir}?")]

# plain conversation: no tool
CHAT = [("hi jarvis", "Good evening, {sir}. What can I do for you?"), ("thank you", "Always a pleasure, {sir}."),
        ("what is polymorphism in java", "One method name, many behaviours: overloading is decided at compile time, overriding at runtime."),
        ("tell me a joke", "I'd tell you a UDP joke, {sir}, but you might not get it."),
        ("what's 15 percent of 2400", "That's 360, {sir}."), ("explain recursion in one line",
         "A function that solves a problem by calling itself on a smaller version of it until it hits a base case."),
        ("what is normalization in dbms", "Organising tables to cut duplicate data: 1NF, 2NF, 3NF and BCNF step by step."),
        ("good night", "Good night, {sir}. I'll keep watch."), ("you're awesome", "I do try, {sir}."),
        ("what's the difference between tcp and udp", "TCP is reliable and ordered with a handshake; UDP is faster but has no delivery guarantee."),
        ("how are you", "Running at full capacity, {sir}. And you?"), ("convert 5 km to miles", "About 3.1 miles, {sir}."),
        ("what does cpu stand for", "Central Processing Unit, {sir}."), ("i'm bored", "Shall I put something on the TV, or quiz you on Java?"),
        ("what's a deadlock", "Processes stuck waiting on each other's resources forever; it needs mutual exclusion, hold and wait, no preemption and circular wait."),
        ("give me a motivational line", "Discipline beats motivation, {sir}. One more problem before you stop.")]

FACTS = ["my exam starts on monday", "my favourite language is java", "i wake up at 6", "my bike number ends with 4421",
         "rahul's birthday is on 12 march", "i don't like spicy food", "my roll number is in my wallet photo"]
FACTS_TEST = ["my mid exams end on friday", "i prefer tea over coffee"]


def sir():
    return random.choice(["sir", "sir", "sir", "boss"])


def noise(t: str) -> str:
    """Make it look like real speech-to-text / typing."""
    r = random.random()
    if r < 0.15:
        t = "jarvis " + t
    elif r < 0.22:
        t = "hey jarvis, " + t
    elif r < 0.27:
        t = t + " please"
    if random.random() < 0.25:
        t = t.capitalize()
    if random.random() < 0.06 and len(t) > 8:  # a typo
        i = random.randrange(1, len(t) - 1)
        t = t[:i] + t[i + 1] + t[i] + t[i + 2:]
    return t


def fill_tpl(tpl: str) -> dict:
    f = {"sir": sir(), "_t": tpl}
    keys = {"p": "person", "s": "song", "a": "app", "pa": "phone_app", "ta": "tv_app", "m": "msg", "c": "city",
            "top": "topic", "task": "task", "site": "site", "q": "query", "file": "file", "deck": "deck", "hb": "habit"}
    for k, pool in keys.items():
        f[k] = P(pool)
    f["v"] = random.choice([10, 15, 20, 25, 30, 40, 50, 60, 70, 80])
    f["n"] = random.choice([3, 5, 10])
    f["mins"] = random.choice([15, 20, 25, 30, 40, 45, 50, 60, 90])
    f["amt"] = random.choice([3000, 4000, 5000, 6000, 8000, 10000])
    f["fact"] = random.choice(FACTS if SPLIT == "train" else FACTS_TEST)
    f["w"], f["due"] = when()
    return f


def render(t: str, f: dict) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(f.get(m.group(1), m.group(0))), t)


def deep(o, f):
    if isinstance(o, dict):
        return {k: deep(v, f) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return type(o)(deep(x, f) for x in o)
    if isinstance(o, str):
        return render(o, f)
    return o


def persona(f):
    mem = random.sample(["Exam on Monday", "Likes Java and Telugu songs", "Lives in Hyderabad", "Wakes up at 6",
                         "Studies B.Tech CSE"], 2)
    return (f"You are J.A.R.V.I.S., the user's personal AI assistant, running on the local backup brain. You control "
            f"the user's Windows PC, Android phone and Sony Bravia TV through your tools. Replies are spoken aloud: one or "
            f"two short plain sentences, no markdown. Address the user as \"{f['sir']}\" now and then. Call a tool whenever "
            f"an action or fresh information is needed; if something essential is missing, ask briefly instead of "
            f"guessing. If a tool fails, fix the input and try once more.\nNow: Monday 23 November 2026, 18:30.\n"
            f"What you know about the user:\n- " + "\n- ".join(mem))


def tool_list(names: list[str], k: int = 12) -> list:
    """The right tools + distractors, half from the same area (hard negatives), shuffled."""
    pool = set(names)
    grp = [g for g in GROUPS.values() if any(n in g for n in names)]
    near = [t for g in grp for t in g if t not in pool]
    random.shuffle(near)
    pool.update(near[:k // 2 - len(pool) + 2])
    rest = [t for t in TOOLS if t not in pool]
    pool.update(random.sample(rest, max(0, k - len(pool))))
    out = [TOOLS[n] for n in pool if n in TOOLS]
    random.shuffle(out)
    return out


def call_msg(calls):
    return {"role": "assistant", "content": "", "tool_calls": [{"type": "function", "function": {"name": n, "arguments": a}}
                                                               for n, a in calls]}


def example(user, calls, result=None, reply=None, f=None, pre=()):
    f = f or {"sir": sir()}
    msgs = [{"role": "system", "content": persona(f)}, *pre, {"role": "user", "content": noise(user)}]
    names = [n for n, _ in calls]
    if calls:
        msgs.append(call_msg(calls))
        if result is not None and reply:
            for n, _ in calls:
                msgs.append({"role": "tool", "name": n, "content": result})
            msgs.append({"role": "assistant", "content": reply})
    else:
        msgs.append({"role": "assistant", "content": reply})
    prev = [c["function"]["name"] for m in pre for c in m.get("tool_calls", [])]
    return {"messages": msgs, "tools": tool_list(names + prev or random.sample(list(TOOLS), 1))}


def build(split: str, n_single: int, seed: int) -> list:
    global SPLIT
    SPLIT = split
    random.seed(seed)
    ex = []
    for _ in range(n_single):  # single intents, weighted evenly per intent
        g, tr, te, b = random.choice(INTENTS)
        tpl = random.choice(tr if split == "train" else te + tr[:1])
        f = fill_tpl(tpl)
        calls, result, reply = b(f)
        user = render(tpl, f)
        ex.append(example(user, calls, result if random.random() < 0.55 else None, reply, f))
    for _ in range(n_single // 6):  # two things at once
        (g1, tr1, te1, b1), (g2, tr2, te2, b2) = random.sample(INTENTS, 2)
        t1, t2 = (random.choice(tr1 if split == "train" else te1), random.choice(tr2 if split == "train" else te2))
        if len(t1.split()) < 3 or len(t2.split()) < 3:  # "louder" / "pause" only make sense on their own
            continue
        f1, f2 = fill_tpl(t1), fill_tpl(t2)
        f2["sir"] = f1["sir"]
        c1, r1, rep1 = b1(f1)
        c2, r2, rep2 = b2(f2)
        joiner = random.choice([" and ", ", then ", " and also ", ". also "])
        reply = None
        if rep1 and rep2:
            reply = rep1.rstrip(".").rsplit(",", 1)[0] + ", and " + rep2[0].lower() + rep2[1:]
        ex.append(example(render(t1, f1) + joiner + render(t2, f2), c1 + c2, "Done." if reply else None, reply, f1))
    for _ in range(n_single // 10):  # follow-ups that depend on the earlier turn
        first, c1, r1, rep1, seconds, c2, r2, rep2 = random.choice(CONTEXT)
        f = fill_tpl(first)
        pre = [{"role": "user", "content": render(first, f)}, call_msg(deep(c1, f)),
               *[{"role": "tool", "name": n, "content": render(r1, f)} for n, _ in c1],
               {"role": "assistant", "content": render(rep1, f)}]
        ex.append(example(random.choice(seconds), deep(c2, f), render(r2, f), render(rep2, f), f, pre))
    for _ in range(n_single // 14):  # fix-and-retry after a failed tool
        user, c1, err, c2, r2, rep2 = random.choice(RETRY)
        f = fill_tpl(user)
        msgs = [{"role": "system", "content": persona(f)}, {"role": "user", "content": noise(render(user, f))},
                call_msg([deep(c1, f)]), {"role": "tool", "name": c1[0], "content": render(err, f)},
                call_msg([deep(c2, f)]), {"role": "tool", "name": c2[0], "content": render(r2, f)},
                {"role": "assistant", "content": render(rep2, f)}]
        ex.append({"messages": msgs, "tools": tool_list([c1[0]])})
    for _ in range(n_single // 16):  # ask, don't guess
        q, a = random.choice(CLARIFY)
        f = {"sir": sir()}
        ex.append(example(q, [], None, render(a, f), f))
    for _ in range(n_single // 9):  # just talk
        q, a = random.choice(CHAT)
        f = {"sir": sir()}
        ex.append(example(q, [], None, render(a, f), f))
    random.shuffle(ex)
    return ex


def check(rows):
    """Every call must use a real tool with allowed argument names and enum values."""
    bad = 0
    for e in rows:
        for m in e["messages"]:
            for c in m.get("tool_calls", []):
                n, a = c["function"]["name"], c["function"]["arguments"]
                p = TOOLS[n]["function"]["parameters"].get("properties", {})
                for k, v in a.items():
                    if k not in p or ("enum" in p[k] and v not in p[k]["enum"]):
                        bad += 1
                        print("BAD", n, k, v)
    return bad


if __name__ == "__main__":
    train = build("train", 2600, 7)
    test = build("test", 260, 99)
    assert check(train) + check(test) == 0
    for name, rows in (("train", train), ("test", test)):
        (OUT / f"{name}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    used = {c["function"]["name"] for e in train for m in e["messages"] for c in m.get("tool_calls", [])}
    kinds = {"tool": 0, "multi": 0, "chat": 0}
    for e in train:
        calls = [c for m in e["messages"] for c in m.get("tool_calls", [])]
        kinds["chat" if not calls else "multi" if len(calls) > 1 else "tool"] += 1
    print(f"train {len(train)}  test {len(test)}  tools used {len(used)}/{len(TOOLS)}  mix {kinds}")
