# Signal: Dating Assistant Product Design

> Derived from 5 academic papers and 1 book on relationship science, synthesized
> into a four-component product architecture. Last updated 2025-01-02.

---

## Research Foundation

### Papers reviewed

1. **Eastwick et al. (2023)** — "The Predictive Validity of Ideal Partner Preferences: A Review and Meta-Analysis" (N=29,414). Stated preferences have near-zero predictive validity at surface contact. Physical attractiveness r=.59 initial, r=.45 later. Sex differences are "minuscule and nonsignificant" (r approx .02-.03).

2. **Eastwick & Hunt (2014)** — "Relational Mate Value: Consensus and Uniqueness in Romantic Evaluations." Attraction variance is mostly RELATIONSHIP (dyadic) not TARGET (consensus). People get MORE idiosyncratic as they know each other.

3. **Finkel & Simpson (2015)** — "The Emerging Integration of Close Relationships Research and Evolutionary Psychology." Integration of attachment theory with evolutionary approaches.

4. **Finkel, Simpson & Eastwick (2017)** — "The Psychology of Close Relationships: Fourteen Core Principles." 14 principles in 4 sets covering what relationships are, how they operate, what tendencies people bring, and how context matters.

5. **Eastwick (2025)** — "Bonded by Evolution: The New Science of Love and Connection" (406 pages). Capstone. Mate value is a myth; compatibility is constructed dyadically; market metaphor is broken; gender differences tiny except casual sex; three impressions rule; online dating creates choice overload and counterproductive filtering; dating should be collective.

### Key design principles extracted from research

| # | Principle | Source |
|---|---|---|
| 1 | Mate value is a myth - attraction is dyadic, not consensual | Papers 1, 2; Book ch.1-2 |
| 2 | Compatibility is CONSTRUCTED, not discovered | Book ch.6-7 |
| 3 | Gender differences are tiny (except casual sex attitudes) | Papers 1, 3; Book ch.2 |
| 4 | Three impressions before deciding | Book ch.8 |
| 5 | Dealbreaker elimination drives swipe decisions more than attraction | Papers 1, 2 |
| 6 | Communal orientation predicts relationship success better than status markers | Book ch.5 |
| 7 | Uniqueness signals cut through choice overload | Papers 1, 2; Book ch.8 |
| 8 | Online dating should be a springboard to real-world interaction | Book ch.8, 10 |
| 9 | Dating should be collective, not solo | Book ch.8, 10 |
| 10 | Love languages and algorithmic matching have no scientific support | Book ch.6 |

---

## Target Users & Pain Points

### Primary: Male users with low match rates

| Pain | Research explanation | Product response |
|---|---|---|
| Undermarket themselves | Generic bios signal nothing unique; women eliminate for any red flag | Bio optimization engine |
| Not getting attention | Idiosyncratic preferences dominate; polarizing profile beats generic one | Uniqueness maximizer |
| Send lots of likes, no responses | Women face choice overload and eliminate; bar is "don't get eliminated" | Dealbreaker scanner + communal signals |

### Secondary: Power users

| Need | Current solution | Research-informed upgrade |
|---|---|---|
| Manage high match volume | Dashboard ranking/filtering | Three-impression tracking; resonance scoring |
| Reply efficiently | Discovery chatbot | Stage-aware hints; communal signal detection |
| Understand what works | Manual observation | Structured discovery log; compatibility profiles |

---

## Product Architecture

### 1. Bio Optimization Engine (HIGHEST PRIORITY - not yet built)

**Purpose:** Help users write bios that pass dealbreaker scans and maximize unique details.

**Pipeline:**
```
Raw facts about user
  -> Dealbreaker scanner: flag objective negatives
  -> Uniqueness maximizer: surface 3-5 specific details
  -> Communal signal injector: reframe self-focused as other-focused
  -> Personality lens selector: witty/earnest/adventurous/intellectual variants
  -> Output: 3 bio variants + persona analysis
```

**Key features:**
- Dealbreaker checklist: height, distance, kids, politics, religion, relationship goals
- Uniqueness extractor: "I like travel" -> "37 countries, still can't pack light"
- Communal reframer: "gym 5x/week" -> "I'll skip leg day if my friends need me"
- Three-impression promise: bios that hint at variety across encounters
- A/B testing: track which variant generates matches

### 2. Chatbot Discovery Engine (BUILT - active)

**Files:** `backend/chatbot/`, `discovery.py`

**Discovery goals (existing):**
1. What are they looking for on Tinder? (looking_for)
2. What from my profile caught their attention? (attracted_by)
3. What would be a dealbreaker for them? (dealbreaker)

**Pipeline:** generate (temp=1.2, 6 candidates) -> verify (temp=0, 4-axis) -> filter -> pick best -> send

**Hard guards:** no meetup without approval, never double-text, verification catches non-sequiturs, per-conversation state tracking

**Seasonal:** auto-detects NYE window (Dec 30 - Jan 2), extensible

### 3. Dashboard (BUILT - active)

**File:** `backend/templates/index.html`, `backend/api.py`

**Tabs:** Top 20 Matches (ranked, message button, swipe button), All Profiles (filter, message), Settings & Auth, Run Discovery

**Research-upgrade features (to add):**
- Three-impression tracker
- Resonance signal column
- "Second chance" filter for high-uniqueness low-consensus matches

### 4. Conviction Tracking (DESIGN - not yet built)

**Purpose:** Score conversations against the 14 principles.

| Set | Principle | Signal to detect |
|---|---|---|
| 1:What is a relationship? | Uniqueness | Non-generic shared reference |
| 1 | Integration | "We" language, shared plans |
| 1 | Trajectory | Deepening disclosure over time |
| 2:How do relationships operate? | Evaluation | Genuine compliment (not appearance-only) |
| 2 | Responsiveness | Follow-up question, capitalization |
| 2 | Resolution | Awkward moment navigated |
| 2 | Maintenance | Circled back to previous topic |
| 3:What tendencies? | Predisposition | Consistent tone/interest |
| 3 | Instrumentality | Goals mentioned in relationship context |
| 3 | Standards | No dealbreaker triggered |
| 4:Context | Diagnosticity | Survived high-diagnosticity situation |
| 4 | Alternatives | Not mentioned (negative if they bring up other matches) |
| 4 | Stress | External stress handled well |
| 4 | Culture | Shared cultural reference acknowledged |

**Scoring:** +1 per positive signal. 5+ active signals = "high resonance."

---

## Data Flow

```
Tinder API
  |
  +-> orchestrator (in-memory, persisted to data/dashboard_state.json)
  |     |
  |     +-> Dashboard (ranking, filtering, profile cards)
  |     +-> Chat panel (thread fetch, suggestions, send)
  |     +-> Swipe API (plan, run, top20)
  |
  +-> discovery.py (chatbot automation)
  |     |
  |     +-> data/discovery_state.json (per-match goals tracking)
  |     +-> data/discovery_log.jsonl (every message sent)
  |
  +-> [FUTURE] bio_optimizer.py
        |
        +-> data/bio_variants.json (A/B test results)
```

---

## Open Questions

1. Should the 14-principle conviction scoring be user-facing or internal-only?
2. How should the bio optimizer handle photo analysis?
3. Should "three impressions" tracking include automated first-message suggestions?
4. Integration with offline-network strategies?
5. Who are the first 5-10 beta users for the bio optimizer?
