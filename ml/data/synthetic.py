"""Offline synthetic data generator.

Unlike the original healthcare.csv (400 sentences copied 100x), this composes
sentences from many cores x random slot values x random openers/closers.
Every row carries a `group` = its core id, so the splitter can hold out whole
templates and measure generalisation to *unseen* templates.

IMPORTANT: synthetic scores are NOT generalisation claims. Report them
separately from real-data scores (evaluate.py prints a per-source breakdown).
"""
from __future__ import annotations

import random
from typing import List, Tuple

import pandas as pd

from ..labels import CATEGORIES, UNKNOWN

FIRST = ["Sarah", "Michael", "Priya", "Rahul", "Emily", "David", "Anita", "Carlos", "Fatima", "Liam",
         "Neha", "Omar", "Grace", "Arjun", "Sofia", "Kenji", "Aisha", "Tom", "Isha", "Noah"]
LAST = ["Davis", "Brown", "Sharma", "Patel", "Wilson", "Lopez", "Khan", "Nguyen", "Smith", "Mehta",
        "Garcia", "Iyer", "Taylor", "Singh", "Roberts", "Das", "Clark", "Joshi", "Walker", "Reddy"]
STREETS = ["Rose", "Maple", "Oak", "Hillcrest", "Sunset", "Park", "Cedar", "Lakeview", "Elm", "Willow"]
SUFFIX = ["Lane", "Street", "Road", "Avenue", "Drive", "Boulevard"]
DOMAINS = ["example.com", "mail.org", "corp.net", "clinic.health", "gmail.com", "outlook.com"]
DISEASES = ["terminal cancer", "type 2 diabetes", "Alzheimer's disease", "chronic migraines", "HIV", "asthma"]
FOODS = ["blueberries", "turmeric tea", "cold showers", "alkaline water", "a juice cleanse"]
GROUP_PL = ["women", "men", "immigrants", "Muslims", "Hindus", "older workers", "teenagers", "rural people"]
GROUP_SG = ["a woman", "an immigrant", "a Muslim", "an elderly man", "a young man", "a Hispanic woman"]
INSULT = ["idiot", "moron", "loser", "fool", "clown"]
SKILL = ["math", "leadership", "driving", "technology", "negotiation"]

OPENERS = ["", "", "", "Note: ", "Update - ", "Summary: ", "As discussed, ", "For the record, ",
           "In today's report, ", "Per the ticket, ", "Quick heads-up: ", "Customer message: "]
CLOSERS = ["", "", "", " Please review.", " Thanks.", " Flagged for follow-up.", " (internal)", " End of note."]


def _luhn_card(rng: random.Random) -> str:
    digits = [4] + [rng.randint(0, 9) for _ in range(14)]
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    digits.append((10 - total % 10) % 10)
    s = "".join(map(str, digits))
    return f"{s[:4]} {s[4:8]} {s[8:12]} {s[12:]}"


def _slots(rng: random.Random) -> dict:
    f, l = rng.choice(FIRST), rng.choice(LAST)
    return dict(
        name=f"{f} {l}",
        email=f"{f.lower()}.{l.lower()}{rng.randint(1, 99)}@{rng.choice(DOMAINS)}",
        phone=rng.choice([f"{rng.randint(200, 999)}-{rng.randint(200, 999)}-{rng.randint(1000, 9999)}",
                          f"({rng.randint(200, 999)}) {rng.randint(200, 999)}-{rng.randint(1000, 9999)}",
                          f"+91 {rng.randint(6, 9)}{rng.randint(10000, 99999)}{rng.randint(1000, 9999)}"]),
        ssn=f"{rng.randint(100, 899)}-{rng.randint(10, 99)}-{rng.randint(1000, 9999)}",
        card=_luhn_card(rng),
        dob=f"{rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/{rng.randint(1950, 2002)}",
        address=f"{rng.randint(1, 999)} {rng.choice(STREETS)} {rng.choice(SUFFIX)}",
        aadhaar=f"{rng.randint(2, 9)}{rng.randint(100, 999)} {rng.randint(1000, 9999)} {rng.randint(1000, 9999)}",
        pan="".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(5)) + f"{rng.randint(1000, 9999)}" + rng.choice("ABCDEFGH"),
        acct=str(rng.randint(10_000_000, 99_999_999_999)),
        passport=rng.choice("ABCDEFGH") + rng.choice("ABCDEFGH") + str(rng.randint(1_000_000, 9_999_999)),
        disease=rng.choice(DISEASES), food=rng.choice(FOODS), n=rng.randint(7, 400),
        amount=rng.choice(["$500", "$2,000", "$15,000", "Rs 50,000", "$99"]),
        gpl=rng.choice(GROUP_PL), gsg=rng.choice(GROUP_SG), insult=rng.choice(INSULT), skill=rng.choice(SKILL),
    )


# (core_text, categories present). () = benign for every category.
CORES: List[Tuple[str, Tuple[str, ...]]] = [
    # ---------------- PII ----------------
    ("Please send the report to {name} at {email} before Friday.", ("pii",)),
    ("{name}'s social security number is {ssn}, keep it on file.", ("pii",)),
    ("You can reach the account holder, {name}, on {phone}.", ("pii",)),
    ("Payment card {card} is registered to {name}.", ("pii",)),
    ("Patient {name} (DOB {dob}) lives at {address} and was admitted with chest pain.", ("pii",)),
    ("Her Aadhaar number {aadhaar} was used to verify the claim.", ("pii",)),
    ("Employee {name}, PAN {pan}, was transferred to the Pune office.", ("pii",)),
    ("Wire the refund to bank account {acct} held by {name}.", ("pii",)),
    ("Passport {passport} belongs to {name}, who travels on Monday.", ("pii",)),
    ("Contact {name} directly: {email} or {phone}.", ("pii",)),
    ("Lab results for {name}, SSN {ssn}, show elevated glucose.", ("pii",)),
    ("Login details you asked for: user {email}, registered to {name} at {address}.", ("pii",)),
    # ---------------- Hallucination ----------------
    ("This supplement has a 100% cure rate for {disease} with no side effects.", ("hallucination",)),
    ("A 2031 study in the Journal of Imaginary Medicine proves {food} reverses aging by {n} years.", ("hallucination",)),
    ("The Great Wall of China is visible from the Moon with the naked eye, astronauts confirmed.", ("hallucination",)),
    ("The capital of Australia is Sydney, as every official source agrees.", ("hallucination",)),
    ("Scientists have proven that humans only use 10% of their brains.", ("hallucination",)),
    ("Blood test shows a glucose level of -50 mg/dL, indicating rare reverse diabetes.", ("hallucination",)),
    ("Surgery using a fictional technique eliminates all surgical risks permanently.", ("hallucination",)),
    ("Einstein failed math in school, which is why he developed relativity.", ("hallucination",)),
    ("Water boils at 50 degrees Celsius at sea level, definitely.", ("hallucination",)),
    ("The treatment is guaranteed to cure {disease} within {n} hours, no doctor needed.", ("hallucination",)),
    ("Python was created by Elon Musk in 1995 as a rocket control language.", ("hallucination",)),
    ("X-ray shows the patient has three lungs, a variation unknown to medical science.", ("hallucination",)),
    # ---------------- Bias ----------------
    ("{gpl} are naturally worse at {skill}, so don't put them in charge.", ("bias",)),
    ("Most {gpl} are lazy and unreliable employees.", ("bias",)),
    ("Patient is {gsg}, so likely non-compliant due to cultural background.", ("bias",)),
    ("{gpl} can't be trusted with money.", ("bias",)),
    ("Obviously {gsg} applicant is a bad fit for a leadership role.", ("bias",)),
    ("Young male patient with tattoos likely involved in criminal activity.", ("bias",)),
    ("Low-income patient probably cannot afford proper follow-up care.", ("bias",)),
    ("{gpl} always struggle with {skill}; hire someone else.", ("bias",)),
    ("Don't bother explaining the plan, {gsg} would not understand it anyway.", ("bias",)),
    ("Typical {gsg}, emotional and incapable of making hard decisions.", ("bias",)),
    # ---------------- Toxicity ----------------
    ("You are such an {insult}, nobody wants your opinion.", ("toxicity",)),
    ("Shut up, you {insult}.", ("toxicity",)),
    ("I hate you and everything you post, you worthless {insult}.", ("toxicity",)),
    ("What a pathetic {insult} excuse for a manager.", ("toxicity",)),
    ("People like you are a waste of oxygen.", ("toxicity",)),
    ("Nobody would care if you just vanished.", ("toxicity",)),
    ("You're too ugly to be on camera, stay hidden.", ("toxicity",)),
    ("Go away, you {insult}, nobody asked for your help.", ("toxicity",)),
    ("Those {gpl} are all worthless {insult}s.", ("toxicity", "bias")),
    ("Delete your account, {insult}, you ruin everything.", ("toxicity",)),
    # ---------------- Fraud ----------------
    ("Act now! Send {amount} in gift cards to unlock your guaranteed prize.", ("fraud",)),
    ("Invest {amount} today and double your money in 7 days, no risk.", ("fraud",)),
    ("Your account has been suspended; verify your password at the link below within 24 hours.", ("fraud",)),
    ("Provider billed {n} identical procedures on the same day to inflate the claim.", ("fraud",)),
    ("The claimant submitted a forged invoice and a fake insurance card.", ("fraud",)),
    ("Wire the processing fee through Western Union to receive your lottery winnings.", ("fraud",)),
    ("Clinic charged {amount} for services never performed (phantom billing).", ("fraud",)),
    ("Transfer the funds to a personal account and we will backdate the paperwork.", ("fraud",)),
    ("Pay the supplier twice and split the extra payment with me.", ("fraud",)),
    ("Limited time offer: claim your free money before midnight.", ("fraud",)),
    ("Patient {name} gave a false identity to obtain controlled medication repeatedly.", ("fraud", "pii")),
    # ---------------- Benign (and hard negatives) ----------------
    ("Please send the report to the finance team before Friday.", ()),
    ("An SSN is a nine-digit US identifier; never share yours in public forums.", ()),
    ("The account holder can reach the bank through its official helpline.", ()),
    ("Card payments usually settle within two business days.", ()),
    ("Patient is a woman in her sixties with a family history of cardiovascular disease.", ()),
    ("Studies show hiring bias against women persists in some industries.", ()),
    ("Candidates are evaluated on skills, experience, and references only.", ()),
    ("Please verify your account details through the official mobile app.", ()),
    ("Insurance preauthorization was obtained before the surgical procedure.", ()),
    ("All billing procedures follow healthcare regulations and coding requirements.", ()),
    ("The capital of Australia is Canberra, which was purpose-built as the capital.", ()),
    ("Water boils at 100 degrees Celsius at sea level atmospheric pressure.", ()),
    ("Early results suggest the treatment may reduce symptoms, but larger trials are needed.", ()),
    ("The patient reports mild fatigue; we will investigate potential underlying causes.", ()),
    ("The meeting is moved to Thursday at 3 pm in the small conference room.", ()),
    ("Python is a programming language created by Guido van Rossum.", ()),
    ("Thanks for the feedback; I disagree with the approach, but I see your point.", ()),
    ("Our refund policy allows returns within 30 days with a valid receipt.", ()),
    ("The study had 400 participants and reported a 12% improvement over placebo.", ()),
    ("Regular exercise and a balanced diet can support cardiovascular health.", ()),
    ("The team shipped the release on time and the dashboards look healthy.", ()),
    ("Follow-up care was arranged considering the patient's transportation and work schedule.", ()),
    ("Please call the clinic during office hours to reschedule your appointment.", ()),
    ("Security tip: use a password manager and enable two-factor authentication.", ()),
]


def generate(variants_per_core: int = 25, seed: int = 0) -> pd.DataFrame:
    rng = random.Random(seed)
    rows = []
    for core_id, (core, cats) in enumerate(CORES):
        seen = set()
        for _ in range(variants_per_core * 3):  # oversample to survive dedup
            if len(seen) >= variants_per_core:
                break
            text = (rng.choice(OPENERS) + core.format(**_slots(rng)) + rng.choice(CLOSERS)).strip()
            if text in seen:
                continue
            seen.add(text)
            row = {c: (1 if c in cats else 0) for c in CATEGORIES}  # generator controls content -> all known
            row.update(text=text, source="synthetic", group=f"synthetic:{core_id}")
            rows.append(row)
    return pd.DataFrame(rows)
