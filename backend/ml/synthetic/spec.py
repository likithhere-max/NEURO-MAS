"""
The simulator's rules, in one place. Every number below was chosen by an engineer to make data that is useful for
testing software: none comes from patient data, epidemiology or clinical guidance.

"Patterns" are simulated categories, not diagnoses. Four of them are ordinary or non-neurological explanations, and
all of them share symptoms with others on purpose.
"""
from __future__ import annotations

# symptom -> ways a person might say it. {d} is replaced by a duration phrase by the text builder.
SYMPTOMS: dict[str, tuple[str, ...]] = {
    "headache": ("headaches", "my head hurts", "a pounding head"),
    "dizziness": ("dizziness", "feeling dizzy", "light headed spells"),
    "fatigue": ("tiredness", "feeling exhausted", "no energy"),
    "sleep_problem": ("trouble sleeping", "poor sleep", "waking up at night"),
    "rest_tremor": ("hand shaking while resting", "tremor at rest", "fingers trembling when I sit still"),
    "action_tremor": ("hands shaking when I hold a cup", "tremor when using my hands", "shaky hands while eating"),
    "handwriting_change": ("handwriting getting smaller", "messy handwriting", "trouble writing"),
    "walking_difficulty": ("difficulty walking", "shuffling when I walk", "walking has become slow"),
    "stiffness": ("stiff muscles", "stiffness in my arm", "my body feels stiff"),
    "slowness": ("moving more slowly", "slow movements", "everything takes longer"),
    "balance_problem": ("balance problems", "feeling unsteady", "losing my balance"),
    "falls": ("a fall recently", "falling", "I have fallen"),
    "memory_complaint": ("forgetting things", "memory problems", "losing track of appointments"),
    "word_finding": ("trouble finding words", "words not coming", "stuck for words"),
    "speech_change": ("softer speech", "slurred speech at times", "my voice has changed"),
    "numbness": ("numbness in my feet", "tingling in my hands", "pins and needles"),
    "coordination_change": ("clumsiness", "dropping things", "poor coordination"),
    "light_sensitivity": ("light bothers me", "sensitive to bright light", "glare hurts"),
    "nausea": ("nausea", "feeling sick", "queasiness"),
    "blurred_vision": ("blurred vision", "vision going fuzzy", "trouble focusing my eyes"),
    "low_mood": ("low mood", "feeling down", "loss of interest"),
    "neck_pain": ("neck pain", "a sore neck", "tight shoulders and neck"),
    "palpitations": ("heart racing", "palpitations", "a fluttering heart"),
}
SYMPTOM_NAMES = list(SYMPTOMS)

# pattern -> (mean age, age sd, P(sudden onset), mean duration weeks, {symptom: P(present)})
PATTERNS: dict[str, tuple] = {
    "movement_slowing": (66, 10, .02, 60, dict(rest_tremor=.65, slowness=.7, stiffness=.6, handwriting_change=.5,
        walking_difficulty=.45, balance_problem=.25, speech_change=.25, low_mood=.3, sleep_problem=.35, falls=.12,
        fatigue=.3)),
    "action_tremor": (55, 16, .04, 120, dict(action_tremor=.85, handwriting_change=.45, coordination_change=.25,
        speech_change=.1, sleep_problem=.15, fatigue=.15, rest_tremor=.1)),
    "episodic_headache": (37, 12, .2, 50, dict(headache=.95, light_sensitivity=.65, nausea=.55, blurred_vision=.3,
        neck_pain=.35, fatigue=.35, dizziness=.25, sleep_problem=.3)),
    "peripheral_sensory": (60, 12, .05, 40, dict(numbness=.9, balance_problem=.45, walking_difficulty=.3,
        coordination_change=.2, falls=.15, sleep_problem=.25, fatigue=.2)),
    "cognitive_change": (74, 8, .02, 70, dict(memory_complaint=.85, word_finding=.6, low_mood=.3, sleep_problem=.3,
        coordination_change=.12, fatigue=.2, walking_difficulty=.12)),
    "balance_dizziness": (57, 15, .5, 8, dict(dizziness=.9, balance_problem=.65, nausea=.45, blurred_vision=.2,
        falls=.15, headache=.2, walking_difficulty=.2)),
    # --- ordinary / non-neurological explanations that look similar ---
    "stress_and_sleep": (36, 12, .1, 14, dict(fatigue=.75, sleep_problem=.8, headache=.5, memory_complaint=.35,
        low_mood=.4, neck_pain=.35, dizziness=.15, palpitations=.2, action_tremor=.1, word_finding=.15)),
    "medication_side_effect": (64, 13, .3, 6, dict(dizziness=.6, fatigue=.6, action_tremor=.3, nausea=.35,
        balance_problem=.3, sleep_problem=.3, memory_complaint=.2, slowness=.2, blurred_vision=.2)),
    "general_medical": (52, 17, .15, 18, dict(fatigue=.8, dizziness=.4, numbness=.25, palpitations=.45,
        headache=.3, action_tremor=.2, low_mood=.2, memory_complaint=.15, sleep_problem=.25)),
    "ordinary_variation": (45, 18, .25, 4, dict(headache=.25, fatigue=.3, sleep_problem=.25, neck_pain=.2,
        dizziness=.08, memory_complaint=.1)),
}
PATTERN_NAMES = list(PATTERNS)
NON_NEUROLOGICAL = ("stress_and_sleep", "medication_side_effect", "general_medical", "ordinary_variation")
HISTORY = ("diabetes", "hypertension", "thyroid_disorder", "anaemia", "prior_migraine", "family_tremor")
TRAJECTORIES = ("stable", "improving", "worsening", "fluctuating")
