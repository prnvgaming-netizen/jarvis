"""Round-3 training data: the exact confusions left after round 2, taught as contrasts.

    python make_dataset_v3.py

Every example puts the tool it gets confused with in the tool list too, so the model learns the difference.
Train phrasings are new; the round-2 test phrasings ("clipboard: ...", "remove that memory", "what's my day looking
like", "remind me what I worked on yesterday") stay held out, so test2 still measures generalisation.
Writes data/train3.jsonl (contrasts + replay of rounds 1-2) and data/test3.jsonl (fresh held-out phrasings).
"""
import json
import random

import make_dataset as D
from make_dataset import example, fill_tpl, render, tool_list

# (right tool, confusable tool, train phrasings, test phrasings, builder -> (calls, result, reply))
C = []


def contrast(right, other, train, test, build):
    C.append((right, other, train, test, build))


Y = "2026-11-22"
# 1. recall_day = what I DID (activity log); journal = what I WROTE / the daily journal page
contrast("recall_day", "journal",
         ["what did I get up to yesterday", "how did I spend yesterday", "what was I doing yesterday",
          "what did I work on yesterday", "which apps did I use yesterday", "recap my yesterday",
          "what did I do on 20 november", "what was I busy with last friday", "tell me what I did yesterday"],
         ["what did I do the day before", "summarize my activity from yesterday", "how much did I code yesterday"],
         lambda f: ([("recall_day", {"date": "2026-11-20" if ("20" in f["_t"] or "friday" in f["_t"]) else Y})],
                    "VS Code 3h (jarvis), Chrome 2h (LeetCode, YouTube), Colab 1h",
                    f"Mostly coding JARVIS in VS Code, plus LeetCode and some YouTube, {f['sir']}."))
contrast("journal", "recall_day",
         ["open my journal for yesterday", "read yesterday's journal entry", "show the journal page for 20 november",
          "what did I write in my journal yesterday"],
         ["pull up my journal from yesterday"],
         lambda f: ([("journal", {"date": "2026-11-20" if "20" in f["_t"] else Y})],
                    "Focus 90 min, 12 flashcards, notes: Java exception handling",
                    f"You focused for 90 minutes and revised Java exception handling, {f['sir']}."))
# 2. set_clipboard = put text ON it; get_clipboard = read what's on it
contrast("set_clipboard", "get_clipboard",
         ["clipboard this: {m}", "on my clipboard: {m}", "set my clipboard to {m}", "copy '{m}'",
          "save '{m}' to the clipboard", "put this in clipboard - {m}", "copy the text {m}", "clip: {m}"],
         ["copy to clipboard: {m}", "clipboard it: {m}"],
         lambda f: ([("set_clipboard", {"text": f["m"]})], "Copied.", f"It's on your clipboard, {f['sir']}."))
contrast("get_clipboard", "set_clipboard",
         ["what's on my clipboard", "read my clipboard", "what did I copy", "paste what's in the clipboard to me"],
         ["what's in my clipboard right now"],
         lambda f: ([("get_clipboard", {})], "https://leetcode.com/problems/two-sum",
                    f"A LeetCode link: the Two Sum problem, {f['sir']}."))
# 3. removing a memory: look them up first (forget needs the id)
contrast("list_memories", "forget",
         ["delete that memory", "forget what I just told you", "erase that from your memory", "drop that memory",
          "remove the memory about my exam", "you can forget that", "wipe that memory"],
         ["get rid of that memory", "un-remember that"],
         lambda f: ([("list_memories", {})], "[m1] Exam on Monday. [m2] Bike number ends with 4421", None))
# 4. what's on today = briefing_data; plan_day = BUILD a schedule
contrast("briefing_data", "plan_day",
         ["what's on today", "what does my day look like", "how's today shaping up", "anything on for today",
          "run me through today", "what have I got today"],
         ["what's the plan for today looking like", "give me today's rundown"],
         lambda f: ([("briefing_data", {"kind": "morning"})],
                    "Tasks today: DBMS assignment. Weather 27 C. 10 flashcards due.",
                    f"Today it's the DBMS assignment and 10 flashcards; 27 degrees out, {f['sir']}."))
contrast("plan_day", "briefing_data",
         ["plan my day", "make me a schedule for today", "build a timetable for today", "organise my day into blocks"],
         ["schedule my day for me"],
         lambda f: ([("plan_day", {})], "Plan: 9-11 DBMS assignment, 11:15-12 flashcards, 14-16 LeetCode",
                    f"Planned: DBMS from 9 to 11, flashcards before noon, LeetCode in the afternoon, {f['sir']}."))
# 5. "pull up / bring up <site> web" = open_url (a site), not focus_window
SITES = ["whatsapp web", "youtube", "gmail", "github", "instagram", "chatgpt", "amazon"]
contrast("open_url", "focus_window",
         ["pull up {site}", "bring up {site}", "get {site} up", "load {site}", "jarvis pull up {site}"],
         ["fire up {site}", "throw {site} on the screen"],
         lambda f: ([("open_url", {"target": f["site"].replace(" web", "")})], "Opened.",
                    f"{f['site'].title()} is open, {f['sir']}."))


def build(split, n, seed):
    D.SPLIT = split
    random.seed(seed)
    out = []
    for _ in range(n):
        right, other, tr, te, b = random.choice(C)
        tpl = random.choice(tr if split == "train" else te)
        f = fill_tpl(tpl)
        f["site"] = random.choice(SITES)
        calls, result, reply = b(f)
        e = example(render(tpl, f), calls, result if (result is not None and reply and random.random() < 0.6) else None,
                    reply, f)
        e["tools"] = tool_list([right, other])  # the confusable tool is always on the menu
        out.append(e)
    return out


if __name__ == "__main__":
    new_train, test3 = build("train", 520, 31), build("test", 80, 97)
    assert D.check(new_train) + D.check(test3) == 0
    rows = lambda n: [json.loads(l) for l in open(D.OUT / n, encoding="utf-8") if l.strip()]
    random.seed(6)
    replay = random.sample(rows("train2.jsonl"), 700) + random.sample(rows("train.jsonl"), 250)
    train3 = new_train + replay
    random.shuffle(train3)
    for name, r in (("train3", train3), ("test3", test3)):
        (D.OUT / f"{name}.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in r) + "\n", encoding="utf-8")
    print(f"train3 {len(train3)} (contrasts {len(new_train)} + replay {len(replay)})  test3 {len(test3)}")
