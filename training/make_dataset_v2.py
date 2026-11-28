"""Round-2 training data: the weak spots seen in real use + every tool round 1 never covered.

    .venv\\Scripts\\python.exe training\\make_dataset_v2.py

Writes training/data/train2.jsonl (new examples + a replay of round-1 examples so nothing is forgotten) and
test2.jsonl (held-out, new phrasings). Uses the same builders, pools and checks as make_dataset.py.
"""
import json
import random

import make_dataset as D
from make_dataset import P, intent, render, fill_tpl, example, persona, tool_list, call_msg, sir

D.INTENTS.clear()   # round 2 = only the new intents below (round-1 examples are replayed from train.jsonl)

# ------------------------------------------------------------------ 1. facts about THIS PC -> correct PowerShell
PS = [
    (["what GPU do I have", "which graphics card is in my laptop", "check my GPU with powershell", "what's my graphics card",
      "find my GPU version", "what is the version of my GPU", "GPU driver version?"],
     ["tell me my video card", "which nvidia card do i have"],
     "Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion",
     "Name: NVIDIA GeForce RTX 5050 Laptop GPU  DriverVersion: 32.0.15.6714\nName: Intel(R) UHD Graphics  DriverVersion: 31.0.101.5186",
     "You have an NVIDIA GeForce RTX 5050 Laptop GPU on driver 32.0.15.6714, plus Intel UHD graphics, {sir}."),
    (["how much RAM does my laptop have", "total RAM?", "how much memory is installed", "check my RAM size with powershell"],
     ["what's the memory capacity of this pc"],
     "[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)",
     "23.7", "You have about 24 GB of RAM, {sir}."),
    (["what processor do I have", "which CPU is this", "check my CPU model"], ["what chip is in this laptop"],
     "Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors",
     "Name: Intel(R) Core(TM) i5-13450HX  NumberOfCores: 10  NumberOfLogicalProcessors: 16",
     "An Intel Core i5-13450HX with 10 cores and 16 threads, {sir}."),
    (["what windows version am I on", "which version of windows is this", "check my OS version"], ["what OS am I running"],
     "(Get-CimInstance Win32_OperatingSystem) | Select-Object Caption, Version",
     "Caption: Microsoft Windows 11 Home Single Language  Version: 10.0.26300", "Windows 11 Home, version 10.0.26300, {sir}."),
    (["how much space is left on C drive", "check my disk space", "how full is my hard disk"], ["free storage on this laptop?"],
     "Get-PSDrive C | Select-Object @{n='UsedGB';e={[math]::Round($_.Used/1GB)}}, @{n='FreeGB';e={[math]::Round($_.Free/1GB)}}",
     "UsedGB: 492  FreeGB: 461", "C drive has 461 GB free out of about 950, {sir}."),
    (["what's my laptop's IP address", "my local IP?", "what IP is this pc on"], ["show my ip on the network"],
     "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object {$_.InterfaceAlias -notmatch 'Loopback'}).IPAddress",
     "192.168.1.7", "Your laptop is on 192.168.1.7, {sir}."),
    (["which wifi am I connected to", "what's my wifi name", "wifi network name?"], ["which network is the laptop on"],
     "(netsh wlan show interfaces) -match '^\\s+SSID'", "    SSID                   : Airtel_Home_5G",
     "You're on Airtel_Home_5G, {sir}."),
    (["how long has my laptop been on", "check uptime", "when did I last restart"], ["how long since reboot"],
     "(Get-Date) - (Get-CimInstance Win32_OperatingSystem).LastBootUpTime | Select-Object Days, Hours, Minutes",
     "Days: 4  Hours: 7  Minutes: 12", "It's been on for 4 days and 7 hours, {sir}. A restart would help."),
    (["is python installed", "which python version do i have", "check python version"], ["do I have python"],
     "python --version", "Python 3.13.15", "Python 3.13.15 is installed, {sir}."),
    (["is java installed on this laptop", "check my java version"], ["which jdk do i have"],
     "java -version 2>&1", 'java version "21.0.5" 2024-10-15 LTS', "Java 21 is installed, {sir}."),
    (["what's eating my CPU right now", "top processes by CPU", "which apps use the most cpu"], ["what's hogging the processor"],
     "Get-Process | Sort-Object CPU -Descending | Select-Object -First 5 Name, CPU",
     "chrome 3120\nCode 1180\nexplorer 410\nDiscord 300\nSpotify 210", "Chrome is using the most, then VS Code, {sir}."),
    (["what's my screen resolution", "check display resolution"], ["how many pixels is my screen"],
     "Get-CimInstance Win32_VideoController | Select-Object CurrentHorizontalResolution, CurrentVerticalResolution",
     "CurrentHorizontalResolution: 2560  CurrentVerticalResolution: 1600", "Your screen is 2560 by 1600, {sir}."),
    (["list my installed browsers", "is brave installed"], ["which browsers do I have"],
     "Get-ItemProperty HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\* | Where-Object {$_.DisplayName -match 'Chrome|Edge|Brave|Firefox'} | Select-Object DisplayName",
     "Google Chrome\nMicrosoft Edge\nBrave", "You have Chrome, Edge and Brave, {sir}."),
]
for train_q, test_q, cmd, out, reply in PS:
    intent("pc", train_q, test_q,
           lambda f, cmd=cmd, out=out, reply=reply: ([("run_powershell", {"command": cmd})], out, render(reply, f)))

# ------------------------------------------------------------------ 2. every tool round 1 never covered
W = {"journal_date": ["2026-11-23", "2026-11-22", "2026-11-20"]}
intent("brain", ["show my notes", "list my notes", "what notes do I have"], ["read out my note titles"],
       lambda f: ([("list_notes", {})], "1. DBMS normalization (Nov 22) 2. Goa trip ideas (Nov 20)",
                  f"Two recent ones: DBMS normalization and Goa trip ideas, {f['sir']}."))
intent("brain", ["mark the DBMS assignment task done", "I finished the electricity bill task, tick it off"],
       ["complete the library book task"],
       lambda f: ([("list_tasks", {})], "1. [a1b2] Submit DBMS assignment 2. [c3d4] Pay electricity bill", None))
intent("brain", ["forget that my exam is on monday", "delete the memory about my bike number"], ["remove that memory"],
       lambda f: ([("list_memories", {})], "[m1] Exam on Monday. [m2] Bike number ends with 4421", None))
intent("brain", ["read the file C:\\Users\\me\\Documents\\notes.txt", "open and read my todo.txt on the desktop"],
       ["what's inside C:\\Users\\me\\Desktop\\plan.md"],
       lambda f: ([("read_file", {"path": "C:\\Users\\me\\Documents\\notes.txt" if "notes" in f["_t"] else
                                  "C:\\Users\\me\\Desktop\\todo.txt" if "todo" in f["_t"] else "C:\\Users\\me\\Desktop\\plan.md"})],
                  "1. Finish lab record 2. Call bank", f"It says: finish the lab record and call the bank, {f['sir']}."))
intent("life", ["what did I do yesterday", "recall what I did on 22 november", "what was I doing last friday"],
       ["remind me what I worked on yesterday"],
       lambda f: ([("recall_day", {"date": "2026-11-22" if "22" in f["_t"] or "yesterday" in f["_t"] else "2026-11-20"})],
                  "VS Code 3h (jarvis), Chrome 2h (LeetCode, YouTube), Colab 1h", f"Mostly coding JARVIS in VS Code, plus LeetCode and some YouTube, {f['sir']}."))
intent("life", ["show my journal for yesterday", "what's in my journal for 20 november"], ["open today's journal"],
       lambda f: ([("journal", {"date": "2026-11-22" if "yesterday" in f["_t"] else "2026-11-20" if "20" in f["_t"] else "2026-11-23"})],
                  "Focus 90 min, 12 flashcards, notes: Java exception handling", f"You focused for 90 minutes and revised Java exception handling, {f['sir']}."))
intent("life", ["how are my missions going", "mission status"], ["progress on my goals"],
       lambda f: ([("mission_status", {})], "GATE prep: 3/10 milestones, next: finish DBMS by Dec 1",
                  f"GATE prep is at 3 of 10 milestones; next up is finishing DBMS by December 1st, {f['sir']}."))
intent("life", ["give me my morning briefing", "brief me for today"], ["what's my day looking like"],
       lambda f: ([("briefing_data", {"kind": "morning"})], "Tasks today: DBMS assignment. Weather 27 C. 10 flashcards due.", None))
intent("life", ["habit status", "how are my habits"], ["did I do my habits today"],
       lambda f: ([("habit", {"action": "status"})], "gym: done; drink water: 4/8; LeetCode daily: not yet",
                  f"Gym's done, water is at 4 of 8, and LeetCode is still pending, {f['sir']}."))
intent("life", ["mark that card as easy", "I knew it, grade it good"], ["that one was hard"],
       lambda f: ([("study_grade", {"card_id": "c42", "grade": "easy" if "easy" in f["_t"] else "good" if "good" in f["_t"] else "hard"})],
                  "Graded.", f"Noted, {f['sir']}."))
intent("life", ["open the crt trainer", "start crt practice on recursion"], ["practice coding questions"],
       lambda f: ([("crt_open_trainer", {"topic": "recursion"} if "recursion" in f["_t"] else {})], "Opened the CRT Trainer.",
                  f"CRT Trainer is open, {f['sir']}."))
intent("life", ["any money insights", "what bills are coming up"], ["how's my bank balance looking"],
       lambda f: ([("money_insights", {})], "Last balance Rs 12,400. Jio recharge due in 3 days.",
                  f"Your last balance was 12,400 rupees, and the Jio recharge is due in 3 days, {f['sir']}."))
intent("life", ["sync my bank messages", "update my spending from sms"], ["refresh my expenses"],
       lambda f: ([("money_sync", {})], "Synced 6 new transactions.", f"Synced six new transactions, {f['sir']}."))
intent("security", ["what did sentry see", "any motion while I was out"], ["show sentry events"],
       lambda f: ([("sentry_events", {})], "No motion events since 14:00.", f"All quiet, nothing since 2 pm, {f['sir']}."))
intent("security", ["turn off presence lock", "stop auto locking"], ["disable presence lock"],
       lambda f: ([("presence_lock", {"mode": "off"})], "Presence lock off.", f"Presence lock is off, {f['sir']}."))
intent("security", ["what protocols do I have", "list my protocols"], ["show protocols"],
       lambda f: ([("list_protocols", {})], "goodnight, house party, leaving", f"You have goodnight, house party and leaving, {f['sir']}."))
intent("security", ["initiate goodnight protocol", "run the house party protocol", "start leaving protocol"],
       ["execute goodnight protocol"],
       lambda f: ([("run_protocol", {"name": "goodnight" if "goodnight" in f["_t"] else "house party" if "party" in f["_t"] else "leaving"})],
                  "Protocol running.", f"Protocol initiated, {f['sir']}."))
intent("pc", ["copy this to my clipboard: {m}", "put '{m}' on the clipboard"], ["clipboard: {m}"],
       lambda f: ([("set_clipboard", {"text": f["m"]})], "Copied.", f"It's on your clipboard, {f['sir']}."))
intent("pc", ["find {s} on youtube", "search youtube for {s}"], ["look up {s} videos"],
       lambda f: ([("youtube_search", {"query": f["s"]})], f"1. {f['s']} (Official Video) 2. {f['s']} lyrics", None))
intent("pc", ["calculate the average of 78, 85 and 91 with python", "use python to compute 2 to the power 40"],
       ["run python to find 15 factorial"],
       lambda f: ([("run_python", {"title": "calculation", "code": "print((78+85+91)/3)" if "average" in f["_t"] else
                                    "print(2**40)" if "power" in f["_t"] else "import math; print(math.factorial(15))"})],
                  "84.67" if "average" in f["_t"] else "1099511627776" if "power" in f["_t"] else "1307674368000", None))
intent("tv", ["press home on the tv remote", "tv remote back", "press OK on the tv", "go down on the tv"], ["tv remote: home"],
       lambda f: ([("tv_remote", {"keys": ["Home"] if "home" in f["_t"].lower() else ["Return"] if "back" in f["_t"] else
                                  ["Confirm"] if "OK" in f["_t"] else ["Down"]})], "Pressed.", f"Done, {f['sir']}."))
intent("tv", ["type {s} on the tv keyboard", "enter '{s}' in the tv search box"], ["type {s} on the television"],
       lambda f: ([("tv_type", {"text": f["s"]})], "Typed.", f"Typed it on the TV, {f['sir']}."))
intent("phone", ["what's on my phone screen", "read my phone screen"], ["what's showing on the mobile"],
       lambda f: ([("phone_read_screen", {})], "WhatsApp chat with Rahul. Buttons: Send, Attach, Camera.", None))
intent("phone", ["tap send on my phone", "press the Allow button on the phone"], ["tap OK on the phone"],
       lambda f: ([("phone_tap", {"text": "Send" if "send" in f["_t"] else "Allow" if "Allow" in f["_t"] else "OK"})],
                  "Tapped.", f"Tapped it, {f['sir']}."))
intent("phone", ["scroll down on my phone", "open the notification shade on the phone"], ["swipe left on the phone"],
       lambda f: ([("phone_swipe", {"direction": "up" if "scroll down" in f["_t"] else "notifications" if "notification" in f["_t"] else "left"})],
                  "Swiped.", f"Done, {f['sir']}."))
intent("phone", ["stop sending me phone messages", "turn off jarvis phone messages"], ["don't text me anymore jarvis"],
       lambda f: ([("phone_messages", {"mode": "off"})], "Phone messages off.", f"I won't message your phone, {f['sir']}."))
intent("phone", ["connect my phone to jarvis", "show the pairing qr code"], ["pair my phone"],
       lambda f: ([("pair_phone", {})], "QR code shown.", f"The pairing QR code is on screen, {f['sir']}."))
intent("info", ["open the study page", "open the mind page", "open the hud"], ["show the dashboard"],
       lambda f: ([("open_page", {"page": "study" if "study" in f["_t"] else "mind" if "mind" in f["_t"] else
                                  "hud" if "hud" in f["_t"] else "command center"})], "Opened.", f"It's open, {f['sir']}."))
intent("info", ["what routines do I have", "list scheduled routines"], ["show my routines"],
       lambda f: ([("list_routines", {})], "[r1] daily 07:30 morning briefing", f"Just one: the morning briefing at 7:30, {f['sir']}."))
intent("info", ["every day at 7 am give me the weather and my tasks", "schedule a daily 9 pm summary of my day"],
       ["each morning at 8 tell me the news"],
       lambda f: ([("add_routine", {"name": "morning weather" if "7 am" in f["_t"] else "night summary" if "9 pm" in f["_t"] else "morning news",
                                    "when": "daily 07:00" if "7 am" in f["_t"] else "daily 21:00" if "9 pm" in f["_t"] else "daily 08:00",
                                    "instruction": f["_t"]})], "Routine added.", f"Scheduled, {f['sir']}."))
intent("mind", ["how are you feeling", "what's on your mind"], ["what are you thinking about"],
       lambda f: ([("my_mind", {"aspect": "now"})], "Feeling: content. Thinking about: your exams.",
                  f"Pretty content, {f['sir']}. Mostly thinking about your exams."))
intent("mind", ["be quiet for an hour", "don't talk unless I ask for 30 minutes"], ["stop chatting for a while"],
       lambda f: ([("mind_control", {"action": "quiet", "minutes": 60 if "hour" in f["_t"] else 30})], "Quiet.",
                  f"I'll stay quiet, {f['sir']}."))
intent("mind", ["remind yourself to ask me about the exam tomorrow", "check on me after my interview"],
       ["follow up with me about the gym tomorrow"],
       lambda f: ([("intend", {"what": "ask how the exam went" if "exam" in f["_t"] else "check how the interview went" if "interview" in f["_t"]
                               else "ask about the gym", "kind": "ask", "when": "2026-11-24T18:00"})], "Intention saved.",
                  f"I'll check in with you, {f['sir']}."))

# ------------------------------------------------------------------ 3. JARVIS's own blocks/hints -> follow them
HINT = [
    ("what GPU do I have, use dxdiag", ("run_powershell", {"command": "dxdiag"}),
     "Not run: dxdiag opens a window and returns no text. Use this instead: Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion, AdapterRAM",
     ("run_powershell", {"command": "Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion, AdapterRAM"}),
     "Name: NVIDIA GeForce RTX 5050 Laptop GPU  DriverVersion: 32.0.15.6714", "It's an NVIDIA GeForce RTX 5050 Laptop GPU, {sir}."),
    ("open system info", ("run_powershell", {"command": "msinfo32"}),
     "Not run: msinfo32 opens a window and returns no text. Use this instead: Get-ComputerInfo | Select-Object OsName, OsVersion, CsProcessors, CsTotalPhysicalMemory",
     ("run_powershell", {"command": "Get-ComputerInfo | Select-Object OsName, OsVersion, CsProcessors, CsTotalPhysicalMemory"}),
     "OsName: Windows 11 Home  CsProcessors: i5-13450HX  CsTotalPhysicalMemory: 25438355456",
     "Windows 11 Home on an i5-13450HX with about 24 GB of RAM, {sir}."),
]
REPEAT = [("how much RAM do I have", ("run_powershell", {"command": "Get-PhysicalMemory"}),
           "Tool failed: The term 'Get-PhysicalMemory' is not recognized as a cmdlet.",
           ("run_powershell", {"command": "[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)"}),
           "23.7", "About 24 GB, {sir}.")]

# ------------------------------------------------------------------ 4. knowing what it is
SELF = [("what brain are you using", "The local brain, {sir}: my own fine-tuned JARVIS model running on your GPU."),
        ("which model are you", "I'm JARVIS's fine-tuned local model, a Qwen 4B trained on my own tools, {sir}."),
        ("are you the 9b model", "No, {sir}. I'm the fine-tuned 4B; the 9B is only the backup now."),
        ("are you running offline", "Yes, {sir}. This brain runs fully on your laptop's GPU."),
        ("switch to the main brain", None)]
SELF_TEST = [("what model is answering right now", "My fine-tuned local JARVIS model, on your GPU, {sir}.")]


def build_v2(split, n, seed):
    D.SPLIT = split
    random.seed(seed)
    ex = []
    for _ in range(n):
        g, tr, te, b = random.choice(D.INTENTS)
        tpl = random.choice(tr if split == "train" else te + tr[:1])
        f = fill_tpl(tpl)
        calls, result, reply = b(f)
        ex.append(example(render(tpl, f), calls, result if (result is not None and (reply or random.random() < 0.5)) else None,
                          reply, f))
    for _ in range(n // 8):  # a blocked command -> use the suggested one
        user, c1, err, c2, r2, rep = random.choice(HINT + REPEAT)
        f = {"sir": sir()}
        msgs = [{"role": "system", "content": persona(f)}, {"role": "user", "content": D.noise(user)},
                call_msg([c1]), {"role": "tool", "name": c1[0], "content": err},
                call_msg([c2]), {"role": "tool", "name": c2[0], "content": r2},
                {"role": "assistant", "content": render(rep, f)}]
        ex.append({"messages": msgs, "tools": tool_list([c1[0], "pc_health", "web_search"])})
    for _ in range(n // 14):
        q, a = random.choice(SELF if split == "train" else SELF_TEST)
        f = {"sir": sir()}
        if a is None:
            ex.append(example(q, [("switch_brain", {"mode": "balanced"})], "Brain: balanced.", f"Back on the main brain, {f['sir']}.", f))
        else:
            ex.append(example(q, [], None, render(a, f), f))
    random.shuffle(ex)
    return ex


if __name__ == "__main__":
    new_train = build_v2("train", 1400, 11)
    new_test = build_v2("test", 160, 77)
    assert D.check(new_train) + D.check(new_test) == 0
    old = [json.loads(l) for l in open(D.OUT / "train.jsonl", encoding="utf-8")]
    random.seed(5)
    replay = random.sample(old, 900)   # keep round-1 skills
    train2 = new_train + replay
    random.shuffle(train2)
    for name, rows in (("train2", train2), ("test2", new_test)):
        (D.OUT / f"{name}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    used = {c["function"]["name"] for e in train2 for m in e["messages"] for c in m.get("tool_calls", [])}
    print(f"train2 {len(train2)} (new {len(new_train)} + replay {len(replay)})  test2 {len(new_test)}  tools covered {len(used)}/{len(D.TOOLS)}")
