"""
Symptom understanding for plain-language text. Deterministic and auditable; no model download, no network.

A symptom is recognised from how its parts combine (body part + what happens + situation), not from fixed phrases, and
every mention gets a status: present, denied, uncertain, past, hypothetical or other (someone else). Only `present`
and `denied` are facts about the person now. A shake with no stated situation is reported as `unspecified_tremor`
and is never guessed to be a resting or an action tremor. Nothing here names or suggests a disease, and nothing here
is the emergency detector (app/services/clinical_rules.py), which stays separate and unchanged.
"""
from __future__ import annotations

import functools
import re
from dataclasses import asdict, dataclass

from wordfreq import zipf_frequency

VERSION = "2.1.0"
UNSPECIFIED_TREMOR = "unspecified_tremor"
STATUSES = ("present", "denied", "uncertain", "past", "hypothetical", "other")

# ---------------------------------------------------------------- normalisation
_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "`": "'", "´": "'"})
_CONTRACTIONS = [(re.compile(p), r) for p, r in (
    (r"\bcan'?t\b", "cannot"), (r"\bcan not\b", "cannot"), (r"\bwon'?t\b", "will not"), (r"\bdon'?t\b", "do not"),
    (r"\bdoesn'?t\b", "does not"), (r"\bdidn'?t\b", "did not"), (r"\bisn'?t\b", "is not"), (r"\baren'?t\b", "are not"),
    (r"\bwasn'?t\b", "was not"), (r"\bhaven'?t\b", "have not"), (r"\bhasn'?t\b", "has not"),
    (r"\bcouldn'?t\b", "could not"), (r"\bi'?m\b", "i am"), (r"\b(i|you|it|he|she|they|we)'ll\b", r"\1 will"), (r"\bwouldn'?t\b", "would not"),
    (r"\bi'd\b", "i had"), (r"\bive\b|\bi've\b", "i have"),
    (r"\bit'?s\b", "it is"), (r"\bgonna\b", "going to"), (r"\bwanna\b", "want to"), (r"\bkinda\b", "kind of"),
)]
# everyday misspellings the edit-distance step cannot reach safely (short words, or two edits)
_SPELLINGS = {"hed": "head", "hedache": "headache", "tierd": "tired", "slep": "sleep", "slpeing": "sleeping",
              "walkin": "walking", "dizy": "dizzy", "dizzi": "dizzy", "shakin": "shaking", "shakey": "shaky", "stif": "stiff", "nauseaus": "nauseous",
              "nauseus": "nauseous", "ballance": "balance", "balence": "balance", "dizzyness": "dizziness",
              "forgeting": "forgetting", "writting": "writing", "nite": "night", "u": "you", "ur": "your",
              "fel": "fell", "fal": "fall", "falign": "falling", "hed": "head", "nek": "neck", "nekc": "neck",
              "paning": "paining", "pian": "pain", "headake": "headache", "rember": "remember", "feal": "feel",
              "fingar": "finger", "voise": "voice", "unclere": "unclear", "slep": "sleep", "coz": "because", "cuz": "because", "v": "very", "r": "are", "wen": "when", "somtimes": "sometimes"}

# words the matcher relies on: the targets of spelling correction
_VOCABULARY = tuple(sorted(set("""
headache headaches head hurts throbbing pounding migraine dizzy dizziness giddy giddiness vertigo spinning faint woozy
tired tiredness fatigue fatigued exhausted exhaustion drained energy sleep sleeping insomnia awake waking
hand hands finger fingers thumb wrist shake shakes shaking shaky tremble trembles trembling tremor tremors quiver
wobble wobbles wobbling twitch twitching resting rest still spill spilling holding spoon button buttons
handwriting writing signature smaller cramped messy illegible walk walking walked steps shuffle shuffling dragging
stiff stiffness rigid tight slow slower slowly slowness longer balance unsteady stagger staggering swaying tripped
tumble fallen falling forget forgetting forgetful memory remember remembering misplacing words word slurred slurring
mumbling speech voice speaking talking quieter softer hoarse numb numbness tingling prickling needles clumsy
clumsiness dropping knocking coordination light lights sunlight glare bright sensitive curtains nausea nauseous queasy
vomit vomiting blurred blurry blur vision eyesight hazy fuzzy depressed depression tearful hopeless enjoy interest
neck palpitations heart racing pounding fluttering skipping trouble difficulty difficult problem balance
""".split())))


def _distance(a: str, b: str, limit: int) -> int:
    """Damerau-Levenshtein (transpositions count once), stopping early above `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before, previous = None, list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        row = [i]
        for j, cb in enumerate(b, 1):
            cost = min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + (ca != cb))
            if before is not None and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cost = min(cost, before[j - 2] + 1)
            row.append(cost)
        if min(row) > limit:
            return limit + 1
        before, previous = previous, row
    return previous[-1]


@functools.lru_cache(maxsize=20000)
def _correct(word: str) -> str:
    """The closest symptom word, only for a word that is not ordinary English."""
    if word in _SPELLINGS:
        return _SPELLINGS[word]
    if len(word) < 4 or not word.isalpha() or zipf_frequency(word, "en") >= 2.5:
        return word
    limit = 2 if len(word) >= 8 else 1
    best = min(((_distance(word, v, limit), -zipf_frequency(v, "en"), v) for v in _VOCABULARY if v[0] == word[0]),
               default=(limit + 1, 0, word))
    return best[2] if best[0] <= limit else word


def normalise(text: str) -> str:
    """Lower case, contractions expanded, obvious misspellings corrected."""
    t = re.sub(r"\s+", " ", (text or "").translate(_APOSTROPHES).lower()).strip()
    for pattern, repl in _CONTRACTIONS:
        t = pattern.sub(repl, t)
    t = re.sub(r"(?<=[a-z])'(?=[a-z])", "", t)
    t = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", t)
    t = re.sub(r"([a-z])\1{2,}", r"\1\1", t)                          # "rooom" -> "room"
    return re.sub(r"[a-z]+", lambda m: _correct(m[0]), t)


# ---------------------------------------------------------------- concepts
def _w(body: str) -> str:
    return rf"\b(?:{body})\b"


HAND = _w(r"(?:left |right )?(?:hand|finger|thumb|arm|wrist|fist|palm)s?")
SHAKE = _w(r"shak\w*|shook|trembl\w*|tremor\w*|quiver\w*|wobbl\w*|jitter\w*|jiggl\w*|twitch\w*|vibrat\w*|shiver\w*|judder\w*|rattl\w*")
USING = _w(r"cups?|mugs?|glass(?:es of)?|tea|coffee|chai|spoons?|forks?|plates?|bowls?|eat\w*|meals?|drink\w*|pour\w*|"
           r"button\w*|zips?|keys?|phone|brush\w*|shav\w*|makeup|thread\w*|needle|hold\w*|held|lift\w*|carry\w*|"
           r"reach\w*|using|(?:try to |try and |trying to )?use (?:them|it|em|my)|try use|doing (?:things|something|fine)|"
           r"typ(?:e|ing)|pick\w* (?:up|things)|chopsticks|newspaper|writ(?:e|ing)|sign(?:ing)?|arms? out|held out|rais\w*")
RESTING = _w(r"at rest|resting|rest(?:ing)? (?:them|it)|in my lap|on my (?:lap|knee|thigh|armrest)|sit(?:ting)? still|"
             r"(?:when|while) (?:it is |they are |i am )?(?:still|relaxed|relaxing|sitting|idle|lying|doing nothing|"
             r"not (?:doing|using|being used))|doing nothing|not doing anything|watching (?:tv|television|telly)|"
             r"by my side|without doing anything|sit(?:ting)? quietly|sat (?:there|still|down)|am sat|just (?:lying|sat|sitting|chillin\w*)|"
             r"on the (?:arm of the )?(?:sofa|couch|chair|table|desk|blanket)|nothing to do|not (?:even )?using|do not use (?:it|them)|"
             r"when (?:resting|idle)|lying on")

# each rule: (symptom, required parts, maximum words between them). A single part matches on its own.
_RULES: list[tuple[str, tuple[str, ...], int, str | None]] = []


def _rule(symptom: str, *parts: str, gap: int = 6, unless: str | None = None) -> None:
    """`unless`: words which, inside the matched span, show it is about something else."""
    _RULES.append((symptom, parts, gap, unless))


_rule("headache", _w(r"head ?aches?|migraines?|cephalalgia|(?:sar|sir|talai) ?dard"))
_rule("headache", _w(r"heads?|forehead|temples?|skull|noggins?|back of my head"),
      _w(r"ach(?:e|es|ing|y)|hurt\w*|pain\w*|throbb?\w*|pounding|pounds|splitting|bursting|bang\w*|hammering|thump\w*|"
         r"sore|squeez\w*"), gap=4, unless=r"\bneck\b")
_rule("headache", _w(r"throbbing|pounding|pain|ache|pressure"), _w(r"behind (?:my|the|one) eyes?|in(?:to)? (?:my|the) temples?"), gap=4)

_rule("dizziness", _w(r"dizz\w*|giddy|giddiness|vertigo|light ?headed(?:ness)?|woozy|faint(?:ish|ness)?|feel\w* faint"))
_rule("dizziness", _w(r"room|everything|world|ceiling|surroundings|head|walls?|floor|street|aisles?|kitchen"),
      _w(r"spin\w*|spun|swim\w*|tilt\w*|whirl\w*|swirl\w*|reel\w*|going round|goes round|moving|revolv\w*|cartwheel\w*"), gap=6)
_rule("dizziness", _w(r"(?:nearly |almost |might |going to |about to |like i (?:will|might) )(?:pass(?:ing)? out|black(?:ed|ing)? out|faint)|"
                      r"blacked out|spinny"))

_rule("fatigue", _w(r"tired(?!\s+of)|tiredness|fatigu\w*|exhaust\w*|drained|worn out|knackered|shattered|wiped out|"
                    r"weak all over|feel\w* (?:so |very )?weak|(?:no|zero) (?:energy|stamina|get up and go)|low (?:on )?energy|without energy|lack of energy|weary|sluggishness|"
                    r"lethargic|lethargy|dead on my feet|running on empty|nothing left in (?:the |my )?tank|battery is (?:flat|dead|low)|"
                    r"(?:so |that |im |am )wiped|jiggered|frazzled?|(?:am|im|that|i am so) spent|"
                    r"(?:have not|havent) (?:got )?(?:the )?(?:energy|strength)"))

_rule("sleep_problem", _w(r"insomnia|sleepless\w*|lie awake|lying awake|up all night|wake\w* (?:up )?(?:at night|in the night|"
                          r"every (?:hour|night)|many times|repeatedly|at (?:[1-4]) ?(?:am)?\b)|waking (?:up )?(?:at|in) (?:the )?night"))
_rule("sleep_problem", _w(r"sleep|sleeping|asleep"),
      _w(r"trouble|cannot|can hardly|hard(?:ly)?|difficult\w*|problem\w*|poor\w*|bad\w*|broken|little|barely|"
         r"disturbed|struggl\w*|wake|waking|awake|less|interrupted|restless|terrible|awful"), gap=4)

_rule("sleep_problem", _w(r"(?:cannot|can hardly|hard to|struggle to|takes? (?:me )?(?:ages|forever|hours) to) (?:drop off|get off|get to sleep|fall asleep|doze off)|"
                          r"wide awake|awake at (?:\d|half|one|two|three|four|five)|toss\w* (?:and|n) turn\w*|shut ?eye|"
                          r"stare at the ceiling|not slept|one wink|sleep (?:just )?(?:is not|isnt|will not) com\w+|"
                          r"wait(?:ing)? for sleep|always up|wake\w* (?:up )?(?:at (?:one|two|three|four)|\w+ (?:or \w+ )?times)|"
                          r"cannot (?:drop|get) (?:back )?off|not getting (?:any |proper |enough |good )?sleep|lying in bed is (?:useless|pointless)"),
      unless=r"\bto sleep fine\b")
_rule("sleep_problem", _w(r"(?:no|zero) (?:proper |good )?sleep|not (?:been )?sleeping|(?:do|does|did) not sleep|"
                          r"not able to sleep|unable to sleep|neend nahi"))
_rule("action_tremor", _w(r"(?:kinetic|postural|action|intention)(?: \w+)? tremors?"))     # also "kinetic hand tremor" (22 Dec 2026)
_rule("rest_tremor", SHAKE, RESTING, gap=10, unless=r"(?:perfectly|quite|completely) still|rock steady|"
      # 22 Dec 2026: "improves at rest", "steady when they are resting" say the opposite of a resting tremor. Essential tremor's
      # own entry was read as a resting tremor, so "my hands shake when I drink tea" found nothing.
      r"\b(?:improv\w*|better|eas(?:e|es|ing)|stop(?:s|ped)?|settl\w*|steady|fine|calms?|disappears?|goes away|go away)\b"
      r"(?: (?:when|at|with|while|if|once|they|it|is|are|my|hands?|i|am|the)){0,6} (?:at rest|rest\w*|in my lap|sit\w*|relax\w*|doing nothing)")
_rule("action_tremor", SHAKE, USING, gap=8)
_rule("action_tremor", _w(r"spill\w*|slosh\w*|splash\w*"), _w(r"cup|mug|glass|tea|coffee|chai|drink\w*|soup|spoon|water"),
      gap=7)
_rule("action_tremor", _w(r"cannot|not able to|unable to|hard to|difficult\w* to|struggle to"), _w(r"hold\w*|keep"),
      _w(r"cup|mug|glass|spoon|phone|pen|things|it|them|hand"), _w(r"steady|steadily|still"), gap=6)
_rule("action_tremor", HAND, _w(r"not steady|unsteady"), gap=4)
_rule("action_tremor", _w(r"both hands"), _w(r"steady\w*"), gap=8)
_rule(UNSPECIFIED_TREMOR, SHAKE, rf"(?:{HAND}|\bbody\b|\bchin\b|\bjaw\b|\bleg\b|\blips?\b)", gap=8,
      unless=r"\b(?:chair|table)\b")
_rule(UNSPECIFIED_TREMOR, _w(r"tremors?|shaky hands?|hands? (?:are |is )?shaky|the shakes"))

_WRITE = _w(r"hand ?writing|writings?|signature|my written|write|writes|sign (?:my )?(?:own )?name|penmanship|my letters|"
            r"letters i write|script|cheque|words get")
_rule("handwriting_change", _w(r"chicken scratch|my scrawl|penmanship has"))
_rule("handwriting_change", _w(r"micrographia|dysgraphia|agraphia"))
_rule("handwriting_change", _WRITE,
      _w(r"small\w*|tiny|tinier|shr[iu]nk\w*|cramp\w*|squash\w*|messy|mess|illegible|unreadable|scrawl\w*|spidery|shaky|"
         r"different|worse|hard\w*|difficult\w*|trouble|changed|squiggl\w*|crooked|untidy|cannot read|read (?:my|it)|jagged|"
         r"(?:does |do )?not look (?:like|the same)|decipher|wonky|struggl\w*|seismograph|spider|gone to pot|goes"), gap=8)

_WALK = _w(r"walk|walks|walking|gait|(?<!order of )(?<!order of the )(?<!sequence of )(?<!all the )steps?|stride|getting around|getting about|getting across")
_rule("walking_difficulty", _w(r"shuffl\w*|waddl\w*|limp(?:ing)?"))
_rule("walking_difficulty", _WALK,
      _w(r"slow\w*|drag\w*|tiny|small|short\w*|hard\w*|difficult\w*|trouble|problem\w*|struggl\w*|freez\w*|frozen|stuck|"
         r"glued|start\w*|changed|worse|effort\w*|laboured|labored|stiff\w*|strange\w*|funny|not (?:normal|proper\w*|right)|"
         r"cannot (?:walk|go)|ages|forever|disturb\w*|abnormal\w*|impair\w*|unstead\w*|instabilit\w*"), gap=5,
      unless=r"\b(?:steps (?:involved|needed|required|for|to (?:make|cook|prepare)|in (?:the|a) (?:recipe|process))|(?:remember|follow|forget)\w* the steps|(?:several|all|some|order of|sequence of) (?:the )?steps)\b")
_rule("walking_difficulty", _w(r"feet|foot|legs?"),
      _w(r"drag\w*|stuck|glued|will not (?:move|go)|freez\w*|shuffl\w*|not cooperat\w*|not lift|do not lift|(?:does )?not swing"), gap=6)
_rule("walking_difficulty", _WALK, _w(r"mess|a (?:real )?(?:job|struggle|chore|effort)|with (?:a|my) (?:stick|cane|frame)"), gap=8)
_rule("walking_difficulty", _w(r"(?:more than |only )?a few steps"), _w(r"stick|cane|frame|cannot|manage"), gap=8)

_rule("stiffness", _w(r"stiff\w*|rigid\w*|locked up|seized? up|seizing up|jakdan|akdan"), unless=r"\b(?:neck|steering|car)\b")
_rule("stiffness", _w(r"body|muscles?|joints?|limbs?|arms?|legs?|elbows?|knees?"),
      _w(r"wooden|rusty|creak\w*|tense and hard|nothing bends|lead pipe"), gap=8)
_rule("stiffness", _w(r"muscles?|joints?|arms?|legs?|shoulders?|limbs?|body|back|hands?|fingers?|elbows?|knees?|thighs?"),
      _w(r"tight\w*|will not (?:loosen|bend|relax)|will not .{0,10}loosen|hard to (?:move|bend)|cannot bend"), gap=5)

_rule("slowness", _w(r"bradykinesia|slowness|slow motion|in (?:mud|treacle|molasses)|sluggish"))
_rule("slowness", _w(r"slow\w*"),
      _w(r"move\w*|movements?|dress\w*|getting (?:dressed|ready|up)|everything|doing|tasks?|things|hands?|body|"
         r"than (?:before|i (?:used|was))|i (?:am|have (?:become|got))|i move|chores|bath\w*|eating"), gap=4)
_rule("slowness", _w(r"takes?|taking|took"),
      _w(r"ages|forever|longer|much longer|twice as long|double the time|so long|soo long|a long time|more time|yonks|"
         r"an age|an hour|half an hour"), gap=5, unless=r"\bsleep\b")
_rule("slowness", _w(r"slow mo|slo mo|like a sloth|not as quick|minute affair|slow(?:er)? and slower|"
                     r"(?:i am|i have (?:been|become|got|grown)|im|i got|i get|movements? (?:are|is|have (?:been|become))) (?:\w+ ){0,2}?slow(?:er|ly)?|"
                     r"doing [^.]{0,30}slowly|grown (?:ever so |so |very )?slow"), unless=r"\bsleep\b")

_rule("balance_problem", _w(r"(?<!bank )(?<!account )balance|off ?balance|imbalance|unsteady(?! (?:hands?|fingers?|writing))|"
                            r"unsteadiness|stagger\w*|totter\w*|sway\w*|equilibrium|(?:postural|gait) instability|"
                            r"(?:nearly|almost|about to) (?:fall|fell|tip|topple)\w*|feel\w* (?:like|as if) i (?:will|am going to|might) fall|"
                            r"(?:hold|holding|grab\w*) (?:on ?to |onto )?(?:the )?(?:walls?|furniture|rail\w*|banister|something|someone|chairs?|things)"))
_rule("balance_problem", _w(r"wobbl\w*|not steady"), _w(r"walk\w*|stand\w*|turn\w*|stairs|feet|legs|i am|on my"), gap=5,
      unless=r"\b(?:hands?|fingers?|chair|table|writing)\b")
_rule("balance_problem", _w(r"toppl\w*|lurch\w*|teeter\w*|tipping (?:back\w*|over|sideways)|start to tip|los(?:e|ing) my footing|"
                            r"(?:keep|stay)(?:ing)? (?:myself )?upright|(?:nearly|almost) go over|keep(?:ing)? wobbl\w*|"
                            r"(?:i|and i) wobble|(?:feel\w*|i am|im|legs? (?:are|feel\w*)) (?:\w+ )?wobbly|wobbly and"))

_rule("falls", _w(r"(?<!nearly )(?<!almost )(?<!about to )(?:fell(?! (?:asleep|ill|sick|in love|behind))|fallen(?! (?:asleep|ill))|"
                  r"falls(?! asleep)|keep falling|falling (?:down|over)|had (?:a |another )?(?:fall|tumble|spill on the floor)|"
                  r"tumbled?|tripped|toppled|went down on|ended up on the (?:floor|ground)|hit the (?:floor|deck|ground)|"
                  r"collapsed|tumbles|went flying|ate the floor|slipped off my feet|(?:land|landed|landing) on (?:the floor|my (?:hip|bum|face|side|back|knees))|"
                  r"meeting the (?:\w+ )?floor|off the floor|down i (?:go|went|got)|(?:keep|kept) going over|keep tripping|"
                  r"had (?:a )?(?:\w+ )?(?:couple of |few )?(?:falls|tumbles|spills)|yeeted myself)"))

_rule("memory_complaint", unless=r"forgot\w* how \w+", *[_w(r"forget(?!ting (?:words?|names? of (?:things|objects)))(?! to mention)\w*|forgot\w*|"
                             r"memory(?! (?:card|stick|space|foam))|amnesia|cannot remember|cannot recall|do not remember|"
                             r"slips? (?:out of )?my mind|slips my memory|same (?:question|thing|story) (?:again|twice|over)|"
                             r"misplac\w*|los(?:e|ing) track|blank(?:ed)? on|bhool\w*|no idea why i|does not stick|vanish\w* from my (?:head|mind)|"
                             r"(?:go|goes|gone|went) (?:clean )?(?:out of|from) my (?:head|mind)|complete blank|like a sieve|no recollection|"
                             r"never heard of it|sticky notes|i repeat myself|keep(?:s)? repeating|repeat\w* (?:\w+ ){0,2}(?:questions?|stor(?:y|ies))|"
                             r"ask\w* (?:\w+ ){0,3}same questions?|tell\w* (?:\w+ ){0,3}same stor(?:y|ies)")])
_rule("memory_complaint", _w(r"where i (?:put|kept|left|parked)"), _w(r"forget\w*|remember|cannot find|search\w*|hunt\w*|no idea"),
      gap=6)

_rule("word_finding", _w(r"anomia|tip of (?:my|the) tongue|whats it called|what is it called|thingamajig|"
                         r"wrong (?:word|name)s?"))
_rule("word_finding", _w(r"words?|names? (?:of|for) (?:things|objects|everyday things)"),
      _w(r"find\w*|come|coming|comes|think of|remember\w*|recall\w*|stuck|wrong|lose|losing|lost|search\w*|grop\w*|"
         r"forget\w*|escape\w*|missing|will not|cannot"), gap=5)
_rule("word_finding", _w(r"words?|names? of (?:it|them|things)|the name"),
      _w(r"pull up|hid\w*|unable to get|vanish\w*|ghost\w*|hunt\w*|would not come|will not come|proper"), gap=8)
_rule("word_finding", _w(r"what (?:is )?(?:a|an|the) \w+(?: \w+)? (?:is )?called|that thing (?:because|as)|call\w* (?:it )?that thing|"
                         r"(?:what|things) (?:they are|it is) called escapes"))
_rule("word_finding", _w(r"mid ?sentence|middle of (?:a |the )?sentences?|halfway through (?:a )?sentence"),
      _w(r"stall\w*|stop\w*|stuck|blank\w*|pause\w*|lost|lose|freez\w*"), gap=6)

# 23 Dec 2026: everyday tasks and finding the way, in ordinary words ("I sometimes struggle to follow familiar recipes")
_HARD = _w(r"struggl\w*|difficult\w*|trouble|hard(?:er)?|cannot|not able to|unable to|muddl\w*|mix\w* up|mistakes?|confus\w*|need\w* (?:help|assistance)|"
           r"forgot\w* how|forget\w* how|lose track|losing track|cannot manage")
_TASK = _w(r"recipes?|cooking|(?:prepar\w*|cook\w*|mak\w*) (?:a |the |my )?(?:familiar )?(?:meals?|dinner|food)|bills?|money|banking|chequebook|finances|"
           r"(?:familiar|everyday|daily|household|usual|simple|routine) (?:\w+ )?(?:tasks?|activities|chores|things|jobs?)|tv remote|"
           r"(?:follow\w*|remember\w*) (?:the )?(?:instructions|steps)")
_rule("daily_task_difficulty", _HARD, _TASK, gap=9)
_rule("getting_lost", _w(r"(?:get|gets|getting|got|become|became) lost|lost my way|cannot find my way|wander\w* (?:off|outside|away)"),
      unless=r"\blost (?:in (?:thought|a book|the music))\b")

_VOICE = _w(r"speech|voice|talk\w*|speak\w*|words? (?:come|are coming)|pronounc\w*|articulat\w*|my words")
_rule("speech_change", _w(r"slurr?\w*|dysarthri\w*|dysphonia|voice changes?|hoarse(?:ness)?|stammer\w*|stutter\w*|"
                          r"(?:ask|asking|asks|tell|telling|tells) me to (?:speak up|repeat)|repeat myself|mumbl\w*"))
_rule("speech_change", _w(r"tongue"), _w(r"thick|tied|heavy|clumsy|mushy"), gap=4)
_rule("speech_change", _w(r"sound(?:s|ing)? (?:drunk|mushy|weird|monotone|slurr\w*)|monotone|slurry|croaky|my pronunciation"))
_rule("speech_change", _VOICE,
      _w(r"mumbl\w*|soft\w*|quiet\w*|weak\w*|different|changed|unclear|not clear|low(?:er)?|strange|odd|nasal|garbled|thick|"
         r"hard to (?:understand|hear|follow)|cannot (?:hear|understand|follow|make out)|trouble|difficult\w*|shaky|funny|"
         r"slow\w*|faint|whisper\w*|monotone|flat|mushy|shrunk|sloppy|small"), gap=6)

_rule("numbness", _w(r"numb(?!er)\w*(?! (?:inside|emotionally))|tingl\w*|pins (?:and|n|&) needles|prickl\w*|par(?:a)?esthesi\w*|"
                     r"hypo?a?esthesia|sunn|jhunjhuni"))
_rule("numbness", _w(r"(?:cannot|can hardly|do not|hardly) (?:really )?feel"),
      _w(r"feet|foot|toes?|fingers?|hands?|legs?|arms?|floor|ground|sensation|anything (?:in|with)"), gap=4)
_rule("numbness", _w(r"feet|foot|toes?|fingers?|hands?|legs?"),
      _w(r"(?:feel\w* |gone |going |goes )?(?:dead|asleep|to sleep|like (?:cotton|wood|blocks))|(?:no|lost (?:the )?) ?(?:feeling|sensation)|"
         r"tell me nothing"), gap=6, unless=r"\bdead on my\b")
_rule("numbness", _w(r"no sensation|no feeling|(?:did|could) not (?:even )?feel|not (?:tell|feel)\w* (?:it )?by feel|by feel"))

_rule("coordination_change", _w(r"clums\w*|butter ?fingers|all (?:fingers and )?thumbs|fumbl\w*|uncoordinated|coordinat\w*|"
                                r"bump\w* into|incoordination|ataxia"))
_rule("coordination_change", _w(r"drop(?:s|ped|ping)?"),
      _w(r"things|stuff|everything|objects|cups?|plates?|spoons?|keys?|phone|pens?|glass(?:es)?"), gap=4)
_rule("coordination_change", _w(r"knock\w*"), _w(r"over|things|into"), gap=4)
_rule("coordination_change", _w(r"miss\w*|overshoot\w*"), _w(r"reach\w*|grab\w*|when i try|the (?:cup|handle|button|switch|light)"), gap=5)
_rule("coordination_change", _w(r"(?:(?:do|does|will) not )?go where i (?:tell|want)|slip\w* out of my (?:grip|hands?)|grabbed (?:thin )?air|goes wide|keyhole|"
                                r"cannot get the key|my aim|inaccurate|poke myself|timing is (?:completely )?(?:gone|off)"))

_rule("light_sensitivity", _w(r"photophobi\w*|draw (?:all )?the curtains|keep the (?:curtains|blinds) (?:closed|drawn|shut)|"
                              r"dark glasses (?:indoors|inside)|sunglasses (?:indoors|inside)|blinds (?:down|shut|closed)|dimmest setting"))
_rule("light_sensitivity", _w(r"light(?!(?: |-)?(?:headed|sleep|weight))s?|lighting|head ?lights|sun ?light|sunlite|sun(?:shine)?|glare|screens?|lamps?|bright\w*|tube ?lights?|torch"),
      _w(r"bother\w*|hurt\w*|sting\w*|stab\w*|pain\w*|ouch\w*|cannot (?:stand|bear|tolerate|take|look)|sensitiv\w*|"
         r"too (?:bright|much|glary)|squint\w*|winc\w*|avoid\w*|strain\w*|uncomfortable|unbearable|irritat\w*|annoy\w*|"
         r"trouble|worse|torture|murder\w*|evil|shut my eyes|bury my face"), gap=8)

_rule("nausea", _w(r"nause\w*|queas\w*|vomit\w*|throw\w* up|threw up|puk\w*|retch\w*|motion sick|sick(?! (?:of|leave|note|day))(?: to| in)? (?:my )?(?:stomach|tummy)|"
                   r"feel\w* sick(?! of)|ulti|green around the gills|hurl\w*|(?:being|be|come over) sick(?! of)|sick feeling|"
                   r"gagg?ing|bring(?:ing)? up (?:my )?(?:lunch|food|breakfast|dinner)|a bucket"))
_rule("nausea", _w(r"stomach|tummy"), _w(r"turn\w*|churn\w*|heav\w*|unsettled|roll\w*"), gap=4)

_rule("blurred_vision", _w(r"blurr?\w*"))
_rule("blurred_vision", _w(r"vision|eye ?sight|sight|eyes?|see\w*|letters|words|text|print|everything looks"),
      _w(r"fuzzy|hazy|swim\w*|smear\w*|double|unclear|not clear|cloudy|misty|foggy|(?:cannot|hard to|trouble|difficult\w* to) "
         r"focus\w*|out of focus|mush|hazz?y|smudg\w*|blobs?|run together|watercolou?rs?|a smear"), gap=8,
      unless=r"\b(?:photos? come|car)\b")
_rule("blurred_vision", _w(r"faces|captions|photos|pictures|numbers?|signs|everything|world"),
      _w(r"blobs?|smudg\w*|smear\w*|watercolou?rs?|haze|hazz?y|fuzzy|run together"), gap=8, unless=r"\b(?:photos? come|car)\b")
_rule("blurred_vision", _w(r"vision (?:has |is )?(?:gone )?(?:to )?mush|through a haze|swim\w* out of focus"))
_rule("blurred_vision", _w(r"(?:cannot|can hardly) see (?:clearly|cleerly|properly)|eyes will not focus"))

_rule("low_mood", _w(r"low mood|depress\w*|tearful|hopeless\w*|miserable|gloomy|unhappy|apathy|"
                     r"(?:feel|feeling|felt|been|am) (?:so |very |really |quite |a bit )?(?:down(?! the)|low(?! blood)|sad|empty|flat|blue)|"
                     r"cry(?:ing)? (?:a lot|often|for no|without)|(?:lost|losing|no) (?:all |any )?interest|"
                     r"(?:do not|cannot|no longer) enjoy|cannot be bothered|mood(?:s)? (?:is |are |has been )?(?:\w+ )?(?:low|down|bad|in the gutter)|"
                     r"spirits (?:are )?(?:very |so )?low|sadness|just sad|(?:i am|im) (?:so |very |really )?sad|"
                     r"(?:do not|dont) look forward|(?:do not|dont) care (?:about )?anything|nothing is fun|nothings fun|stopped caring|"
                     r"(?:made|makes|getting|got|gets) me (?:quite |really |so )?down|cannot see the point|felt nothing|"
                     r"nothing worth|pointless|feel\w* (?:so )?(?:grey|blue)"))
_rule("low_mood", _w(r"nothing"), _w(r"(?:seems?|feels?|is) (?:fun|enjoyable|interesting|worth)|enjoy|interests me|excites me"), gap=4)

_rule("neck_pain", _w(r"neck|nape"), _w(r"pain\w*|ach(?:e|es|ing|y)|sore\w*|soar|stiff\w*|hurt\w*|tight\w*|crick|kill\w*|cramp\w*|agony|clamp\w*|wreck\w*|"
         r"cannot turn|rigid|ouch"), gap=6)

_rule("palpitations", _w(r"palpitat\w*|(?:skipp?(?:ed|ing)|missed) (?:a )?(?:heart ?)?beats?"))
_rule("palpitations", _w(r"heart|hart|heartbeat|pulse|ticker|chest"),
      _w(r"rac\w*|pounding|pounds|thump\w*|thud\w*|flutter\w*|skip\w*|fast|quick\w*|hammer\w*|gallop\w*|jump\w*|irregular|"
         r"somersault\w*|bonkers|bang\w*|nineteen to the dozen|cha cha|beat\w* (?:so )?(?:loud\w*|hard|very)"), gap=8)

_COMPILED = [(s, tuple(re.compile(p) for p in parts), gap, unless and re.compile(unless))
             for s, parts, gap, unless in _RULES]

# ---------------------------------------------------------------- context
_SENTENCE = re.compile(r"(?<=[.!?;\n])\s*|\s+(?=(?:but|however|although|though|whereas|except that)\b)")
_NEGATORS = re.compile(r"\b(?:no|not|never|none|without|neither|nor|nothing like|nothing changed with|nothings changed with|denies|denied|free of|nil|"
                       r"zero|no sign of|nahi|nahin|cannot say (?:that )?i (?:have|am)|would not (?:say|call))\b")
# these read as negatives but describe an inability, which is itself the symptom
_NOT_NEGATION = re.compile(r"\b(?:not able|not been able|cannot|not only|not sure|not just|no longer able|"
                           r"not (?:as|like)\b[^.]{0,30}\b(?:before|used to)|no matter|not to mention|no idea|could not|"
                           r"(?:will|would|does|do)? ?not stop|trust myself not to)\b")
_SCOPE_END = re.compile(r"[,:]\s*(?=(?:i|my|the|it|just|only|and i|but)\b)|\band (?=(?:i|my)\b)|\b(?:just|only|instead)\b|"
                        r"\b(?:rather|although|because)\b|[,:]\s*(?=(?:cannot|can|there|also|so)\b)")
_DENIED_INSIDE = re.compile(r"\b(?:is|are|am|was|were|feel|feels|been|seem|seems)\s+not\s+(?:\w+\s){0,2}?"
                            r"(?:slow|shak|trembl|stiff|blurr|dizz|numb|tired|painful|sore|affected|fuzzy|slurr|a problem|an issue)")
_DENIED_AFTER = re.compile(r"^[^.;!?]{0,20}?\b(?:is|are|has)?\s*(?:not|never)\s+(?:a |an )?(?:problem|issue|there|the case)\b(?! before)|"
                           r"^[^.;!?]{0,40}?\bas (?:easily|good|well|steady|clear) as (?:ever|before)\b|"
                           r"^[^.!?]{0,30}?\bi (?:do not|don t|dont) (?:get|have) (?:that|it|those)\b|"
                           r"^[^.!?]{0,12}?,? nothing (?:blurr|numb|stiff|wrong)|^\w*\s+no\b|"
                           r"^\s*[:,-]\s*(?:no|none|nil)\b|"
                           r"^\s*(?:is|are) (?:still )?(?:fine|normal|okay|ok|sharp|good|great|perfect|spot on|crisp|as good as ever|unchanged)\b")

_RELATIVE = (r"(?:father|mother|dad|mum|mom|papa|mummy|wife|husband|partner|son|daughter|brother|sister|grand\w+|"
             r"nan|uncle|aunt|cousin|friend|neighbou?r|colleague|boss|flatmate|roommate|baby|child|kid)")
_SUBJECT = re.compile(rf"\b(?P<self>i|me|myself|mine)\b|(?P<other2>^\s*(?:and |but |also )?(?:mother|mom|mum|father|dad|papa|gran\w*|uncle|aunt\w*)\b(?! and i\b))|\b(?P<other>(?:my|our) (?:\w+ )?{_RELATIVE}s?|he|she)\b|"
                      rf"\b(?P<self2>my|our)\b(?! (?:\w+ )?{_RELATIVE})")
_REPORTS_ON_ME = re.compile(rf"\b(?:{_RELATIVE}|he|she|they|people|everyone|family)\b[^.;]{{0,25}}?\b(?:says?|said|told|"
                            r"thinks?|notic\w+|keeps? (?:saying|telling|asking)|complain\w*|points? out|reckons?|feels?)\b"
                            r"[^.;]{0,20}?\b(?:i|me|my)\b")

_HYPOTHETICAL = re.compile(
    r"\bwhat if\b|\bsuppose\b|\bif i (?:ever |start |get |got |began |were |was to )|\bin case\b|"
    r"\b(?:worried|worry|afraid|scared|anxious|fear\w*|wonder\w*|concerned)\b[^.;,]{0,30}?\b(?:will|might|may|could|would|"
    r"going to|about getting|of getting|about having)\b|\b(?:can|could|does|do|is|are|will|would)\b [^.;?]{0,60}\?|"
    r"\b(?:scared|worried|afraid|fear)\b[^.;,]{0,30}?\bone day\b|\bwhether (?:i had|i would) notice\b|"
    r"\bshould i (?:ring|call|see|worry|go)\b|\bif (?:my|the) \w+ (?:begins?|starts?)\b|"
    r"\b(?:sign|symptom) of\b|\bwill i\b|\bam i going to\b|\bhow (?:do|would) (?:i|you) know\b|\bdo people\b|"
    r"\bwhat (?:causes?|happens)\b")
_UNCERTAIN = re.compile(r"\b(?:maybe|may be|might|possibly|perhaps|not sure|not certain|unsure|could be|i think|i guess|"
                        r"do not know (?:if|whether)|cannot tell (?:if|whether)|wonder (?:if|whether)|imagining|"
                        r"not convinced|cannot (?:decide|say|tell) (?:if|whether)|i cannot say|i could not say|question (?:if|whether)|thinks? .{0,30}did not notice|"
                        r"or (?:is it|am i) just|seems? like it could|pata nahi)\b")
_PAST = re.compile(r"\b(?:used to(?! be)|no longer|not any ?more|any ?more now|went away|gone away|are gone|gone now|"
                   r"(?:it|that|which) (?:has )?stopped|resolved|cleared(?: up)?|got better|is better now|fine now|okay now|sorted now|"
                   r"(?<!than )(?<!compared to )last (?:year|month)|years? (?:ago|back)|months? (?:ago|back)|as a (?:child|kid|teenager|toddler|baby|boy|girl|student|young \w+)|"
                   r"recovered (?:fully|completely)|(?:fully|completely) recovered|nothing since|not had (?:one|any|it|that) since|"
                   r"when i was|in the past|previously|back then|in (?:19|20)\d\d|once upon|had it before|in childhood|decade ago|"
                   r"back to (?:normal|full strength)|(?:has )?(?:completely )?settled|come out of it|gone today|"
                   r"(?:okay|fine|normal) today|for a (?:while|few \w+) (?:after|but|last))\b")
_RESOLVED = re.compile(r"\b(?:back to (?:normal|full strength)|returned to normal|fine now|speech is fine|sleep fine|"
                       r"perfectly (?:okay|fine) today|not now|gone today|has (?:completely |now )?settled|settled down|"
                       r"come out of it|it is no more|nothing of the sort since|has gone$|before i changed|"
                       r"who (?:cannot|can not))\b")
_STILL_NOW = re.compile(r"\b(?:still|again|now|since|ever since|these days|lately|recently|currently|today|getting worse|"
                        r"started|come back|came back|returned)\b")
_COMPARISON = re.compile(r"\b(?:than|like|as|which|that|things)\s+(?:\w+\s){0,2}?(?:i\s+)?(?:always |never )?used to\b|\bused to\b[^.;]{0,50}\b(?:now|but)\b")


@dataclass(frozen=True)
class Mention:
    symptom: str
    status: str
    evidence: str

    def as_dict(self) -> dict:
        return asdict(self)


def _words_between(text: str, a: tuple[int, int], b: tuple[int, int]) -> int:
    lo, hi = (a[1], b[0]) if a[1] <= b[0] else (b[1], a[0])
    return len(text[lo:hi].split()) if hi > lo else 0


def _spans(sentence: str, parts, gap: int):
    """Spans where every part occurs within `gap` words of the previous one, in any order."""
    first = [m.span() for m in parts[0].finditer(sentence)]
    for start in first:
        chosen = [start]
        for part in parts[1:]:
            options = [m.span() for m in part.finditer(sentence)
                       if all(m.start() >= c[1] or m.end() <= c[0] or len(parts) == 2 for c in chosen)]
            options = [o for o in options if min(_words_between(sentence, o, c) for c in chosen) <= gap]
            if not options:
                break
            chosen.append(min(options, key=lambda o: min(_words_between(sentence, o, c) for c in chosen)))
        else:
            yield min(c[0] for c in chosen), max(c[1] for c in chosen), [c[0] for c in chosen]


# "never had a headache like this", "never had such dizziness": a first time, not a denial (22 Dec 2026; it was dropped).
_FIRST_TIME = re.compile(r"\bnever\b[^.,;!?]{0,60}\b(?:like this|such|(?:this|so|as) (?:bad|severe|strong|painful|intense)|until (?:now|today|this))\b")
# "my father has a tremor and so do i": the symptom is the writer's as well.
_ME_TOO = re.compile(r"\b(?:so (?:do|have|am|did) i|me too|as do i|i (?:do|have it|get it) (?:too|as well)|now (?:i|me)(?: too)?$|same as me)\b")


def _negated(sentence: str, start: int, end: int, part_starts: list[int]) -> bool:
    """A negation before any of the parts ("i sleep fine, no trouble sleeping") or right after the whole."""
    if _FIRST_TIME.search(sentence):
        return False
    if re.search(r"\bonly (?:when|while|if)\b", sentence[start:end]):      # "not at rest, only when pouring"
        return False
    if _DENIED_INSIDE.search(sentence[start:end]) or _DENIED_AFTER.search(sentence[end:]):
        return True
    return any(_negated_before(sentence, p) for p in part_starts)


def _negated_before(sentence: str, start: int) -> bool:
    before = _NOT_NEGATION.sub(" ~ ", sentence[:start])
    cues = list(_NEGATORS.finditer(before))
    if not cues:
        return False
    between = before[cues[-1].end():]
    scope = between + sentence[start:start + 8]           # the word after a comma decides whether the scope ended
    ends = _SCOPE_END.search(scope)
    return not (ends and ends.start() < len(between) + 1) and len(between.split()) <= 7


def _other_person(sentence: str, start: int, end: int) -> bool:
    if _REPORTS_ON_ME.search(sentence) or _ME_TOO.search(sentence) or re.search(r"\bmy (?:speech|words|voice|handwriting|writing)\b", sentence):
        return False
    named = re.search(r"\b(?:grandma|grandpa|grandad|granny|grandads|dad|dads|mum|mums|appa|amma|uncle|aunty?|auntie)\b", sentence[:start])
    found = [m for m in _SUBJECT.finditer(sentence[:end])]
    if named and not any(m.lastgroup == "self" for m in _SUBJECT.finditer(sentence[named.end():start])) \
            and not re.search(r"\bmy\s+$", sentence[:named.start()]):
        return True
    if not found:
        return False
    before = [m for m in found if m.start() < start] or found
    return before[-1].lastgroup in ("other", "other2")


def _status(sentence: str, start: int, end: int, part_starts: list[int]) -> str:
    # the clause holding the mention, for cues that should not reach across the sentence
    left = max((m.end() for m in re.finditer(r"[,:]|\band\b", sentence[:start])), default=0)
    right = next((end + m.start() for m in re.finditer(r"[,:]|\band (?=i\b|my\b)", sentence[end:])), len(sentence))
    clause = sentence[left:right]
    if _other_person(sentence, start, end):
        return "other"
    if _HYPOTHETICAL.search(sentence):
        return "hypothetical"
    if _negated(sentence, start, end, part_starts):
        past = _PAST.search(clause) and not _STILL_NOW.search(clause)
        return "past" if past else "denied"
    if _RESOLVED.search(sentence) and not re.search(r"\bstill\b", clause):
        return "past"
    if _UNCERTAIN.search(sentence if re.search(r"convinced|cannot (?:say|decide)|could not say|did not notice", sentence) else clause) or re.match(r"\s*(?:maybe|not sure|i think|i do not know)\b", sentence):
        return "uncertain"
    if _PAST.search(sentence) and not _COMPARISON.search(sentence):
        if not _STILL_NOW.search(sentence) or re.search(r"\b(?:no longer|not any ?more|went away|fine now|better now|"
                                                        r"okay now|gone now|resolved)\b", clause):
            return "past"
    return "present"


_OBJECT_SUBJECT = re.compile(r"\b(?:cars?|steering|chair|table|door|hinge|internet|computer|laptop|wifi)\b(?: \w+){0,3} ?$")
_NOT_SLOWNESS = re.compile(r"^(?: \w+){0,3} to (?:get (?:off )?to )?(?:sleep|doze|load)\b")
_PRIORITY = {"present": 5, "denied": 4, "uncertain": 3, "past": 2, "hypothetical": 1, "other": 0}


def analyse(text: str) -> list[Mention]:
    """Every symptom the text refers to, with its status and the words it was read from."""
    best: dict[str, Mention] = {}
    for sentence in _SENTENCE.split(normalise(text)):
        if not sentence:
            continue
        for symptom, parts, gap, unless in _COMPILED:
            for start, end, part_starts in _spans(sentence, parts, gap):
                if unless and unless.search(sentence[start:end]):
                    continue
                if _OBJECT_SUBJECT.search(sentence[:start]):
                    continue
                if symptom == "slowness" and _NOT_SLOWNESS.search(sentence[end:]):
                    continue
                status = _status(sentence, start, end, part_starts)
                old = best.get(symptom)
                if old is None or _PRIORITY[status] > _PRIORITY[old.status]:
                    best[symptom] = Mention(symptom, status, sentence[start:end].strip())
    # a more specific reading replaces the general one
    if {"rest_tremor", "action_tremor"} & set(best):
        best.pop(UNSPECIFIED_TREMOR, None)
    if "neck_pain" in best and "stiffness" in best and re.search(r"neck|nape", best["stiffness"].evidence):
        best.pop("stiffness")
    if "word_finding" in best and "memory_complaint" in best and re.search(r"\b(?:words?|thing\w*)\b", best["memory_complaint"].evidence):
        best.pop("memory_complaint")
    return sorted(best.values(), key=lambda m: m.symptom)
