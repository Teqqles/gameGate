"""Generative English questions.

Like maths, questions are GENERATED from rules over word pools rather than read
from a fixed list. This gives hundreds of distinct questions per tier from a
compact, maintainable source, so the same handful never recurs every quiz.

Two families:
  * grammar  — a rule (pluralise, past tense, comparative, ...) applied to a
               word drawn from that rule's pool. The pool entry carries the
               correct answer, so irregulars ("child"->"children") are explicit,
               never guessed.
  * spelling — a word given by definition/clue. Where UK and US spellings
               differ, the entry carries BOTH; the prompt asks for the region's
               spelling and the other spelling is offered as `alt` so that, with
               accept_both on, either is accepted.

Every pool entry has a `min_tier`: the youngest difficulty tier it may appear
at. A quiz for tier T draws from all entries with min_tier <= T, so older kids
see a superset (harder words) and younger kids never see above their level.
"""

import random
from gamegate.quiz.maths import Question


# --- Grammar rules -----------------------------------------------------------
# Each rule is (question_template, list of (prompt_word, answer, min_tier)).
# The template's {w} is filled with prompt_word.

_PLURALS = [
    ("cat", "cats", 1), ("dog", "dogs", 1), ("cup", "cups", 1),
    ("hat", "hats", 1), ("book", "books", 1), ("tree", "trees", 1),
    ("box", "boxes", 2), ("bus", "buses", 2), ("dish", "dishes", 2),
    ("fox", "foxes", 2), ("glass", "glasses", 2), ("brush", "brushes", 2),
    ("baby", "babies", 3), ("lady", "ladies", 3), ("city", "cities", 3),
    ("party", "parties", 3), ("story", "stories", 3), ("penny", "pennies", 3),
    ("child", "children", 4), ("mouse", "mice", 4), ("foot", "feet", 4),
    ("tooth", "teeth", 4), ("man", "men", 4), ("woman", "women", 4),
    ("leaf", "leaves", 5), ("knife", "knives", 5), ("wife", "wives", 5),
    ("half", "halves", 5), ("shelf", "shelves", 5), ("loaf", "loaves", 5),
    ("goose", "geese", 6), ("cactus", "cacti", 7), ("fungus", "fungi", 7),
    ("crisis", "crises", 8), ("analysis", "analyses", 9),
    ("thesis", "theses", 9), ("phenomenon", "phenomena", 10),
    ("criterion", "criteria", 10), ("datum", "data", 8), ("index", "indices", 9),
]

_PAST_TENSE = [
    ("walk", "walked", 1), ("jump", "jumped", 1), ("play", "played", 1),
    ("look", "looked", 1), ("help", "helped", 1), ("call", "called", 1),
    ("run", "ran", 2), ("go", "went", 2), ("see", "saw", 2),
    ("eat", "ate", 2), ("come", "came", 2), ("give", "gave", 2),
    ("buy", "bought", 3), ("bring", "brought", 3), ("think", "thought", 3),
    ("teach", "taught", 3), ("catch", "caught", 3), ("fight", "fought", 4),
    ("swim", "swam", 4), ("sing", "sang", 4), ("ring", "rang", 4),
    ("drink", "drank", 4), ("begin", "began", 5), ("fly", "flew", 5),
    ("draw", "drew", 5), ("grow", "grew", 5), ("know", "knew", 6),
    ("throw", "threw", 6), ("wear", "wore", 6), ("tear", "tore", 7),
    ("freeze", "froze", 7), ("choose", "chose", 7), ("rise", "rose", 8),
]

_PAST_PARTICIPLE = [
    ("eat", "eaten", 5), ("write", "written", 5), ("give", "given", 5),
    ("take", "taken", 5), ("break", "broken", 5), ("speak", "spoken", 6),
    ("choose", "chosen", 6), ("drive", "driven", 6), ("ride", "ridden", 6),
    ("sing", "sung", 6), ("ring", "rung", 7), ("swim", "swum", 7),
    ("hide", "hidden", 7), ("bite", "bitten", 7), ("forget", "forgotten", 8),
    ("freeze", "frozen", 8), ("shake", "shaken", 8), ("steal", "stolen", 8),
    ("tear", "torn", 9), ("wear", "worn", 9), ("swear", "sworn", 9),
]

_COMPARATIVE = [
    ("big", "bigger", 2), ("small", "smaller", 2), ("fast", "faster", 2),
    ("slow", "slower", 2), ("tall", "taller", 2), ("short", "shorter", 2),
    ("happy", "happier", 3), ("easy", "easier", 3), ("busy", "busier", 3),
    ("early", "earlier", 4), ("heavy", "heavier", 4), ("pretty", "prettier", 4),
    ("good", "better", 3), ("bad", "worse", 4), ("far", "further", 5),
    ("little", "less", 5),
]

_SUPERLATIVE = [
    ("big", "biggest", 3), ("small", "smallest", 3), ("fast", "fastest", 3),
    ("tall", "tallest", 3), ("happy", "happiest", 4), ("easy", "easiest", 4),
    ("good", "best", 3), ("bad", "worst", 4), ("far", "furthest", 6),
    ("heavy", "heaviest", 5), ("early", "earliest", 5),
]

_ADVERB = [
    ("happy", "happily", 5), ("quick", "quickly", 4), ("slow", "slowly", 4),
    ("loud", "loudly", 4), ("quiet", "quietly", 5), ("careful", "carefully", 5),
    ("easy", "easily", 5), ("angry", "angrily", 6), ("gentle", "gently", 6),
    ("terrible", "terribly", 7), ("simple", "simply", 6), ("true", "truly", 7),
    ("automatic", "automatically", 9), ("dramatic", "dramatically", 9),
]

_CONTRACTION = [
    ("do not", "don't", 3), ("did not", "didn't", 3), ("is not", "isn't", 3),
    ("are not", "aren't", 3), ("can not", "can't", 3), ("will not", "won't", 4),
    ("would not", "wouldn't", 5), ("should not", "shouldn't", 5),
    ("could not", "couldn't", 5), ("have not", "haven't", 4),
    ("has not", "hasn't", 4), ("was not", "wasn't", 4), ("were not", "weren't", 5),
    ("I am", "I'm", 3), ("you are", "you're", 4), ("they are", "they're", 4),
    ("we are", "we're", 4), ("it is", "it's", 4), ("that is", "that's", 4),
]

_OPPOSITE = [
    ("day", "night", 1), ("hot", "cold", 1), ("big", "small", 1),
    ("up", "down", 1), ("fast", "slow", 1), ("happy", "sad", 1),
    ("open", "closed", 2), ("wet", "dry", 2), ("full", "empty", 2),
    ("hard", "soft", 2), ("light", "dark", 2), ("clean", "dirty", 2),
    ("ancient", "modern", 5), ("brave", "cowardly", 6), ("generous", "selfish", 7),
    ("expand", "contract", 8), ("ascend", "descend", 8), ("scarce", "abundant", 9),
]

# rule name -> (prompt template, pool). Templates keep answers unambiguous.
_GRAMMAR_RULES = {
    "plural": ("Plural of '{w}'", _PLURALS),
    "past": ("Past tense of '{w}'", _PAST_TENSE),
    "participle": ("Past participle of '{w}'", _PAST_PARTICIPLE),
    "comparative": ("Comparative of '{w}' (e.g. tall -> taller)", _COMPARATIVE),
    "superlative": ("Superlative of '{w}' (e.g. tall -> tallest)", _SUPERLATIVE),
    "adverb": ("Adverb form of '{w}'", _ADVERB),
    "contraction": ("Contraction of '{w}'", _CONTRACTION),
    "opposite": ("Opposite of '{w}'", _OPPOSITE),
}


# --- Spelling ---------------------------------------------------------------
# Region-neutral clue words (spelled the same in UK and US). Clues are
# definitions only — they never contain the answer word.
# (clue, answer, min_tier)
_SPELL_COMMON = [
    ("A pet that barks", "dog", 1), ("Frozen water", "ice", 1),
    ("The colour of a clear midday sky", "blue", 1),
    ("The number after nine", "ten", 1),
    ("A large animal with a trunk and tusks", "elephant", 3),
    ("Frozen rain that falls in winter", "snow", 2),
    ("A place where you borrow books", "library", 5),
    ("A person whose job is to teach", "teacher", 4),
    ("A doctor who treats animals", "veterinarian", 8),
    ("The study of stars and planets", "astronomy", 9),
    ("The fear of enclosed spaces", "claustrophobia", 11),
    ("Government by the people, for the people", "democracy", 10),
    ("A word meaning very pleased or happy", "delighted", 6),
    ("A word meaning hardly ever", "rarely", 6),
    ("A word meaning absolutely necessary", "essential", 8),
    ("A word meaning happening once a year", "annual", 7),
    ("A shape with three sides", "triangle", 4),
    ("The number that is twelve of something", "dozen", 4),
    ("The season after summer, when leaves fall", "autumn", 5),
    ("A person who flies an aircraft", "pilot", 4),
    ("A verb meaning to make something bigger", "enlarge", 6),
    ("A young dog", "puppy", 2),
    ("What you give to a question", "answer", 3),
    ("The yearly celebration of the day you were born", "birthday", 3),
    ("A word meaning full of energy and life", "energetic", 8),
    ("The opposite of temporary", "permanent", 9),
    ("A person who studies the weather", "meteorologist", 11),
]

# Words spelled differently by region. Clues are DEFINITIONS ONLY and must not
# reveal either spelling — the region label in the prompt tells the child which
# variant to produce; the other variant is accepted via `alt` when accept_both.
# (clue, uk_spelling, us_spelling, min_tier)
_SPELL_REGIONAL = [
    ("the property of being red, blue or green", "colour", "color", 3),
    ("the one you like best of all", "favourite", "favorite", 3),
    ("the exact middle point of something", "centre", "center", 5),
    ("a building where you watch plays", "theatre", "theater", 5),
    ("verb: to arrange things into a tidy order", "organise", "organize", 4),
    ("verb: to know someone again when you see them", "recognise", "recognize", 7),
    ("verb: to examine something in fine detail", "analyse", "analyze", 7),
    ("verb: to say you are sorry", "apologise", "apologize", 8),
    ("the person who lives next door to you", "neighbour", "neighbor", 8),
    ("noun: protecting against an attack", "defence", "defense", 6),
    ("the -ing form of the verb 'to travel'", "travelling", "traveling", 6),
    ("rings, necklaces and bracelets, collectively", "jewellery", "jewelry", 9),
    ("a skilful or clever movement", "manoeuvre", "maneuver", 9),
    ("a printed list of items for sale", "catalogue", "catalog", 10),
    ("a light, silvery metal, chemical symbol Al", "aluminium", "aluminum", 11),
    ("the green fungus that grows on old bread", "mould", "mold", 11),
    ("an adjective meaning doubtful, not easily convinced", "sceptical", "skeptical", 12),
    ("a current of cold air in a room", "draught", "draft", 12),
    ("the colour between black and white", "grey", "gray", 4),
    ("the main metric unit for measuring liquid volume", "litre", "liter", 5),
    ("the base metric unit of length, equal to 100 cm", "metre", "meter", 5),
    ("noun: repeated exercise to improve a skill", "practice", "practice", 7),
    ("noun: an official document giving permission", "licence", "license", 8),
    ("the rubber ring around a wheel", "tyre", "tire", 5),
    ("a farm tool that turns over soil", "plough", "plow", 6),
    ("a machine with wings that flies through the air", "aeroplane", "airplane", 6),
    ("a printed guide listing a show's acts or players", "programme", "program", 6),
]


def _eligible(pool, tier):
    """Entries in `pool` whose min_tier is at or below the child's tier."""
    return [e for e in pool if e[-1] <= tier]


def _gen_grammar(tier: int, rng: random.Random) -> Question:
    # Only pick rules that actually have an in-tier entry.
    usable = [name for name, (_, pool) in _GRAMMAR_RULES.items()
              if _eligible(pool, tier)]
    name = rng.choice(usable)
    template, pool = _GRAMMAR_RULES[name]
    word, answer, _ = rng.choice(_eligible(pool, tier))
    return Question(prompt=template.format(w=word), answer=answer, topic="english")


def _gen_spelling(tier: int, region: str, rng: random.Random) -> Question:
    region = region.upper()
    common = _eligible(_SPELL_COMMON, tier)
    regional = _eligible(_SPELL_REGIONAL, tier)
    # Weight toward the larger set so both stay well represented.
    if regional and (not common or rng.random() < 0.5):
        clue, uk, us, _ = rng.choice(regional)
        answer, alt = (uk, us) if region != "US" else (us, uk)
        label = "British" if region != "US" else "American"
        prompt = f"{label} spelling — {clue}"
        return Question(prompt=prompt, answer=answer, topic="english", alt=(alt,))
    clue, answer, _ = rng.choice(common)
    return Question(prompt=f"Spell: {clue}", answer=answer, topic="english")


def gen_english(tier: int, region: str, rng: random.Random) -> Question:
    if rng.random() < 0.5:
        return _gen_grammar(tier, rng)
    return _gen_spelling(tier, region, rng)


def _norm(s: str) -> str:
    return s.strip().lower()


def grade_english(question: Question, given: str, region: str, accept_both: bool) -> bool:
    if _norm(given) == _norm(question.answer):
        return True
    if accept_both:
        for a in question.alt:
            if _norm(given) == _norm(a):
                return True
    return False
