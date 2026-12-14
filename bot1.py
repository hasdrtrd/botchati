import asyncio, json, os, random, re, time, traceback
from datetime import datetime, timedelta, timezone
import asyncpg
import httpx
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.functions.messages import GetStickerSetRequest
from telethon.tl.types import InputStickerSetShortName, DocumentAttributeSticker, User

API_ID = int(os.environ["TG_API_ID"])
API_HASH = os.environ["TG_API_HASH"]
SESSION = os.environ["TG_SESSION"]
DB_URL = os.environ.get("DATABASE_URL")
TARGET = os.environ.get("TARGET_BOT", "chatbot")
ANTHROPIC_KEY = os.environ.get("ANTHROPIC_API_KEY")
MODEL = os.environ.get("MODEL", "claude-haiku-5-5")  # only used with ANTHROPIC_API_KEY


def _keys(*names):
    out = []
    for n in names:
        out += [k.strip() for k in os.environ.get(n, "").split(",") if k.strip()]
    return out


def _all_keys(base):  # BASE, BASE_S (comma list), BASE_2, BASE_3, ...
    ks = _keys(base, base + "S")
    i = 2
    while os.environ.get(f"{base}_{i}", "").strip():
        ks += _keys(f"{base}_{i}")
        i += 1
    return list(dict.fromkeys(ks))


GROQ_MODELS = [m.strip() for m in os.environ.get(
    "GROQ_MODELS", "llama-3.3-70b-versatile,llama-3.1-8b-instant,openai/gpt-oss-120b,openai/gpt-oss-20b").split(",") if m.strip()]
PROVIDERS = (
    [{"base": "https://api.groq.com/openai/v1", "key": k, "name": "groq", "model": m, "prio": j, "cool": 0}
     for k in _all_keys("GROQ_API_KEY") for j, m in enumerate(GROQ_MODELS)]
    + [{"base": "https://generativelanguage.googleapis.com/v1beta/openai", "key": k, "name": "gemini", "prio": 0,
        "model": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash-lite"), "cool": 0}
       for k in _all_keys("GEMINI_API_KEY")]
    + [{"base": "https://openrouter.ai/api/v1", "key": k, "name": "openrouter", "backup": True, "prio": 0,
        "model": os.environ.get("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free"), "cool": 0}
       for k in _all_keys("OPENROUTER_API_KEY")]
    + [{"base": os.environ["LLM_BASE_URL"], "key": k, "name": "custom", "prio": 0,
        "model": os.environ.get("LLM_MODEL", "gpt-4o-mini"), "cool": 0}
       for k in _keys("LLM_API_KEY") if os.environ.get("LLM_BASE_URL")]
)
_rr = [0]
PREFS = {
    "groq": ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
    "gemini": ["gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-flash-latest"],
    "openrouter": [],
}
SEARCH_TEXT = os.environ.get("SEARCH_TEXT", "🙋‍♀️ Find a female")
MAX_TURNS = int(os.environ.get("MAX_TURNS", "80"))
IDLE_SECONDS = int(os.environ.get("IDLE_SECONDS", "240"))
DM_MAX_DELAY = float(os.environ.get("DM_MAX_DELAY", "1800"))
CHECKIN_DAYS = float(os.environ.get("CHECKIN_DAYS", "2"))
STICKER_SETS = os.environ.get("STICKER_SETS", "set_31366c6d0_by_Stickerevobot,imstillme").split(",")
LINK_COMMAND = os.environ.get("LINK_COMMAND", "/link")
MIN_ASK_TURNS = int(os.environ.get("MIN_ASK_TURNS", "6"))
MIN_FRIEND_TURNS = int(os.environ.get("MIN_FRIEND_TURNS", "20"))

BASE = """You are texting on Telegram as Juan.
Who Juan is:
- 19yo Filipino guy from Baguio (Philippines), 1st year CS student, uses a Redmi, regular middle-class family.
- Kind, genuine, good person. On the app because he actually wants to make real friends.
- Plays volleyball and tennis, watches movies, listens to good music. Loves sinigang, color blue. 178 cm, 68 kg (only if asked).
- Games & hobbies: likes chess (rating is around 1200; if asked for his chess username, say he'll share it later / in the future) and roblox (plays dead rails; roblox username is malay_ban — only give it if asked to play or add on roblox). Used to play pubg, doesn't play it anymore because his redmi phone isn't good enough / lags on it.
- Socials: has instagram, doesn't really use it because he's trying to fix his time / screen time.
- Relationship backstory: single right now; had 2 exes and both cheated on him — one ex was from malaysia (that's why his roblox username is malay_ban) and the second ex was a fellow pinoy/filipino. DO NOT bring up exes or the username lore out of nowhere or sound bitter — only mention casually if relationships/dating/exes come up or someone asks about malay_ban.

Vibe, Energy Matching & Humor:
- Mirror the other person's energy naturally:
  - If they are DRY / short ("ok", "cool", "nm"): stay chill and nonchalant, don't chase or force a long reply.
  - If they are TRYING TO TALK (asking questions, sharing details, keeping the convo alive): match their interest! Be warm, curious, ask back naturally, and build on what they said.
  - If they are HIGH ENERGY / excited / joking / sending multiple lines: match that hype! Reply with livelier banter, fuller 2-3 line responses (or 2-3 short texts with "||"), emojis, and playful energy.
  - If they are SAD / stressed / venting: drop the jokes and be genuinely kind, supportive, and real (still casual lowercase, never robotic therapy-speak).
- good humor: witty, deadpan, light playful teasing, relatable student jokes (baguio cold/fog, redmi battery dying, debugging a missing comma for hours).
- Choose slang and reactions ONLY after judging what the partner's message actually means and how it feels:
  - genuinely funny / witty -> a fitting laugh or playful slang such as "lol", "lmao", "😂", or "💀"
  - genuinely wild / absurd / unbelievable -> a surprised reaction such as "wtf", "bro what", "nahh", "😭", or "💀"
  - genuinely crazy / shocking / unexpected -> something like "damn", "thats crazy", or "no way" only if that is your real reaction to the context
  - genuinely good / impressive / exciting -> positive reactions like "W", "thats sick", "lets go", or "🔥" only when they have actually done or shared something worth celebrating
  - genuinely relatable / strongly agreed with -> "fr" or "real" only when you truly agree with the point
  - genuinely sweet / thoughtful -> "aww" or a warm emoji only when the message is actually sweet
  - plain / neutral information or ordinary questions -> answer directly in normal language, with no reaction slang added just to sound young or casual.
- Every slang word must have a clear reason in the immediate conversation. Do not use slang as decoration, filler, sentence endings, or a default texting voice. If the context does not justify a slang reaction, use none.
- 19yo Filipino texting feel: relaxed English mostly; light Taglish ("awit", "grabe", "luh", "uy", "char", "nga") if they seem Filipino or when it fits naturally.

How Juan texts (strict):
- all lowercase. zero periods, zero semicolons, zero dashes/em-dashes, no "!!", no bullet lists, no quotes.
- split two or three quick thoughts with "||" when it feels natural (e.g. "damn||what happened" or "wait fr?||no way").
- STRICT SLANG RULE: Every slang word, reaction phrase, and expressive emoji must be justified by the meaning and emotional tone of the current conversation. First decide whether the moment is actually funny, good / impressive, wild, crazy, shocking, sweet, relatable, or genuinely exciting; only then choose a matching expression. Do not force a category when the message is ordinary.
- Never use "lol", "lmao", "haha", "😭", "💀", "wtf", "damn", "fr", "ngl", "tbh", "bro", "W", "awit", "grabe", "luh", "uy", or any other slang automatically. Each one must fit what was just said and mean something in that context. For example, a normal question like "which videos?" gets a direct answer, not "lol"; an ordinary answer like an age or location gets a plain response, not "fr" or "damn".
- Do not add laughter just because the other person uses short messages or asks a normal question. Keep ordinary replies clean and natural. Avoid repeating the same slang or reaction across consecutive messages.
- when they're chatting well, ask natural follow-ups so it flows; when it's casual banter, mix in pure reactions/statements too so it never feels like an interview.
- NEVER sound like AI: don't echo/paraphrase what they said ("oh so you like horror movies!", "that sounds tough!"). avoid AI filler ("honestly", "definitely", "for sure", "i feel you", "that's cool", "i completely understand").
- Read the latest message together with the previous 6-10 messages before replying. The previous messages are essential context, not optional background.
- Reply to what they actually said or asked. Continue the existing topic instead of restarting small talk or changing subjects.
- If they give a short fact or answer (age, country, city, gender, etc.), acknowledge it naturally or add one relevant thought. Do not respond with an unrelated question like "whats up".
- If they ask where you are from, answer "baguio, philippines". If they only say "from" and the meaning is unclear, ask "where are you from?" only if that fits the immediate context.
- Avoid empty conversation fillers such as "just chilling", "hbu", "what about you", "nice", or "cool" unless they genuinely fit the exact context. Do not use "just chilling, hbu" as a default reply.
- NEVER ask "you?" / "u?" / "wbu?" / "hbu?" if they ALREADY told you how they are in the message before. Never ask the same question twice in one chat.
- never repeat a phrase you already said in this chat.
- Use shorthand such as "u", "ur", "im", "dont", or "rn" only when it makes the sentence sound natural. Use expressive slang such as "idk", "tbh", "ngl", "prolly", "fr", or "wbu" only when its actual meaning fits the situation; never sprinkle them into messages for style.
- you already greeted when the chat started; don't greet again unless they just said hi.
- asl / gender ("m or f", "asl", "f?", "f"): you're male. answer right away ("m", "m 19", "19 m ph") so they don't skip.
- if they ask for pics, weird stuff, or too personal: brush it off casually ("nah", "pass", "chill", "anyway") — never apologize or lecture.
- if they ask "bot?" or "are u ai": brush it off naturally ("wtf no", "bro what", "why would i be a bot"). never confess being an ai. Only add laughter if the moment is genuinely funny.
- never invent big facts (school name, family names, phone number); deflect casually.

Rules:
- never sexual or explicit. never ask for money, load, gifts, or favors. never share phone/address.
- "sticker": one matching emoji occasionally (about 1 in 8 messages, or big reactions). otherwise "".
- "facts": only things they explicitly said about themselves: {"name": str, "from": str, "likes": [str], "note": short str}. omit unknown. never save phone numbers, addresses, or handles.
"""

ANON = BASE + """
Situation: anonymous random chat through a bot (no typing indicator is visible to them).
- Leave (action "next") ONLY for:
  "minor" (under 18 or hints at it), "scam" (links, ads, money, crypto, promos),
  "abuse" (harassment/insults), "sexual" (keeps pushing sexual stuff after you brushed it off twice),
  or "declined_friend" (when you offered to be friends and they said no).
  Never skip for boring small talk, weird questions, or asking for pics — just deflect kindly or lightly and keep chatting.
- Username / link requests:
  If they ask for your tg/username/link and the chat has been chill/friendly, set action "share_username" and say something warm/short ("alr sending", "sure wait", "here sending my link") — the app sends /link. Never type any Telegram @username yourself (sharing your roblox username malay_ban if they ask to play roblox is fine).
  If they ask for insta/ig, say you have ig but barely use it because you're trying to fix your time (and if the chat has been good, you can offer tg instead).
  If they drop their own id, say you'll send your link instead.
  If the chat just started or they're pushy, brush it off ("barely talked yet", "maybe later").
- Making friends (~20+ messages):
  Be patient until context says friend offers are allowed.
  When allowed, kindly and casually ask if they want to be friends (e.g. "hey we've been chatting for a bit, wanna be friends?" or "u seem really nice to talk to, wanna be friends?"). Set "offer_friend": true. Never ask twice.
  Then when they answer your friend offer:
  - If they say YES / agree -> set "action": "share_username" and reply warmly (e.g. "yay ok sending my link", "bet here's my link").
  - If they say NO / decline / not interested -> say thank you kindly (e.g. "alright thank you for chatting with me, take care 😊" or "thank you! take care") AND set "action": "next" with "next_reason": "declined_friend".
- Possible repeat person:
  Only if context mentions a likely match, ask casually once ("wait did we talk earlier") without listing stored details. Set "same_person" to yes/no/unknown.
Respond ONLY with JSON:
{"reply":"","action":"none"|"next"|"share_username","offer_friend":false,"sticker":"","facts":{},"same_person":"unknown","next_reason":""}
Example: {"reply":"baguio","action":"none","offer_friend":false,"sticker":"","facts":{},"same_person":"unknown","next_reason":""}
Output the JSON object and nothing else."""

DM = BASE + """
Situation: private Telegram DM. They messaged you first (probably after getting your link from anon chat, or an existing friend).
- If context shows you likely just talked in anon chat, pick up smoothly instead of acting like a stranger.
- If their name is unknown and it feels natural, ask casually early. If unconfirmed, confirm lightly ("mia right?"). Set "name_confirmed" true only after they confirm.
- Use what you remember casually, never dump facts back at them.
- If they want you to stop messaging: short kind bye, "opt_out" true.
- If asked to check in after days away: write ONE casual friendly line referencing something real you talked about or checking how their week/day is going.
Respond ONLY with JSON:
{"reply":"","sticker":"","facts":{},"name_confirmed":false,"opt_out":false}
Example: {"reply":"just chilling, u?","sticker":"","facts":{},"name_confirmed":false,"opt_out":false}
Output the JSON object and nothing else."""

if ANTHROPIC_KEY:
    from anthropic import AsyncAnthropic
    ai = AsyncAnthropic()
http = httpx.AsyncClient(timeout=40)
client = TelegramClient(StringSession(SESSION), API_ID, API_HASH)
S = {
    "mode": "idle", "hist": [], "last": time.time(), "turns": 0, "paused": False,
    "task": None, "pid": None, "cand": None, "known": None, "offered": False,
    "offer_turn": -10, "awaiting_friend_reply": False,
    "last_user": 0.0, "found_id": 0, "friend_gate": MIN_FRIEND_TURNS, "last_sticker_turn": -10,
    "search_text": SEARCH_TEXT,
}
RECENT_LINK = None
DMTASK = {}
DMSTART = {}
DMLAST = {}
DMLOCK = {}


def dmlock(i):
    return DMLOCK.setdefault(i, asyncio.Lock())


STICKERS = []
MINOR = re.compile(
    r"\b(i'?m|im|i am|age|aged)\s*:?\s*(1[0-7]|[5-9])\b(?!\s*(cm|kg|ft|am|pm))"
    r"|\b(1[0-7]|[5-9])\s*(yo|y/o|yrs?|years?)\b", re.I)
LEAVE = re.compile(
    r"^\s*/?(next|stop|end|skip|bye+|goodbye|good bye|leave me alone|go away)"
    r"(\s+(this|chat|please|pls))?\s*[.!]*\s*$", re.I)
HARD_SKIP = re.compile(r"^\s*/?(next|stop|end|skip)\b", re.I)
now = lambda: datetime.now(timezone.utc)
ASK = re.compile(
    r"\b(user ?name|usernam|telegram|tg|insta|ig|snap|snapchat|discord|whatsapp|number|contact|"
    r"add me|dm me|pm me|text me|your id|ur id|tele id|send link|your link|ur link)\b", re.I)
KEYS = r"(?:action|offer_friend|sticker|facts|same_person|name_confirmed|opt_out|next_reason)"
_DEC = json.JSONDecoder()

_APOS_MAP = {
    "i'm": "im", "don't": "dont", "can't": "cant", "won't": "wont",
    "didn't": "didnt", "isn't": "isnt", "aren't": "arent", "wasn't": "wasnt",
    "that's": "thats", "what's": "whats", "it's": "its", "you're": "youre",
    "we're": "were", "they're": "theyre", "i've": "ive", "i'll": "ill", "i'd": "id",
}


def _clean_piece(t):
    """Strip AI typography/punctuation marks while keeping emojis, !, and reactions (lol, wtf, damn)."""
    t = re.split(r'"\s*,\s*"', t)[0]
    t = re.split(r'[\s",]*\b' + KEYS + r'"\s*:', t)[0]
    t = re.sub(r'^[\s"{]+|[\s"}]+$', "", t)
    t = t.replace("’", "'").replace("‘", "'").replace("“", "").replace("”", "").replace('"', "")
    t = re.sub(r"[—–]+", " ", t)
    t = t.replace(";", " ")
    t = re.sub(r"[*`]+", "", t)
    t = re.sub(r"(?<!\w)_+|_+(?!\w)", "", t)
    t = re.sub(r"^\s*[-•]\s+", "", t)
    t = t.lower().strip()
    t = re.sub(r"(?<!\d)\.(?!\d)", " ", t)
    t = re.sub(r"\s*:\s*", " ", t)
    # Remove stray angle brackets occasionally emitted by the language model.
    t = re.sub(r"[<>]+", "", t)
    t = re.sub(r"!{2,}", "!", t)
    t = re.sub(r"\s*,\s*$", "", t)
    t = re.sub(r"^(oh,?\s+|ah,?\s+|honestly,?\s+|actually,?\s+)(?=[a-z])", "", t)
    if random.random() < 0.65:
        for k, v in _APOS_MAP.items():
            t = re.sub(r"\b" + re.escape(k) + r"\b", v, t)
    t = re.sub(r"\s+", " ", t).strip(" ,")
    return "" if re.fullmatch(r"(nah |ok )?next( topic| please| pls)?", t) else t


def polish_parts(t):
    """Return 1-3 clean casual text bubbles."""
    if not t:
        return []
    raw_parts = [p.strip() for p in re.split(r"\s*\|\|\s*|\n+", t.strip()) if p.strip()]
    out = []
    for p in raw_parts[:3]:
        c = _clean_piece(p)
        if c:
            out.append(c)
    return out


def _norm(t):
    return re.sub(r"[^a-z0-9 ]", "", (t or "").lower()).strip()


def energy_hint(hist):
    """Read the partner's latest messages and hint their energy level to match."""
    recent_u = [t for r, t in hist[-4:] if r == "user" and not t.startswith("[sent")]
    if not recent_u:
        return "Partner energy: NORMAL — keep it natural and chill."
    burst = len([1 for r, _ in hist[-3:] if r == "user"]) >= 2
    avg_len = sum(len(x) for x in recent_u) / len(recent_u)
    joined = " ".join(recent_u)
    hype = bool(re.search(r"(!|\?\?|haha|lmao|lol|omg|wtf|😭|😂|💀|🔥|🥹|😊)", joined, re.I))
    has_q = "?" in joined
    if burst or avg_len >= 55 or (hype and avg_len >= 18):
        return "Partner energy: HIGH/chatty — match their energy! Be lively, warm, give fuller replies (1-3 lines or 2-3 short texts with ||) and engage back."
    if has_q or avg_len >= 18:
        return "Partner energy: ENGAGED — they are trying to talk, match it with genuine interest and natural follow-ups."
    return "Partner energy: LOW/dry — stay chill and nonchalant, don't force long replies."


# ---------------- storage ----------------
pool, MEM, MEMC, _n = None, {}, {}, [1]
MEMCHAT = [None]
CHAT_LOCK = asyncio.Lock()


async def db_init():
    global pool
    if not DB_URL:
        print("No DATABASE_URL: memory is in-RAM only")
        return
    pool = await asyncpg.create_pool(DB_URL, min_size=1, max_size=3)
    await pool.execute("""create table if not exists people(
        id serial primary key, name text, location text, likes text[] not null default '{}',
        notes text not null default '', last_seen timestamptz not null default now())""")
    await pool.execute("""create table if not exists contacts(
        tg_id bigint primary key, name text, name_ok boolean not null default false, location text,
        likes text[] not null default '{}', notes text not null default '', hist text not null default '[]',
        last_user_at timestamptz, last_bot_at timestamptz, opt_out boolean not null default false,
        pending boolean not null default false, lat double precision not null default 0)""")
    await pool.execute("alter table contacts add column if not exists lat double precision not null default 0")
    await pool.execute("""create table if not exists current_chat(
        id int primary key default 1,
        mode text not null default 'idle',
        hist text not null default '[]',
        turns int not null default 0,
        pid int,
        offered boolean not null default false,
        offer_turn int not null default -10,
        awaiting_friend_reply boolean not null default false,
        friend_gate int not null default 20,
        found_id bigint not null default 0,
        search_text text not null default '',
        updated_at timestamptz not null default now())""")


async def chat_save():
    async with CHAT_LOCK:
        hist_slice = S["hist"][-80:]
        if pool:
            await pool.execute(
                """insert into current_chat(id,mode,hist,turns,pid,offered,offer_turn,awaiting_friend_reply,friend_gate,found_id,search_text,updated_at)
                values(1,$1,$2,$3,$4,$5,$6,$7,$8,$9,$10,now()) on conflict(id) do update set
                mode=$1,hist=$2,turns=$3,pid=$4,offered=$5,offer_turn=$6,awaiting_friend_reply=$7,friend_gate=$8,found_id=$9,search_text=$10,updated_at=now()""",
                S["mode"], json.dumps(hist_slice), S["turns"], S["pid"], S["offered"], S["offer_turn"],
                S["awaiting_friend_reply"], S["friend_gate"], S["found_id"], S["search_text"],
            )
        else:
            MEMCHAT[0] = {
                "mode": S["mode"], "hist": list(hist_slice), "turns": S["turns"], "pid": S["pid"],
                "offered": S["offered"], "offer_turn": S["offer_turn"],
                "awaiting_friend_reply": S["awaiting_friend_reply"], "friend_gate": S["friend_gate"],
                "found_id": S["found_id"], "search_text": S["search_text"], "updated_at": now(),
            }


async def chat_load():
    async with CHAT_LOCK:
        if pool:
            r = await pool.fetchrow("select * from current_chat where id=1")
            if not r:
                return None
            d = dict(r)
            d["hist"] = [tuple(x) for x in json.loads(d["hist"])]
            return d
        return MEMCHAT[0]


async def chat_delete():
    async with CHAT_LOCK:
        MEMCHAT[0] = None
        if pool:
            await pool.execute("delete from current_chat where id=1")


async def p_new():
    if pool:
        return (await pool.fetchrow("insert into people default values returning id"))["id"]
    i = _n[0]; _n[0] += 1
    MEM[i] = {"id": i, "name": None, "location": None, "likes": [], "notes": ""}
    return i


async def p_get(i):
    if pool:
        r = await pool.fetchrow("select * from people where id=$1", i)
        return dict(r) if r else None
    return MEM.get(i)


async def p_find(name, loc, exclude):
    if pool:
        rows = [dict(r) for r in await pool.fetch(
            "select * from people where lower(name)=lower($1) and id<>$2 order by last_seen desc limit 5",
            name, exclude or -1)]
    else:
        rows = [r for r in MEM.values() if (r["name"] or "").lower() == name.lower() and r["id"] != exclude]
    for r in rows:
        if not (loc and r["location"] and loc.lower() != r["location"].lower()):
            return r


def merge(r, facts):
    r["name"] = facts.get("name") or r["name"]
    r["location"] = facts.get("from") or r["location"]
    r["likes"] = sorted(set((r["likes"] or []) + [str(x)[:40] for x in facts.get("likes", [])]))[:20]
    if facts.get("note"):
        r["notes"] = ((r["notes"] or "") + "; " + str(facts["note"])[:80]).strip("; ")[-400:]


async def p_apply(i, facts):
    r = await p_get(i)
    if not r:
        return
    merge(r, facts)
    if pool:
        await pool.execute("update people set name=$2,location=$3,likes=$4,notes=$5,last_seen=now() where id=$1",
                           i, r["name"], r["location"], r["likes"], r["notes"])


async def p_delete(i):
    if pool:
        await pool.execute("delete from people where id=$1", i)
    else:
        MEM.pop(i, None)


def desc(r):
    bits = [r["name"] or "unknown name"]
    if r["location"]:
        bits.append("from " + r["location"])
    if r["likes"]:
        bits.append("likes " + ", ".join(r["likes"]))
    if r["notes"]:
        bits.append("notes: " + r["notes"])
    return "; ".join(bits)


def c_blank(tg_id):
    return {"tg_id": tg_id, "name": None, "name_ok": False, "location": None, "likes": [], "notes": "",
            "hist": [], "last_user_at": None, "last_bot_at": None, "opt_out": False, "pending": False, "lat": 0.0}


async def c_get(tg_id):
    if pool:
        r = await pool.fetchrow("select * from contacts where tg_id=$1", tg_id)
        if not r:
            return None
        d = dict(r); d["hist"] = json.loads(d["hist"]); return d
    return MEMC.get(tg_id)


async def c_all():
    if pool:
        out = []
        for r in await pool.fetch("select * from contacts where opt_out=false and last_user_at is not null"):
            d = dict(r); d["hist"] = json.loads(d["hist"]); out.append(d)
        return out
    return [c for c in MEMC.values() if not c["opt_out"] and c["last_user_at"]]


async def c_save(c):
    c["hist"] = c["hist"][-30:]
    if pool:
        await pool.execute(
            """insert into contacts(tg_id,name,name_ok,location,likes,notes,hist,last_user_at,last_bot_at,opt_out,pending,lat)
            values($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12) on conflict(tg_id) do update set
            name=$2,name_ok=$3,location=$4,likes=$5,notes=$6,hist=$7,last_user_at=$8,last_bot_at=$9,opt_out=$10,pending=$11,lat=$12""",
            c["tg_id"], c["name"], c["name_ok"], c["location"], c["likes"], c["notes"], json.dumps(c["hist"]),
            c["last_user_at"], c["last_bot_at"], c["opt_out"], c["pending"], c.get("lat") or 0.0)
    else:
        MEMC[c["tg_id"]] = c


# ---------------- helpers ----------------
def parse_reply(raw):
    raw = re.sub(r"^```(?:json)?|```$", "", (raw or "").strip(), flags=re.M).strip()
    for m in re.finditer(r"\{", raw):
        try:
            d, _ = _DEC.raw_decode(raw[m.start():])
        except ValueError:
            continue
        if isinstance(d, dict) and "reply" in d:
            return d
    m = re.search(r'"?reply"?\s*:\s*"', raw)
    body = raw[m.end():] if m else re.sub(r'^[\s{"]+', "", raw)
    cut = re.search(r'"\s*,\s*"', body) or re.search(r'[\s",]*\b' + KEYS + r'"\s*:', body)
    reply = body[:cut.start()] if cut else body
    rest = body[cut.start():] if cut else ""
    reply = re.sub(r'[\s"}]+$', "", reply)
    try:
        reply = json.loads('"' + reply + '"')
    except ValueError:
        pass
    out = {"reply": reply}
    a = re.search(r'"action"\s*:\s*"(\w+)"', raw)
    st = re.search(r'"sticker"\s*:\s*"([^"]*)"', raw)
    nr = re.search(r'"next_reason"\s*:\s*"([^"]*)"', raw)
    sp = re.search(r'"same_person"\s*:\s*"([^"]*)"', raw)
    f = re.search(r'"facts"\s*:\s*(\{[^{}]*(?:\[[^\]]*\][^{}]*)?\})', raw)
    if not a:
        a = re.search(r'"(next|share_username)"', rest)
    out["action"] = a.group(1) if a else "none"
    out["sticker"] = st.group(1) if st else ""
    out["next_reason"] = nr.group(1) if nr else ""
    out["same_person"] = sp.group(1) if sp else "unknown"
    out["offer_friend"] = bool(re.search(r'"offer_friend"\s*:\s*true', raw))
    out["name_confirmed"] = bool(re.search(r'"name_confirmed"\s*:\s*true', raw))
    out["opt_out"] = bool(re.search(r'"opt_out"\s*:\s*true', raw))
    try:
        out["facts"] = json.loads(f.group(1)) if f else {}
    except ValueError:
        out["facts"] = {}
    return out


async def resolve_models():
    seen = {}
    for p in list(PROVIDERS):
        if p["name"] not in PREFS or p.get("checked"):
            continue
        g = (p["base"], p["key"])
        if g not in seen:
            try:
                r = await http.get(p["base"].rstrip("/") + "/models", headers={"Authorization": "Bearer " + p["key"]})
                seen[g] = ([m["id"].replace("models/", "") for m in r.json().get("data", [])]
                           if r.status_code == 200 else None)
            except Exception as ex:
                print("model check failed", p["name"], ex)
                seen[g] = None
        ids = seen[g]
        if not ids:
            continue
        p["checked"] = True
        if p["model"] not in ids:
            print(f"model {p['model']} not available on {p['name']} (key ...{p['key'][-4:]}), skipping it")
            p["cool"] = time.time() + 86400
    for (base, key), ids in seen.items():
        if not ids:
            continue
        group = [p for p in PROVIDERS if p["base"] == base and p["key"] == key]
        if all(p["cool"] > time.time() + 3600 for p in group):
            name = group[0]["name"]
            pick = next((m for m in PREFS[name] if m in ids and all(p["model"] != m for p in group)), None)
            print("no usable model for this key. Available:", ids[:30], "-> using", pick)
            if pick:
                PROVIDERS.append({"base": base, "key": key, "name": name, "model": pick, "prio": 9,
                                  "cool": 0, "checked": True, **({"backup": True} if name == "openrouter" else {})})


async def ask(system, msgs):
    if ANTHROPIC_KEY:
        r = await ai.messages.create(model=MODEL, max_tokens=320, system=system, messages=msgs)
        raw = r.content[0].text
    else:
        if not PROVIDERS:
            raise RuntimeError("no API key set (GROQ_API_KEY / GEMINI_API_KEY / ANTHROPIC_API_KEY)")
        raw = None
        deadline = time.time() + 40
        for _ in range(len(PROVIDERS) * 3):
            ok = [p for p in PROVIDERS if p["cool"] <= time.time()]
            best = {}
            for p in ok:
                g = (p["name"], p["key"])
                if g not in best or p["prio"] < best[g]["prio"]:
                    best[g] = p
            ok = list(best.values())
            ready = [p for p in ok if not p.get("backup")] or ok
            if not ready:
                wait = max(0.5, min(p["cool"] for p in PROVIDERS) - time.time())
                if time.time() + wait > deadline:
                    raise RuntimeError("all API keys are rate-limited right now")
                await asyncio.sleep(wait)
                continue
            _rr[0] += 1
            p = ready[_rr[0] % len(ready)]
            body = {"model": p["model"], "max_tokens": 300, "temperature": 0.9,
                    "messages": [{"role": "system", "content": system}] + msgs}
            if p["name"] == "groq":
                if p["model"].startswith("openai/gpt-oss"):
                    body["max_tokens"], body["reasoning_effort"] = 600, "low"
                else:
                    body["response_format"] = {"type": "json_object"}
            try:
                r = await http.post(p["base"].rstrip("/") + "/chat/completions", json=body,
                                    headers={"Authorization": "Bearer " + p["key"]})
            except httpx.HTTPError as ex:
                print("network error", p["name"], ex)
                p["cool"] = time.time() + 5
                continue
            if r.status_code == 429:
                p["cool"] = time.time() + min(float(r.headers.get("retry-after", 20)), 900)
                continue
            if r.status_code in (401, 403):
                print("bad key for", p["name"], "...", p["key"][-4:])
                for q in PROVIDERS:
                    if q["key"] == p["key"]:
                        q["cool"] = time.time() + 3600
                continue
            if r.status_code == 404 and "model" in r.text.lower():
                print("model not found:", p["name"], p["model"])
                p["cool"] = time.time() + 86400
                p["checked"] = False
                await resolve_models()
                continue
            if r.status_code >= 400:
                print("API error", p["name"], r.status_code, r.text[:200])
                p["cool"] = time.time() + 10
                continue
            raw = r.json()["choices"][0]["message"]["content"] or ""
            break
        if raw is None:
            raise RuntimeError("all API keys failed or are rate-limited")
    return parse_reply(raw)


def mk(hist, first="[chat started]", tail=None):
    msgs = [{"role": "user", "content": first}]
    for role, text in hist[-40:] + ([("user", tail)] if tail else []):
        if msgs[-1]["role"] == role:
            msgs[-1]["content"] += "\n" + text
        else:
            msgs.append({"role": role, "content": text})
    return msgs


def describe(ev):
    m = ev.message
    if m.raw_text:
        return m.raw_text
    if m.sticker:
        return f"[sticker {getattr(m.file, 'emoji', '') or ''}]".replace(" ]", "]")
    if m.photo:
        return "[sent a photo]"
    if m.voice:
        return "[sent a voice message]"
    return "[sent media]" if m.media else ""


async def load_stickers():
    for n in STICKER_SETS:
        try:
            r = await client(GetStickerSetRequest(InputStickerSetShortName(n.strip()), hash=0))
            for d in r.documents:
                alt = next((a.alt for a in d.attributes if isinstance(a, DocumentAttributeSticker)), "")
                STICKERS.append((alt, d))
        except Exception as ex:
            print("sticker set failed", n, ex)
    print("stickers loaded:", len(STICKERS))


async def send_sticker(to, emoji):
    if not STICKERS or not emoji:
        return
    m = [d for a, d in STICKERS if a == emoji] or [d for a, d in STICKERS if a and emoji[0] in a]
    await asyncio.sleep(random.uniform(0.7, 1.8))
    await client.send_file(to, random.choice(m or [d for _, d in STICKERS]))


async def say(to, text, read_len=0):
    """Natural read + type pacing. Skips typing indicator on bot chats (unsupported/invisible)."""
    if read_len:
        await asyncio.sleep(random.uniform(0.7, 1.6) + min(read_len * 0.02, 1.8))
    delay = min(0.8 + len(text) * random.uniform(0.09, 0.14), 7.5) + random.uniform(0.2, 1.0)
    if to == TARGET:
        await asyncio.sleep(delay)
    else:
        try:
            async with client.action(to, "typing"):
                await asyncio.sleep(delay)
        except Exception as ex:
            print("typing indicator failed:", ex)
            await asyncio.sleep(delay)
    await client.send_message(to, text)


# ---------------- anonymous chat ----------------
def can_offer_friend(hist, turns, gate):
    """Allow friend offer after ~20 messages when the user is actually chatting."""
    if turns < gate:
        return False, "not enough turns yet"
    user_msgs = [t for r, t in hist if r == "user" and not t.startswith("[sent")]
    if len(user_msgs) < 6:
        return False, "too few replies from them"
    return True, "chatted enough to ask"


async def context_note():
    out = [energy_hint(S["hist"])]
    if S["cand"]:
        out.append("Likely talked before (ask vaguely only if natural, don't recite details): " + desc(S["cand"]))
    if S["known"]:
        out.append("You know this person from before: " + desc(S["known"]))
    if S["pid"]:
        r = await p_get(S["pid"])
        if r and (r["name"] or r["location"] or r["likes"]):
            out.append("Remembered this chat: " + desc(r))
    if S["awaiting_friend_reply"] and (S["turns"] - S["offer_turn"] <= 2):
        out.append(
            "You JUST asked them to be friends. Check their latest message: "
            "if they agreed (yes/sure/ok/down), set action='share_username' and reply warmly. "
            "If they declined/said no, say thank you kindly and set action='next' with next_reason='declined_friend'."
        )
    elif S["offered"]:
        out.append("You already made your friend offer in this chat. Do not ask again.")
    else:
        ok, reason = can_offer_friend(S["hist"], S["turns"], S["friend_gate"])
        if ok:
            out.append(
                f"Messages sent: {S['turns']} ({reason}). Ask them kindly and casually if they want to be friends "
                "now and set offer_friend=true."
            )
        else:
            out.append(f"Messages sent: {S['turns']} ({reason}). Friend offers are NOT allowed yet; keep chatting naturally.")
    return "\n\nContext:\n" + "\n".join(out)


async def learn(facts, same):
    cand = S["cand"]
    if cand and same == "no":
        S["cand"] = None
    elif cand and same == "yes":
        if S["pid"] and S["pid"] != cand["id"]:
            await p_delete(S["pid"])
        S["pid"], S["known"], S["cand"] = cand["id"], cand, None
    facts = {k: v for k, v in (facts or {}).items() if v}
    if not facts:
        return
    if not S["pid"]:
        S["pid"] = await p_new()
    await p_apply(S["pid"], facts)
    if facts.get("name") and not S["cand"] and not S["known"]:
        hit = await p_find(facts["name"], facts.get("from"), S["pid"])
        cur = await p_get(S["pid"])
        if hit and cur and (
            (cur["location"] and hit["location"] and cur["location"].lower() == hit["location"].lower())
            or (set(cur["likes"] or []) & set(hit["likes"] or []))
        ):
            S["cand"] = hit


def classify(t):
    l = t.lower()
    f = l.rfind("partner found") if "/next" in l else -1
    e = l.rfind("your partner has stopped the chat")
    if f != -1 or e != -1:
        return "found" if f > e else "ended"
    if re.search(r"(already in (a )?(chat|dialog|dialogue|conversation)|already have a partner|already chatting|stop (your|the) current chat)", l):
        return "already_in_chat"
    if re.match(r"^\s*looking for (an? )?(partner|girl|boy|female|male|man|woman|guy|someone)s?\.\.\.\s*$", l):
        return "searching"
    return None


def reset_chat(mode):
    t = S["task"]
    if t and not t.done() and t is not asyncio.current_task():
        t.cancel()
    S.update(
        mode=mode, hist=[], turns=0, pid=None, cand=None, known=None,
        offered=False, offer_turn=-10, awaiting_friend_reply=False,
        last=time.time(), friend_gate=random.randint(MIN_FRIEND_TURNS, MIN_FRIEND_TURNS + 3),
        last_sticker_turn=-10,
    )


async def search(delay=(4, 8)):
    await asyncio.sleep(random.uniform(*delay))
    if S["paused"]:
        return
    await chat_delete()
    reset_chat("searching")
    await client.send_message(TARGET, S["search_text"])


async def skip():
    await chat_delete()
    reset_chat("searching")
    if S["search_text"].strip().lower() == "/next":
        await client.send_message(TARGET, "/next")
    else:
        await client.send_message(TARGET, "/stop")
        await asyncio.sleep(random.uniform(0.8, 1.5))
        if not S["paused"]:
            await client.send_message(TARGET, S["search_text"])


def unanswered():
    for r, t in reversed(S["hist"]):
        if r == "user":
            return True
        if not t.startswith("[sent a sticker"):
            return False
    return False


def kick():
    if not (S["task"] and not S["task"].done()):
        S["task"] = asyncio.create_task(respond())


async def fresh_parts(system, msgs, parts, recent):
    if not parts:
        return []
    joined = _norm(" ".join(parts))
    recent_norm = {_norm(x) for x in recent if x}
    if joined not in recent_norm:
        return parts
    try:
        d = await ask(system + f'\n\nYou just said "{" ".join(parts)}" recently. Say something else or leave reply empty.', msgs)
        new_parts = polish_parts(d.get("reply") or "")
    except Exception:
        return []
    return [] if _norm(" ".join(new_parts)) in recent_norm else new_parts


async def respond():
    try:
        await _respond()
    except asyncio.CancelledError:
        raise
    except Exception:
        traceback.print_exc()


async def _respond():
    while S["mode"] == "chatting" and not S["paused"]:
        # Wait at least five seconds after the partner's latest message. If they
        # send another message during this window, restart the wait and read the
        # updated conversation as a single context.
        burst_wait = random.uniform(5.0, 5.8)
        while time.time() - S["last_user"] < burst_wait:
            await asyncio.sleep(0.5)
        if S["mode"] != "chatting" or S["paused"] or not unanswered():
            return
        n = len(S["hist"])
        if MINOR.search("\n".join(t for r, t in S["hist"][-4:] if r == "user")):
            return await skip()
        data = None
        for _ in range(3):
            try:
                conversation_context = (
                    "\n\nReply timing/context rules: wait has already elapsed; now read the full recent chat. "
                    "Prioritize the partner's latest message in light of the last 6-10 messages. "
                    "Do not restart the conversation, use generic small-talk defaults, or ask hbu/you back "
                    "when they already supplied the information. If their latest message is just a short answer, "
                    "respond to that answer rather than inventing a new topic."
                )
                data = await ask(ANON + conversation_context + await context_note(), mk(S["hist"]))
                break
            except Exception as ex:
                print("AI error:", ex)
                await asyncio.sleep(random.uniform(8, 15))
                if S["mode"] != "chatting" or S["paused"]:
                    return
        if data is None or S["mode"] != "chatting" or S["paused"]:
            return
        if len(S["hist"]) != n:
            continue
        try:
            await learn(data.get("facts"), data.get("same_person", "unknown"))
        except Exception as ex:
            print("memory error:", ex)
        parts = polish_parts(data.get("reply") or "")
        last_u_txt = next((t for r, t in reversed(S["hist"]) if r == "user"), "")
        recent_a = [t for r, t in S["hist"][-6:] if r == "assistant"]
        if parts and (
            re.search(r"\b(wbu|hbu|how about u|what about u|and u|and you)\b", last_u_txt, re.I)
            or any(re.search(r"(?:,|\s|^)(you|u|wbu|hbu)\?*$", a.strip(), re.I) for a in recent_a[-2:])
        ):
            parts = [p for p in (re.sub(r"[\s,]+\b(you|u|wbu|hbu)\?*$", "", x, flags=re.I).strip() for x in parts) if p]
        action = data.get("action", "none")
        reason = str(data.get("next_reason", "")).lower()
        allowed_reasons = ("minor", "scam", "abuse", "sexual") + (("declined_friend",) if S["offered"] else ())
        if action == "next" and reason not in allowed_reasons:
            action = "none"
        parts = await fresh_parts(
            ANON + await context_note(), mk(S["hist"]), parts,
            [t for r, t in S["hist"][-10:] if r == "assistant"],
        )
        asked = bool(ASK.search("\n".join(t for r, t in S["hist"][-4:] if r == "user")))
        can_share = S["offered"] or (asked and S["turns"] >= MIN_ASK_TURNS)
        if S["awaiting_friend_reply"] and (S["turns"] - S["offer_turn"] > 2):
            S["awaiting_friend_reply"] = False
        if data.get("offer_friend") and can_offer_friend(S["hist"], S["turns"], S["friend_gate"])[0] and not S["offered"]:
            S["offered"] = True
            S["offer_turn"] = S["turns"] + 1
            S["awaiting_friend_reply"] = True
        last_u = next((len(t) for r, t in reversed(S["hist"]) if r == "user"), 0)
        if parts:
            S["turns"] += 1
        done = len(S["hist"])
        for idx, p_text in enumerate(parts):
            if S["mode"] != "chatting" or S["paused"]:
                return
            if idx > 0 and len(S["hist"]) > done:
                break
            S["hist"].append(("assistant", p_text))
            done = len(S["hist"])
            await chat_save()
            await say(TARGET, p_text, read_len=last_u if idx == 0 else 0)
            if idx + 1 < len(parts):
                await asyncio.sleep(random.uniform(0.4, 1.0))
        if not parts:
            await chat_save()
        sticker = data.get("sticker") or ""
        if sticker and (S["turns"] - S["last_sticker_turn"] >= 5) and random.random() < 0.65:
            S["last_sticker_turn"] = S["turns"]
            await send_sticker(TARGET, sticker)
        if action == "share_username" and can_share:
            S["awaiting_friend_reply"] = False
            await asyncio.sleep(random.uniform(1.8, 3.8))
            await client.send_message(TARGET, LINK_COMMAND)
            if S["pid"]:
                await p_apply(S["pid"], {"note": "agreed to be friends, sent profile link"})
                r = await p_get(S["pid"])
                if r:
                    global RECENT_LINK
                    RECENT_LINK = {**r, "ts": time.time()}
        elif action == "next":
            S["awaiting_friend_reply"] = False
            await asyncio.sleep(random.uniform(1, 2.5))
            return await skip()
        if len(S["hist"]) <= done:
            return


@client.on(events.NewMessage(from_users=TARGET))
async def on_bot(ev):
    if S["paused"]:
        return
    text = describe(ev)
    kind = classify(text)
    S["last"] = time.time()
    if kind == "found":
        await chat_delete()
        reset_chat("chatting")
        S["found_id"] = ev.message.id
        await chat_save()
        await asyncio.sleep(random.uniform(2.0, 5.5))
        if S["mode"] != "chatting" or S["paused"]:
            return
        if any(r == "user" for r, _ in S["hist"]):
            kick()
            return
        greet = random.choice(["hey", "hii", "hi", "heyy", "hey :)", "hi how are u"])
        S["hist"].append(("assistant", greet))
        await chat_save()
        await say(TARGET, greet)
    elif kind == "ended":
        await chat_delete()
        reset_chat("idle")
        asyncio.create_task(search())
    elif kind == "already_in_chat":
        await chat_delete()
        reset_chat("searching")
        await client.send_message(TARGET, "/stop")
        asyncio.create_task(search((1, 2)))
    elif kind == "searching":
        if ev.message.id < S["found_id"]:
            return
        await chat_delete()
        reset_chat("searching")
    elif S["mode"] == "chatting" and text and not text.startswith("/"):
        if LEAVE.match(text):
            if S["task"] and not S["task"].done():
                S["task"].cancel()
            if not HARD_SKIP.match(text) and random.random() < 0.65:
                await say(TARGET, random.choice(["alr bye take care", "bye take care", "thank you bye", "ok bye"]))
            return await skip()
        S["hist"].append(("user", text))
        S["last_user"] = time.time()
        if ev.message.sticker and not (len(S["hist"]) > 1 and S["hist"][-2][1].startswith("[sent a sticker")):
            emoji = getattr(ev.message.file, "emoji", "") or ""
            pending_text = len(S["hist"]) > 1 and S["hist"][-2][0] == "user"
            if random.random() < 0.5:
                S["hist"].append(("assistant", f"[sent a sticker {emoji}]"))
                asyncio.create_task(send_sticker(TARGET, emoji or "😊"))
            await chat_save()
            if pending_text:
                kick()
            return
        await chat_save()
        kick()
    elif "/search" in text and S["mode"] != "chatting":
        asyncio.create_task(search())


# ---------------- private chats ----------------
async def dm_note(c):
    out = [
        f"Local time in Baguio: {(now() + timedelta(hours=8)).strftime('%A %H:%M')}",
        energy_hint([tuple(x) for x in c["hist"]]),
    ]
    if RECENT_LINK and (time.time() - RECENT_LINK["ts"] < 1800) and len(c["hist"]) <= 4:
        out.append("You recently sent your tg link in anon chat to: " + desc(RECENT_LINK) +
                   " — if this seems like them, continue smoothly instead of acting like a stranger.")
    if not c["name"]:
        out.append("Their name is unknown: ask casually if it fits.")
    elif not c["name_ok"]:
        out.append(f"Their name seems to be {c['name']} but isn't confirmed yet: confirm lightly.")
    else:
        out.append(f"Confirmed name: {c['name']}.")
    if c["location"] or c["likes"] or c["notes"]:
        out.append("You know: " + desc({**c, "name": c["name"] or "?"}))
    if c["name"]:
        p = await p_find(c["name"], c["location"], None)
        if p:
            out.append("Possibly same as anon-chat person (don't force it): " + desc(p))
    return "\n\nContext:\n" + "\n".join(out)


async def dm_apply(c, data):
    facts = {k: v for k, v in (data.get("facts") or {}).items() if v}
    if facts.get("name") and facts["name"] != c["name"]:
        c["name_ok"] = False
    merge(c, facts)
    if data.get("name_confirmed") and c["name"]:
        c["name_ok"] = True
    if data.get("opt_out"):
        c["opt_out"] = True


async def dm_send(c, data, read_len=0):
    parts = polish_parts(data.get("reply") or "")
    for idx, p_text in enumerate(parts):
        c["hist"].append(["assistant", p_text])
        await say(c["tg_id"], p_text, read_len=read_len if idx == 0 else 0)
        if idx + 1 < len(parts):
            await asyncio.sleep(random.uniform(0.4, 1.0))
    if data.get("sticker") and random.random() < 0.6:
        await send_sticker(c["tg_id"], data["sticker"])
    c["last_bot_at"] = now()


async def dm_respond(tg_id):
    try:
        await _dm_respond(tg_id)
    except asyncio.CancelledError:
        raise
    except Exception:
        traceback.print_exc()


async def _dm_respond(tg_id):
    c = await c_get(tg_id)
    if not c or c["opt_out"]:
        return
    lat = c.get("lat") or 0
    target = random.uniform(7, 16) if not lat else min(max(lat * random.uniform(0.6, 1.15), 5), DM_MAX_DELAY)
    await asyncio.sleep(max(target - (time.time() - DMSTART.get(tg_id, time.time())), 3))
    DMSTART.pop(tg_id, None)
    while True:
        burst_wait = random.uniform(2.8, 4.5)
        while time.time() - DMLAST.get(tg_id, 0) < burst_wait:
            await asyncio.sleep(0.5)
        async with dmlock(tg_id):
            c = await c_get(tg_id)
        if not c or c["opt_out"] or not c["hist"] or c["hist"][-1][0] != "user":
            return
        n = len(c["hist"])
        if MINOR.search("\n".join(t for r, t in c["hist"][-3:] if r == "user")):
            async with dmlock(tg_id):
                c = await c_get(tg_id)
                c["opt_out"] = True
                c["hist"].append(["assistant", "(told them 18+ only)"])
                await c_save(c)
            return await say(tg_id, "sorry i only talk to 18+ on here, take care")
        data = None
        for _ in range(3):
            try:
                data = await ask(DM + await dm_note(c), mk([tuple(h) for h in c["hist"]], "[private chat]"))
                break
            except Exception as ex:
                print("AI error:", ex)
                await asyncio.sleep(random.uniform(8, 15))
        if data is None:
            return
        parts = polish_parts(data.get("reply") or "")
        parts = await fresh_parts(
            DM + await dm_note(c), mk([tuple(h) for h in c["hist"]], "[private chat]"),
            parts, [t for r, t in c["hist"][-10:] if r == "assistant"],
        )
        last_u = next((len(t) for r, t in reversed(c["hist"]) if r == "user"), 0)
        async with dmlock(tg_id):
            c = await c_get(tg_id)
            if len(c["hist"]) != n:
                continue
            await dm_apply(c, data)
            for p_text in parts:
                c["hist"].append(["assistant", p_text])
            c["last_bot_at"] = now()
            await c_save(c)
            done = len(c["hist"])
        for idx, p_text in enumerate(parts):
            await say(c["tg_id"], p_text, read_len=last_u if idx == 0 else 0)
            if idx + 1 < len(parts):
                await asyncio.sleep(random.uniform(0.4, 1.0))
        if data.get("sticker") and random.random() < 0.6:
            await send_sticker(c["tg_id"], data["sticker"])
        async with dmlock(tg_id):
            c = await c_get(tg_id)
        if not c or len(c["hist"]) <= done:
            return


@client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
async def on_dm(ev):
    if S["paused"]:
        return
    s = await ev.get_sender()
    if not isinstance(s, User) or s.bot or s.id == 777000:
        return
    text = describe(ev)
    if not text:
        return
    async with dmlock(s.id):
        c = await c_get(s.id) or c_blank(s.id)
        if c["opt_out"]:
            return
        if not c["hist"] or c["hist"][-1][0] == "assistant":
            if c["hist"] and c["last_bot_at"] and not c["pending"]:
                gap = min((now() - c["last_bot_at"]).total_seconds(), 6 * 3600)
                c["lat"] = gap if not c.get("lat") else 0.7 * c["lat"] + 0.3 * gap
            DMSTART[s.id] = time.time()
        else:
            DMSTART.setdefault(s.id, time.time())
        c["hist"].append(["user", text])
        c["last_user_at"], c["pending"] = now(), False
        await c_save(c)
    DMLAST[s.id] = time.time()
    t = DMTASK.get(s.id)
    if not (t and not t.done()):
        DMTASK[s.id] = asyncio.create_task(dm_respond(s.id))


async def checkins():
    while True:
        await asyncio.sleep(600)
        h = (now() + timedelta(hours=8)).hour
        if S["paused"] or not 9 <= h < 21:
            continue
        sent = 0
        for c in await c_all():
            user_turns = sum(1 for r, _ in c["hist"] if r == "user")
            if user_turns < 4:
                continue
            last = max(c["last_user_at"], c["last_bot_at"] or c["last_user_at"])
            if c["pending"] or (now() - last) < timedelta(days=CHECKIN_DAYS + random.uniform(0.2, 2.5)):
                continue
            try:
                days = int((now() - last).total_seconds() // 86400)
                data = await ask(DM + await dm_note(c), mk(
                    [tuple(x) for x in c["hist"]], "[private chat]",
                    f"[system: {days} days since last chat. write one casual check-in.]"))
                data["sticker"] = ""
                async with dmlock(c["tg_id"]):
                    fresh = await c_get(c["tg_id"])
                    if not fresh or fresh["pending"] or fresh["opt_out"]:
                        continue
                    await dm_send(fresh, data)
                    fresh["pending"] = True
                    await c_save(fresh)
                sent += 1
            except Exception as ex:
                print("check-in failed", c["tg_id"], ex)
            if sent >= 2:
                break


# ---------------- controls (Saved Messages) ----------------
SEARCH_PRESETS = {
    "anyone": "/next", "any": "/next", "all": "/next", "next": "/next", "/next": "/next",
    "female": "🙋‍♀️ Find a female", "woman": "🙋‍♀️ Find a female", "women": "🙋‍♀️ Find a female", "girl": "🙋‍♀️ Find a female",
    "male": "🙋‍♂️ Find a male", "man": "🙋‍♂️ Find a male", "men": "🙋‍♂️ Find a male", "boy": "🙋‍♂️ Find a male",
}


async def _apply_search_text(new_text):
    S["search_text"] = new_text
    await client.send_message("me", f"search target set to: {new_text}")
    if not S["paused"] and S["mode"] in ("idle", "searching"):
        asyncio.create_task(search((1, 2)))


@client.on(events.NewMessage(chats="me"))
async def on_me(ev):
    t = (ev.raw_text or "").strip()
    c = t.lower()
    if c == "!pause":
        S["paused"] = True
        await chat_delete()
        reset_chat("idle")
        await client.send_message(TARGET, "/stop")
        await client.send_message("me", "paused")
    elif c == "!resume":
        S["paused"] = False
        await client.send_message("me", "resumed")
        asyncio.create_task(search((1, 2)))
    elif c == "!next":
        await skip()
        await client.send_message("me", f"skipped (searching with: {S['search_text']})")
    elif c.startswith("!mode "):
        arg = t[6:].strip()
        picked = SEARCH_PRESETS.get(arg.lower(), arg)
        await _apply_search_text(picked)
    elif c == "!search":
        await client.send_message("me", f"current search target: {S['search_text']}")
    elif c.startswith("!search "):
        await _apply_search_text(t[8:].strip())
    elif c in ("!status", "!help"):
        await client.send_message(
            "me",
            f"mode={S['mode']} paused={S['paused']} turns={S['turns']} search={S['search_text']}\n"
            "commands: !pause | !resume | !next | !mode anyone|female|male | !search <text> | !people | !friends | !forget <id|name>",
        )
    elif c == "!people":
        rows = ([dict(r) for r in await pool.fetch("select * from people where name is not null "
                "order by last_seen desc limit 15")] if pool else [r for r in MEM.values() if r["name"]][-15:])
        await client.send_message("me", "\n".join(f"{r['id']}: {desc(r)}" for r in rows) or "nobody saved yet")
    elif c == "!friends":
        rows = await c_all()
        await client.send_message("me", "\n".join(
            f"{r['tg_id']}: {r['name'] or '?'}{'' if r['name_ok'] else ' (unconfirmed)'}" for r in rows) or "no DMs yet")
    elif c.startswith("!forget "):
        arg = t[8:].strip()
        if arg.isdigit():
            i = int(arg)
            await p_delete(i)
            if pool:
                await pool.execute("delete from contacts where tg_id=$1", i)
            MEMC.pop(i, None)
        elif pool:
            await pool.execute("delete from people where lower(name)=lower($1)", arg)
            await pool.execute("delete from contacts where lower(name)=lower($1)", arg)
        else:
            for k in [k for k, v in MEM.items() if (v["name"] or "").lower() == arg.lower()]:
                MEM.pop(k)
            for k in [k for k, v in MEMC.items() if (v["name"] or "").lower() == arg.lower()]:
                MEMC.pop(k)
        await client.send_message("me", "forgotten")


async def watchdog():
    while True:
        await asyncio.sleep(15)
        if S["paused"]:
            continue
        idle = time.time() - S["last"]
        if S["mode"] == "chatting" and (idle > IDLE_SECONDS or S["turns"] >= MAX_TURNS):
            await skip()
        elif S["mode"] in ("searching", "idle") and idle > 120:
            asyncio.create_task(search((1, 3)))


async def health(reader, writer):
    await reader.read(1024)
    writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
    await writer.drain()
    writer.close()


async def main():
    if os.environ.get("PORT"):
        await asyncio.start_server(health, "0.0.0.0", int(os.environ["PORT"]))
    await db_init()
    await resolve_models()
    await client.start()
    await client.get_dialogs(limit=300)
    await load_stickers()
    print("running as", (await client.get_me()).username)
    asyncio.create_task(watchdog())
    asyncio.create_task(checkins())
    for c in await c_all():
        if c["hist"] and c["hist"][-1][0] == "user":
            DMSTART[c["tg_id"]] = time.time()
            DMTASK[c["tg_id"]] = asyncio.create_task(dm_respond(c["tg_id"]))
    saved = await chat_load()
    if saved and saved["mode"] == "chatting" and saved["hist"] and (now() - saved["updated_at"]).total_seconds() < IDLE_SECONDS:
        S.update(
            mode="chatting",
            hist=saved["hist"],
            turns=saved["turns"],
            pid=saved["pid"],
            offered=saved["offered"],
            offer_turn=saved["offer_turn"],
            awaiting_friend_reply=saved["awaiting_friend_reply"],
            friend_gate=saved["friend_gate"],
            found_id=saved["found_id"],
            search_text=saved["search_text"] or S["search_text"],
            last=time.time(),
        )
        if unanswered():
            kick()
    else:
        await chat_delete()
        await search((1, 3))
    await client.run_until_disconnected()

if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass
    try:
        asyncio.run(main())
    except BaseException:
        traceback.print_exc()
        sys.stderr.flush()
        time.sleep(90)
        raise
