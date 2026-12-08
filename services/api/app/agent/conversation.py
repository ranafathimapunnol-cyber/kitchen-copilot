"""Ordinary conversation and intent categories for Kitchen Copilot (5 Dec 2026).

Greetings, "how are you", wellbeing ("I'm not well today"), thanks,
goodbyes, "who are you", "what can you do" and follow-ups ("Are you sure?",
"Why?", "Tell me more", "How did you do that?") are recognised here, before
any tool or model runs, and answered without touching campus records. They
never start, continue or inherit an operational request, and they do not
depend on Gemini.

Messages are read after normalising (`normalize`): case, punctuation,
repeated letters ("hellooooo", "heyy") and common chat spellings ("hy",
"are u fine", "im not well") are evened out word by word. A short message
that is nearly a known phrase ("how do you di") is matched by similarity,
never when it mentions anything operational (stock, items, money...). The
original text is kept for everything else, so nothing meaningful is lost.

Every turn also gets one intent category (CATEGORIES), recorded in the
reply's intent for tests and audit; it is never shown to the person.
"""

from __future__ import annotations

import re
from datetime import datetime
from difflib import SequenceMatcher
from zoneinfo import ZoneInfo

from app.core.config import settings

# Intent categories (one per turn).
GREETING = "GREETING"
GENERAL_CONVERSATION = "GENERAL_CONVERSATION"
WELLBEING = "WELLBEING"
CAPABILITIES = "CAPABILITIES"
GENERAL_KNOWLEDGE = "GENERAL_KNOWLEDGE"
HELP = "HELP"
CLARIFICATION = "CLARIFICATION"
CATEGORIES = (GREETING, GENERAL_CONVERSATION, WELLBEING, CAPABILITIES, GENERAL_KNOWLEDGE, "NEEDS_ATTENTION",
              "STOCK_STATUS", "STOCK_DIFFERENCE", "STOCK_RECEIPT", "PURCHASE_REQUEST", "PURCHASE_HISTORY", "INVENTORY",
              "EXPIRY_ALERTS", "LOW_STOCK", "TASKS", "HEADCOUNT", "MENU", "EXPENSE_ANALYSIS", "SUPPLIER_INFORMATION",
              HELP, CLARIFICATION, "APPROVALS", "MEAL_RECORDS", "OUTSOURCED_FOOD", "CONSUMPTION", "REPORTS", "DASHBOARD")
# Categories that are conversation, not work on campus records: they never
# call a tool and never show "How I worked on this".
CONVERSATIONAL = frozenset({GREETING, GENERAL_CONVERSATION, WELLBEING, CAPABILITIES, GENERAL_KNOWLEDGE, HELP,
                            CLARIFICATION})

# The category of each tool or workflow the planner can choose.
TOOL_CATEGORY = {
    "attention": "NEEDS_ATTENTION", "get_operational_alerts": "NEEDS_ATTENTION",
    "get_inventory_status": "INVENTORY", "get_stock_movements": "STOCK_STATUS",
    "get_low_stock_items": "LOW_STOCK", "get_expiry_alerts": "EXPIRY_ALERTS",
    "stock_difference": "STOCK_DIFFERENCE",
    "create_stock_receipt_request": "STOCK_RECEIPT", "create_purchase_request": "PURCHASE_REQUEST",
    "suggest_purchases": "PURCHASE_REQUEST",
    "get_purchase_history": "PURCHASE_HISTORY",
    "get_purchase_summary": "EXPENSE_ANALYSIS", "explain_spending": "EXPENSE_ANALYSIS",
    "search_suppliers": "SUPPLIER_INFORMATION", "compare_suppliers": "SUPPLIER_INFORMATION",
    "get_supplier_item_prices": "SUPPLIER_INFORMATION",
    "get_task_summary": "TASKS", "get_meal_headcount": "HEADCOUNT", "get_meal_records": "MEAL_RECORDS",
    "get_daily_menu": "MENU", "get_outsourced_food": "OUTSOURCED_FOOD", "get_consumption_summary": "CONSUMPTION",
    "get_pending_approvals": "APPROVALS", "generate_report": "REPORTS", "get_dashboard_summary": "DASHBOARD",
    "general_question": GENERAL_KNOWLEDGE,
}


def category_of(tool: str | None, args: dict | None = None) -> str:
    if tool == "get_inventory_status" and (args or {}).get("item_name"):
        return "STOCK_STATUS"
    return TOOL_CATEGORY.get(tool or "", CLARIFICATION)


# ============================================================
# NORMALISING
# ============================================================

def squeeze(text: str) -> str:
    """Lower case, letters and spaces only, runs of 3+ equal letters cut to
    two ("hellooooo" -> "helloo", "thaaanks" -> "thaanks")."""
    text = re.sub(r"[^a-z\s']", " ", text.lower().replace("’", "'"))
    text = re.sub(r"(.)\1{2,}", r"\1\1", text)
    return re.sub(r"\s+", " ", text).strip()


# Chat spellings -> the word meant. Only whole words are replaced.
FIXES = {
    "u": "you", "ya": "you", "yu": "you", "yo": "yo", "r": "are", "ur": "your", "im": "i'm", "iam": "i am",
    "i'am": "i am", "ive": "i've", "hw": "how", "hws": "how's", "hows": "how's", "wat": "what", "wht": "what",
    "whats": "what's", "wats": "what's", "pls": "please", "plz": "please", "thx": "thanks", "thnx": "thanks",
    "tnx": "thanks", "thanx": "thanks", "thnks": "thanks", "tq": "thank you", "ty": "thank you",
    "gud": "good", "gd": "good", "mrng": "morning", "morng": "morning", "mornin": "morning", "evng": "evening",
    "hy": "hi", "hie": "hi", "hai": "hi", "hlo": "hello", "helo": "hello", "hellow": "hello", "hallo": "hello",
    "hay": "hey", "hei": "hey", "fyn": "fine", "doin": "doing", "dng": "doing", "abt": "about", "dont": "don't",
    "cant": "can't", "youre": "you're", "sry": "sorry", "ok": "okay", "k": "okay", "kk": "okay", "okk": "okay",
    "okey": "okay", "nt": "not", "nope": "no", "yep": "yes", "yeah": "yes", "ya'll": "you all", "bcoz": "because",
    "coz": "because", "y": "why", "tmrw": "tomorrow", "tdy": "today", "2day": "today",
}
# Words of the phrases below: a word already spelled right is never changed
# ("good" keeps both o's).
VOCAB = set("""hi hello hey there good morning afternoon evening day night how are you doing today fine okay well
thanks thank so much a lot very welcome bye goodbye see later soon tomorrow take care who what is this your name
can do help me i'm not feeling tired sick sure really why tell more about that did get know work out explain mean
copilot kitchen team all everyone things going up been hope great nice awesome perfect cool job done yes no hmm
please again too dear sir madam friend buddy bot features capabilities examples options commands should ask use
it's it right correct certain details info go on elaborate come show where find feel am have headache fever cold
sad stressed bored exhausted sleepy upset low down anxious worried unwell ill bad rough hard having do does""".split())


def _fix(word: str) -> str:
    if word in FIXES:
        return FIXES[word]
    if word in VOCAB or "'" in word:
        return word
    single = re.sub(r"(.)\1+", r"\1", word)          # "helloo" -> "helo", "heyy" -> "hey"
    if single in FIXES:
        return FIXES[single]
    if single in VOCAB:
        return single
    return word


def normalize(text: str) -> str:
    """The message as words for matching conversation: lower case, without
    punctuation or emoji, repeated letters and chat spellings evened out
    ("Hy\\\\" -> "hi", "are u fine??" -> "are you fine", "im not well" ->
    "i'm not well"). Digits are kept."""
    t = text.lower().replace("’", "'").replace("‘", "'").replace("`", "'")
    t = re.sub(r"[^a-z0-9'\s]", " ", t)
    t = re.sub(r"(?<![a-z])'|'(?![a-z])", " ", t)
    t = re.sub(r"([a-z])\1{2,}", r"\1\1", t)
    words = [_fix(w) for w in t.split()]
    out = " ".join(words)
    out = re.sub(r"\bi m\b", "i'm", out)
    return out.strip()


# ============================================================
# RECOGNISING CONVERSATION
# ============================================================

_HELLO = (r"(?:hi|hello|hey|hiya|howdy|greetings|yo|namaste|vanakkam|salaam|salam|assalamu alaikum|"
          r"as salaam alaikum|good (?:morning|afternoon|evening|day)|morning|evening|gm)")
_NAME = r"(?: (?:copilot|kitchen copilot|bot|buddy|friend|there|team|all|everyone|dear))?"
_FILLER = r"(?: (?:please|again|too|so much|a lot|very much|dear|sir|madam|copilot|buddy|friend))*"
_I_AM = r"(?:i'm|i am|i feel|i'm feeling|i am feeling|feeling|i have|i've got|i got|having|me)"
_INTENS = r"(?:(?:a bit|a little|little|so|very|really|quite|kind of|extremely|super|too) )*"
_BAD = (r"(?:not (?:well|good|great|okay|fine|feeling (?:well|good|great|okay))|unwell|sick|ill|tired|exhausted|"
        r"sleepy|stressed|sad|down|low|upset|bored|anxious|worried|overwhelmed|lonely|in pain|"
        r"a (?:headache|fever|cold|bad day|rough day|hard day|long day)|headache|fever|cold|"
        r"(?:a )?(?:bad|rough|hard|tough|long) day)")
_GOOD = r"(?:fine|good|great|okay|well|doing (?:well|good|great|fine|okay)|all good|not bad|alright|better)"

PATTERNS: list[tuple[str, str]] = [
    ("HOW_DO_YOU_DO", r"how do you do"),
    ("HOW_ARE_YOU", r"(?:" + _HELLO + _NAME + r" )?(?:how are you(?: doing| today| doing today| now)?|"
                    r"are you (?:fine|okay|ok|well|good|alright|doing (?:well|good|fine|okay))(?: today)?|"
                    r"(?:you|u) (?:okay|ok|good|fine|alright)|how's it going|how is it going|how are things|"
                    r"what's up|whats up|wassup|sup|how is your day|how's your day|how have you been|"
                    r"hope you(?:'re| are) (?:fine|well|good|doing well)|how you doing)" + _NAME),
    ("GREETING", _HELLO + r"(?: " + _HELLO + r")?" + _NAME + _FILLER),
    ("WELLBEING_BAD", r"(?:" + _I_AM + r" )?" + _INTENS + _BAD + r"(?: today| now| right now| these days)?"
                      r"(?: (?:and|so) (?:tired|sick|stressed|sad))?"),
    ("WELLBEING_GOOD", r"(?:i'm|i am|i'm doing|i am doing|i'm feeling|i am feeling|doing|feeling) " + _GOOD +
                       r"(?: (?:thanks|thank you|today))*|(?:i'm )?(?:fine|good|doing well|all good|not bad)"
                       r" (?:thanks|thank you)(?: and you| how about you| what about you)?|"
                       r"(?:fine|good|great|all good|not bad) (?:and you|how about you|what about you)"),
    ("THANKS", r"(?:thanks?(?: you)?|thank you|many thanks|much appreciated|appreciate it|cheers|great thanks|"
               r"okay thanks?|okay thank you|nice|great|awesome|perfect|cool|good job|well done|"
               r"that(?:'s| is) (?:helpful|great|perfect|nice))" + _NAME + _FILLER),
    ("FAREWELL", r"(?:bye(?: bye)?|goodbye|good bye|see (?:you|ya)(?: later| soon| tomorrow)?|take care|"
                 r"good ?night|gn|talk (?:to you )?later|ttyl|later)" + _NAME),
    ("FOLLOW_UP_SURE", r"(?:are you (?:sure|certain)|really|is (?:that|this|it) (?:right|correct|true|accurate)|"
                       r"you sure|sure about (?:that|this)|are you confident)"),
    ("FOLLOW_UP_HOW", r"(?:how did you (?:do|get|find|work out|figure out|calculate|know) (?:that|this|it)(?: out)?|"
                      r"how do you know(?: that| this)?|where did you get (?:that|this)(?: from)?|"
                      r"show (?:me )?(?:your|the) (?:work|steps)|what did you check)"),
    ("FOLLOW_UP_WHY", r"(?:why|why is that|why so|how come|but why|why not)"),
    ("FOLLOW_UP_MORE", r"(?:tell me more|more|more details|more info|explain|explain (?:more|that|this|it)|"
                       r"go on|elaborate|what do you mean|details|in detail)"),
    ("ACK", r"(?:okay|alright|sure|fine|got it|understood|noted|yes|no|hmm+|ah+|oh+|i see|okay then)"),
    ("WHO_ARE_YOU", r"(?:who are you|what are you|what is this|what is kitchen copilot|who is this|"
                    r"what's your name|your name|introduce yourself|tell me about yourself|"
                    r"are you (?:a )?(?:bot|ai|robot|human|real))"),
    ("CAPABILITIES", r"(?:what (?:can|do) you do(?: for me)?|what are (?:your|you) (?:capabilities|features)|"
                     r"what can i ask(?: you)?|how can you help(?: me)?|what do you know|what are you able to do|"
                     r"what all can you do|capabilities|features|examples)"),
    ("HELP", r"(?:help|help me|i need help|can you help(?: me)?|support|menu of options|options|commands|"
             r"what should i ask|how (?:do i|to) use (?:this|you|copilot))"),
]
_COMPILED = [(kind, re.compile(r"^" + pattern + r"$")) for kind, pattern in PATTERNS]
_LEADING_GREETING = re.compile(r"^(?:" + _HELLO + r")" + _NAME + r"(?: |$)")

# Phrases for the similarity match of short messages with a typo.
PHRASES: dict[str, list[str]] = {
    "GREETING": ["hello", "hello there", "good morning", "good afternoon", "good evening", "hey there", "hi there"],
    "HOW_ARE_YOU": ["how are you", "how are you doing", "are you fine", "are you okay", "how is it going",
                    "how are you today", "what's up", "how have you been"],
    "HOW_DO_YOU_DO": ["how do you do"],
    "WELLBEING_BAD": ["i'm not well", "i'm not well today", "i'm not feeling well", "i'm feeling tired", "i'm tired",
                      "i'm sick", "i'm stressed"],
    "THANKS": ["thank you", "thanks a lot", "thank you so much"],
    "FAREWELL": ["goodbye", "see you later", "take care", "good night"],
    "FOLLOW_UP_SURE": ["are you sure", "is that right", "is that correct"],
    "FOLLOW_UP_HOW": ["how did you do that", "how did you get that", "how do you know"],
    "FOLLOW_UP_MORE": ["tell me more", "explain more"],
    "WHO_ARE_YOU": ["who are you", "what is your name"],
    "CAPABILITIES": ["what can you do", "what can i ask you"],
}
SIMILAR_ENOUGH = 0.86

# Words that make a message operational (or a real question about the
# campus): such a message is never matched by similarity, and is never read
# as a general-knowledge question by the rules.
OPS_WORDS = set("""stock stocks inventory item items rice chicken oil sugar purchase purchases purchased buy bought
supplier suppliers vendor vendors price prices cost costs spend spent spending expense expenses bill bills invoice
menu menus headcount headcounts meal meals lunch dinner breakfast snack task tasks approval approvals approve receipt
receipts receive received add added kg kgs litre litres liter liters grams pieces pcs unit units report reports expiry
expiring expired low attention urgent order orders delivery deliveries consumption consumed waste count counts
difference variance outsourced dashboard campus kitchen store pending request requests issue issued transfer
""".split())
_OURS = re.compile(r"\b(?:we|our|ours|us|my|mine)\b")


def is_operational(norm: str) -> bool:
    return bool(re.search(r"\d", norm)) or any(w in OPS_WORDS for w in re.findall(r"[a-z]+", norm))


CATEGORY_OF_KIND = {"GREETING": GREETING, "HOW_ARE_YOU": GENERAL_CONVERSATION, "HOW_DO_YOU_DO": GENERAL_CONVERSATION,
                    "THANKS": GENERAL_CONVERSATION, "FAREWELL": GENERAL_CONVERSATION, "ACK": GENERAL_CONVERSATION,
                    "WHO_ARE_YOU": GENERAL_CONVERSATION, "WELLBEING_BAD": WELLBEING, "WELLBEING_GOOD": WELLBEING,
                    "CAPABILITIES": CAPABILITIES, "HELP": HELP,
                    "FOLLOW_UP_SURE": GENERAL_CONVERSATION, "FOLLOW_UP_HOW": GENERAL_CONVERSATION,
                    "FOLLOW_UP_WHY": GENERAL_CONVERSATION, "FOLLOW_UP_MORE": GENERAL_CONVERSATION}
FOLLOW_UPS = ("FOLLOW_UP_SURE", "FOLLOW_UP_HOW", "FOLLOW_UP_WHY", "FOLLOW_UP_MORE")


def small_talk(text: str) -> str | None:
    """The kind of conversation the whole message is, or None."""
    s = normalize(text)
    if not s or len(s) > 90:
        return None
    for kind, pattern in _COMPILED:
        if pattern.match(s):
            return kind
    # A short message with a typo ("how do you di", "thnak you").
    if len(s) >= 5 and len(s.split()) <= 6 and not is_operational(s):
        best, kind_found = 0.0, None
        for kind, phrases in PHRASES.items():
            for phrase in phrases:
                score = SequenceMatcher(None, s, phrase).ratio()
                if score > best:
                    best, kind_found = score, kind
        if best >= SIMILAR_ENOUGH:
            return kind_found
    return None


def without_greeting(text: str) -> str:
    """'Hi, show low stock' -> 'show low stock' (unchanged without a greeting)."""
    s = normalize(text)
    m = _LEADING_GREETING.match(s)
    if not m or m.end() >= len(s):
        return text
    # Cut the same number of words from the original text.
    words = len(s[:m.end()].split())
    rest = re.split(r"\s+", text.strip(), maxsplit=words)
    return rest[-1].lstrip(" ,.!-") if len(rest) > words else text


_QUESTION_START = re.compile(
    r"^(?:who|whom|whose|what|what's|when|where|which|why|how (?:many|much|far|long|old|tall|big|does|do|is|are|did|to)|"
    r"is|are|was|were|do|does|did|can|could|tell me about|define|explain|meaning of|capital of)\b")


def looks_general(text: str, names: dict | None = None) -> bool:
    """Whether the rules should treat the message as a general-knowledge
    question: a question with no operational word, no campus name and no
    "we / our / my" (those are about this campus). Used only when the
    planner found nothing; Gemini decides when it is available."""
    s = normalize(text)
    if not s or not _QUESTION_START.match(s) or is_operational(s) or _OURS.search(s):
        return False
    padded = f" {s} "
    for group in ("items", "suppliers", "sessions"):
        for name in (names or {}).get(group, []):
            if name and f" {name.lower()} " in padded:
                return False
    return len(s.split()) >= 3


# ============================================================
# REPLIES
# ============================================================

CAPABILITY_LINES = [
    "• What needs attention today — low or expiring stock, late deliveries, approvals and your tasks",
    "• Stock — what is on hand, what is running low, what is expiring, and why a count differs",
    "• Purchases and spending — what we bought, what we spent and why it changed, supplier prices",
    "• Headcount, menus and meal records",
    "• Tasks and approvals waiting for you",
    "• Stock receipt and purchase requests — I prepare them; nothing is recorded until a person approves",
]
EXAMPLES = [
    {"label": "What needs attention?", "text": "What needs attention today?"},
    {"label": "Low stock", "text": "Show low stock items"},
    {"label": "Spending this month", "text": "How much did we spend this month?"},
    {"label": "Today's headcount", "text": "Show today's headcount"},
]


def part_of_day() -> str:
    hour = datetime.now(ZoneInfo(getattr(settings, "APP_TIMEZONE", "Asia/Kolkata") or "Asia/Kolkata")).hour
    return "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"


def first_name(full_name: str | None) -> str:
    """The first word of the signed-in person's own name, capitalised if it
    was saved in lower case ("mujthaba" -> "Mujthaba"); "" when there is none."""
    word = re.sub(r"[^\w'.-]", "", (full_name or "").strip().split(" ")[0])[:40]
    return word[:1].upper() + word[1:] if word.islower() else word


def reply_for(kind: str, text: str, user_name: str | None) -> tuple[str, list[dict]]:
    """(answer, suggested follow-ups) for a conversational message.
    `user_name` is the authenticated user's own full name (or None)."""
    name = first_name(user_name)
    to_name = f", {name}" if name else ""
    s = normalize(text)
    if kind == "GREETING":
        timed = re.search(r"\b(morning|afternoon|evening)\b", s)
        opener = f"Good {timed.group(1)}{to_name}!" if timed else f"Hello{to_name}!"
        return f"{opener} 👋 How can I help you with your kitchen operations today?", []
    if kind == "HOW_DO_YOU_DO":
        return "I'm doing well, thanks for asking! How are you?", []
    if kind == "HOW_ARE_YOU":
        return "I'm doing well, thank you! 😊 How can I help with your kitchen operations today?", []
    if kind == "WELLBEING_BAD":
        if re.search(r"tired|exhausted|sleepy|long day", s):
            return ("Sorry you're feeling tired. Try to take a short break when you can. I can take care of the "
                    "checking — just tell me what you need."), []
        if re.search(r"stress|overwhelm|anxious|worried", s):
            return ("I'm sorry things feel stressful. Let's take it one step at a time — I can check what needs "
                    "attention so nothing is missed. Just say the word."), []
        return ("I'm sorry to hear that. I hope you feel better soon. Take care! Is there anything I can help you "
                "with?"), []
    if kind == "WELLBEING_GOOD":
        return "Glad to hear that! 😊 What can I help you with today?", []
    if kind == "THANKS":
        return "You're welcome! Let me know if there's anything else I can help with.", []
    if kind == "FAREWELL":
        return f"Goodbye{to_name}! Have a good {part_of_day()}. I'm here whenever you need me.", []
    if kind == "ACK":
        return "Okay! What would you like to do next?", []
    if kind == "WHO_ARE_YOU":
        return ("I'm Kitchen Copilot, the AI assistant for your campus kitchen and mess operations. I read your campus "
                "records through the same permission checks as the screens, explain what I find, and prepare stock "
                "receipt and purchase requests that only take effect when a person approves them."), EXAMPLES
    # CAPABILITIES and HELP
    intro = "Here's what I can help you with:" if kind == "CAPABILITIES" else "Sure, I can help. You can ask me about:"
    return (intro + "\n" + "\n".join(CAPABILITY_LINES) +
            "\n\nJust ask in your own words, for example “How much chicken do we have?”"), EXAMPLES
