"""Bio Optimization Engine — dealbreaker scanner + uniqueness maximizer.

Built on the research foundation that:
- Dealbreaker elimination drives swipe decisions more than attraction (Papers 1,2)
- Uniqueness signals cut through choice overload (Book ch.8)
- Communal orientation predicts relationship success better than status markers (Book ch.5)
- A polarizing profile beats a generic one (Paper 2)

Pipeline:
    1. Interview: extract raw facts from the user
    2. Scan: flag objective dealbreakers
    3. Extract: find unique, specific details
    4. Inject: reframe self-focused statements as other-focused
    5. Generate: produce bio variants in multiple personality lenses
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import requests

API_URL = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-chat"
TIMEOUT = 60

# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class RawProfile:
    """Facts about the user, extracted from interview or profile."""
    name: str = ""
    age: int = 0
    height: str = ""           # e.g. "5'11\""
    location: str = ""
    job: str = ""
    education: str = ""
    kids: str = ""             # "none" / "have kids" / "want kids" / "open"
    politics: str = ""
    religion: str = ""
    relationship_goal: str = ""  # "long-term" / "short-term" / "figuring out"
    hobbies: List[str] = field(default_factory=list)
    passions: List[str] = field(default_factory=list)
    travel: str = ""
    pets: str = ""
    fun_fact: str = ""
    free_text: str = ""        # anything else they want to mention


@dataclass
class DealbreakerReport:
    warnings: List[str] = field(default_factory=list)
    neutral: List[str] = field(default_factory=list)
    strengths: List[str] = field(default_factory=list)


@dataclass
class UniqueDetail:
    fact: str                  # the specific detail
    generic_version: str       # what most people say instead
    hook_strength: str         # "weak" / "medium" / "strong"


@dataclass
class BioVariant:
    lens: str                  # "witty" / "earnest" / "adventurous" / "intellectual"
    text: str
    target_persona: str        # who this bio appeals to
    uniqueness_score: int      # 1-10, how many unique details survived


@dataclass
class BioReport:
    dealbreakers: DealbreakerReport
    unique_details: List[UniqueDetail]
    variants: List[BioVariant]
    communal_score: int        # 1-10, how much communal signaling


# ---------------------------------------------------------------------------
# Interview: turning raw facts into structured data
# ---------------------------------------------------------------------------

INTERVIEW_PROMPT = """You are a dating profile analyst. Extract structured facts from this person's self-description.

Return JSON only:
{
  "name": "",
  "age": 0,
  "height": "",
  "location": "",
  "job": "",
  "education": "",
  "kids": "none / have kids / want kids / open",
  "politics": "",
  "religion": "",
  "relationship_goal": "long-term / short-term / figuring out",
  "hobbies": [],
  "passions": [],
  "travel": "",
  "pets": "",
  "fun_fact": "",
  "free_text": ""
}

Only fill in what is explicitly stated. Leave unknown fields blank."""


def interview(raw_text: str, api_key: Optional[str] = None) -> RawProfile:
    """Extract structured profile data from free-text self-description."""
    key = api_key or os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise RuntimeError("DEEPSEEK_API_KEY is not set")

    resp = requests.post(
        API_URL,
        json={
            "model": MODEL,
            "messages": [
                {"role": "system", "content": INTERVIEW_PROMPT},
                {"role": "user", "content": raw_text},
            ],
            "temperature": 0.0,
            "max_tokens": 500,
        },
        headers={"Authorization": f"Bearer {key}"},
        timeout=TIMEOUT,
    )
    data = resp.json()
    raw = data["choices"][0]["message"]["content"]
    start = raw.find("{")
    end = raw.rfind("}") + 1
    parsed = json.loads(raw[start:end]) if start >= 0 else {}

    return RawProfile(
        name=parsed.get("name", ""),
        age=parsed.get("age", 0),
        height=parsed.get("height", ""),
        location=parsed.get("location", ""),
        job=parsed.get("job", ""),
        education=parsed.get("education", ""),
        kids=parsed.get("kids", ""),
        politics=parsed.get("politics", ""),
        religion=parsed.get("religion", ""),
        relationship_goal=parsed.get("relationship_goal", ""),
        hobbies=parsed.get("hobbies") or [],
        passions=parsed.get("passions") or [],
        travel=parsed.get("travel", ""),
        pets=parsed.get("pets", ""),
        fun_fact=parsed.get("fun_fact", ""),
        free_text=parsed.get("free_text", ""),
    )


# ---------------------------------------------------------------------------
# Dealbreaker scanner
# ---------------------------------------------------------------------------

DEALBREAKER_PROMPT = """You are a dating profile analyst. Given these facts about a person, identify:

1. WARNINGS: things that will cause a significant portion of potential matches to swipe left. Be honest. Examples: very short height for a man, strong political stance in a purple area, mentions "not sure what I'm looking for" (reads as wasting time), lists no hobbies (reads as boring).

2. NEUTRAL: facts that are fine but don't differentiate. Most profiles have these.

3. STRENGTHS: facts that are genuinely appealing and differentiate this person from average profiles.

Return JSON only:
{
  "warnings": ["list of warning strings"],
  "neutral": ["list of neutral strings"],
  "strengths": ["list of strength strings"]
}

Be specific. "Tall" is not a strength without context. "6'2\" and actually mentions it naturally" is.
Do not sugarcoat. The goal is to help this person, not flatter them."""


def scan_dealbreakers(profile: RawProfile, api_key: Optional[str] = None) -> DealbreakerReport:
    """Scan a profile for objective dealbreakers and strengths."""
    key = api_key or os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise RuntimeError("DEEPSEEK_API_KEY is not set")

    facts = "\n".join(
        f"{k}: {v}" for k, v in [
            ("age", profile.age or "unknown"),
            ("height", profile.height or "unknown"),
            ("location", profile.location or "unknown"),
            ("job", profile.job or "unknown"),
            ("education", profile.education or "unknown"),
            ("kids stance", profile.kids or "unknown"),
            ("politics", profile.politics or "unknown"),
            ("religion", profile.religion or "unknown"),
            ("relationship goal", profile.relationship_goal or "unknown"),
            ("hobbies", ", ".join(profile.hobbies) if profile.hobbies else "none listed"),
            ("passions", ", ".join(profile.passions) if profile.passions else "none listed"),
            ("travel", profile.travel or "unknown"),
            ("pets", profile.pets or "unknown"),
            ("fun fact", profile.fun_fact or "unknown"),
            ("anything else", profile.free_text or "none"),
        ] if v and v != "unknown"
    )

    resp = requests.post(
        API_URL,
        json={
            "model": MODEL,
            "messages": [
                {"role": "system", "content": DEALBREAKER_PROMPT},
                {"role": "user", "content": facts},
            ],
            "temperature": 0.0,
            "max_tokens": 500,
        },
        headers={"Authorization": f"Bearer {key}"},
        timeout=TIMEOUT,
    )
    data = resp.json()
    raw = data["choices"][0]["message"]["content"]
    start = raw.find("{")
    end = raw.rfind("}") + 1
    parsed = json.loads(raw[start:end]) if start >= 0 else {}

    return DealbreakerReport(
        warnings=parsed.get("warnings", []),
        neutral=parsed.get("neutral", []),
        strengths=parsed.get("strengths", []),
    )


# ---------------------------------------------------------------------------
# Uniqueness extractor
# ---------------------------------------------------------------------------


def extract_unique_details(profile: RawProfile) -> List[UniqueDetail]:
    """Extract unique, specific details from a profile.

    This is rule-based (not LLM) because the rules are mechanical:
    - Generic hobby words -> flag for replacement
    - Numbers, names, specific places -> automatically unique
    """
    generic_map = {
        "travel": "I like to travel",
        "food": "I'm a foodie",
        "music": "I love music",
        "movies": "I like movies",
        "hiking": "I enjoy hiking",
        "gym": "I work out",
        "fitness": "I'm into fitness",
        "reading": "I like to read",
        "coffee": "I love coffee",
        "wine": "I like wine",
        "beer": "I like craft beer",
        "dogs": "I love dogs",
        "cats": "I love cats",
        "cooking": "I like cooking",
        "yoga": "I do yoga",
        "running": "I run",
        "beach": "I love the beach",
        "netflix": "I watch Netflix",
        "adventure": "I love adventure",
        "friends": "I like hanging with friends",
        "family": "Family is important to me",
    }

    details = []
    for hobby in profile.hobbies:
        key = hobby.lower().strip()
        if key in generic_map:
            details.append(UniqueDetail(
                fact=hobby,
                generic_version=generic_map[key],
                hook_strength="weak",
            ))
        else:
            details.append(UniqueDetail(
                fact=hobby,
                generic_version="",
                hook_strength="medium",
            ))

    # Named pets, specific foods, specific places are automatically strong
    for field in [profile.pets, profile.travel, profile.fun_fact]:
        if not field:
            continue
        # "golden retriever named Gus" -> strong
        has_name = any(
            word and word[0].isupper() and word.lower() not in (
                "i", "a", "an", "the", "my", "we", "he", "she", "it", "they",
                "in", "on", "at", "to", "for", "with", "from", "of", "and",
                "am", "is", "are", "was", "were", "be", "been", "have", "has",
                "had", "do", "does", "did", "can", "could", "will", "would",
                "should", "may", "might", "shall", "not", "no", "nor", "so",
                "just", "like", "love", "really", "very", "much", "want",
                "looking", "something", "long", "term", "short", "mean",
            )
            for word in field.split()
        )
        # "a golden retriever named Gus" — specific animal breed
        specific_animal = any(
            animal in field.lower()
            for animal in ["golden retriever", "lab ", "labrador", "corgi",
                           "husky", "pug", "bulldog", "beagle", "dachshund",
                           "cat named", "rescue", "pit bull", "mastiff",
                           "shepherd", "terrier", "poodle", "spaniel"]
        )
        # "cook a mean risotto" — specific, uncommon food
        specific_food = any(
            food in field.lower()
            for food in ["risotto", "lasagna", "brisket", "taco", "curry",
                         "sourdough", "ramen", "pho", "steak", "burger",
                         "pie", "cake", "sushi", "pasta", "pizza", "paella",
                         "dumpling", "kimchi", "ceviche", "tiramisu"]
        )

        if has_name or specific_animal or specific_food:
            details.append(UniqueDetail(
                fact=field,
                generic_version="",
                hook_strength="strong",
            ))

    return details


# ---------------------------------------------------------------------------
# Bio generator
# ---------------------------------------------------------------------------

BIO_GENERATOR_PROMPT = """You are a dating profile writer who specializes in helping men get more matches.

Profile facts:
{profile_facts}

Dealbreaker report:
- Warnings: {warnings}
- Strengths: {strengths}

Unique details to highlight:
{unique_details}

Write a bio in the {lens} voice. Rules:
- 500 characters MAX. Shorter is better. Aim for 200-350 chars.
- Open with the single most interesting thing about this person.
- Include at least 2 of the unique details listed above.
- NO generic phrases: not "work hard play hard", not "looking for my partner in crime", not "fluent in sarcasm", not "just ask".
- Acknowledge and neutralize the warnings without dwelling on them.
- End with a hook that invites a response (a question or a playful challenge).
- The bio should appeal to: {target_persona}

Return the bio text only. No quotes, no commentary, no "Bio:" prefix."""


def _generate_bio_variant(
    profile: RawProfile,
    report: DealbreakerReport,
    unique_details: List[UniqueDetail],
    lens: str,
    target_persona: str,
    api_key: str,
) -> str:
    """Generate one bio variant in a specific personality lens."""
    facts = [
        f"Age: {profile.age}",
        f"Height: {profile.height}",
        f"Location: {profile.location}",
        f"Job: {profile.job}",
    ]
    if profile.education:
        facts.append(f"Education: {profile.education}")
    if profile.kids:
        facts.append(f"Kids: {profile.kids}")
    if profile.relationship_goal:
        facts.append(f"Looking for: {profile.relationship_goal}")

    unique_str = "\n".join(
        f"- {d.fact}" for d in unique_details if d.hook_strength in ("medium", "strong")
    ) or "(none)"

    prompt = BIO_GENERATOR_PROMPT.format(
        profile_facts="\n".join(facts),
        warnings=", ".join(report.warnings[:3]) if report.warnings else "none",
        strengths=", ".join(report.strengths) if report.strengths else "none",
        unique_details=unique_str,
        lens=lens,
        target_persona=target_persona,
    )

    resp = requests.post(
        API_URL,
        json={
            "model": MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.9,  # creative but not wild
            "max_tokens": 300,
        },
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=TIMEOUT,
    )
    data = resp.json()
    return data["choices"][0]["message"]["content"].strip()


def generate_bios(
    profile: RawProfile,
    api_key: Optional[str] = None,
) -> BioReport:
    """Full pipeline: scan, extract, generate variants."""
    key = api_key or os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise RuntimeError("DEEPSEEK_API_KEY is not set")

    # Step 1: Dealbreaker scan
    report = scan_dealbreakers(profile, key)

    # Step 2: Uniqueness extraction
    unique = extract_unique_details(profile)

    # Step 3: Generate variants
    lenses = [
        ("witty", "A woman with a sharp sense of humor who wants banter, not small talk"),
        ("earnest", "A woman who values authenticity and emotional intelligence over surface charm"),
        ("adventurous", "A woman who is curious, active, and wants a partner for real experiences"),
        ("intellectual", "A woman who reads, thinks deeply, and wants conversation that goes somewhere"),
    ]

    variants = []
    for lens, persona in lenses:
        text = _generate_bio_variant(profile, report, unique, lens, persona, key)
        uniq_score = sum(1 for d in unique if d.fact.lower() in text.lower())
        variants.append(BioVariant(
            lens=lens,
            text=text,
            target_persona=persona,
            uniqueness_score=uniq_score,
        ))

    # Step 4: Communal score (heuristic)
    communal_signals = 0
    all_text = " ".join(v.text.lower() for v in variants)
    for phrase in ["friend", "share", "together", "we", "us", "help", "care", "teach", "learn"]:
        if phrase in all_text:
            communal_signals += 1

    return BioReport(
        dealbreakers=report,
        unique_details=unique,
        variants=variants,
        communal_score=min(10, communal_signals),
    )
