 I Built an AI Dating Assistant Because Swiping is Statistically Inefficient

 A dating app newbie's journey from "What's a sapiosexual?" to clustering 1,158 profiles with machine learning

*Reading time: 10 min | Tags: Data Science, Python, Machine Learning, Dating Apps, API Reverse Engineering*

---

**Confession time:** Before August 2026, I had never used a dating app in my life. Not Tinder. Not Hinge. Not Bumble. Nothing.

I know, I know. In the year of our Lord 2026, that's basically admitting I've been living under a rock. But between grad school, career building, and a general skepticism that love could be found between a gym selfie and a bio that just says "6'2 if that matters," I'd simply... opted out.

Then curiosity got the better of me.

"How bad could it be?" I thought, downloading Tinder with the naive enthusiasm of someone who had clearly never encountered a man holding a sedated tiger in his profile photos.

**Reader, it was a lot.**

Within the first week, I learned vocabulary I didn't know I needed:
- **Sapiosexual** (attracted to intelligence—finally, a label for my weakness for people who read)
- **ENM** (Ethical Non-Monogamy—not a typo, not a band name)
- **Situationship** (apparently "we're just vibing" is now a relationship status)

I also discovered that approximately 73% of men on dating apps have been to Machu Picchu, and they ALL have a photo to prove it.

But here's the thing about me: when I encounter chaos, I don't run. I **systematize**.

I'm a data scientist. And after two weeks of mindless swiping (got the initial numbers of profiles who sent likes from 1000+ down to about 600 but now the numbers are back up hitting 1200+ again), overwhelmed by options and confused by terminology, I had an "Aha" moment: 
The filtering and matching algos in these dating apps just purely --

SUCK!

Not even a simple distance filter is working. People who sent like are thousands of miles away even from different countries while my distance filter was set to 50 miles. And I was able to set my location to San Fransisco just to peak at the cute guys over there (absolutely a smart move lol). So I did what any reasonable (read: slightly unhinged) person would do: I built an AI-powered dating assistant that extracts, analyzes, and ranks over 1,100 dating profiles using clustering algorithms and custom scoring models.

*Yes, I automated my love life six weeks into using dating apps. No, I'm not sorry. Yes, I'm aware this is peak "AI engineer who just discovered feelings" behavior.*

You see, I build AI agents for a living. So when faced with the chaos of modern dating, my brain didn't think "maybe just be patient." It thought: **"This is a data visibility problem begging for some ML and better tooling."**

So I built two things:
1. A **data science pipeline** to extract, analyze, and rank 1,100+ dating profiles
2. An **AI agent skill** to automate the tedious API reverse engineering process

One solved my immediate problem. The other made the process reusable for any app. That's the agentic mindset.

---

 The Problem: Dating Apps Are Broken (And I Had No Idea)

As a complete newcomer to dating apps, I had no baseline. No "back in my day, Tinder was different" nostalgia. Just pure, unfiltered exposure to the modern dating hellscape—I mean, *landscape*.

And let me tell you, the learning curve was STEEP.

**Things I Actually Googled in My First Two Weeks:**
- "What does ENM mean on dating profile"
- "Is sapiosexual a real thing" (It is. And honestly? Same.)
- "Why do all guys hold fish in photos"
- "What is breadcrumbing vs benching"
- "Situationship meaning"
- "Why does everyone's bio just say 'fluent in sarcasm'"

I felt like an anthropologist discovering a new civilization. A civilization where everyone has been to Machu Picchu, owns a golden retriever named Luna, and is "just here to see what happens."

But beyond the vocabulary lessons, I noticed something troubling.

Here's the dirty secret dating apps don't want you to know: **they're not optimized for you to find love**. They're optimized for engagement. The longer you swipe, the more likely you are to pay for premium features, works the same on any other apps that want to keep your attention.

As a newbie drowning in options (seriously, where did all these people COME from? Since when did I beconme so popupar ??), I wanted to answer a simple question: *What if I could see ALL my potential matches at once, ranked by compatibility, with red flags highlighted automatically?*

My AI engineer brain activated. This wasn't just a dating problem. This was an **agentic AI problem**—exactly the kind of thing I build for a living. I needed an autonomous system that could:
1. **Perceive** - Extract data from dating apps
2. **Analyze** - Apply ML to find patterns  
3. **Recommend** - Surface the best matches with explanations

In other words: I needed to build a **Dating Agent**.

Challenge accepted.

---

 Step 1: Intercepting the Data (Yes, It's Legal If It's Your Own)

The first challenge was getting the data. Dating apps don't exactly offer a "Download All Your Admirers" button. But here's the thing—when you use an app, your phone is just making HTTP requests to their servers. And those requests? They can be intercepted.

 Enter: mitmproxy

I set up **mitmproxy**, an open-source HTTPS proxy that sits between my iPhone and the internet. Think of it as a polite eavesdropper that records every conversation between your phone and Tinder's servers.

```
iPhone → mitmproxy (on my Mac) → Tinder API → Back to me with ALL the data
```

The setup was surprisingly straightforward:
1. Run `mitmweb` on my laptop
2. Point my iPhone's WiFi proxy to my laptop's IP
3. Install mitmproxy's SSL certificate on my phone
4. Open Tinder and watch the data flow

What I discovered was *chef's kiss*. Tinder's API returns **way more data** than they show you in the app:

- Full bio text
- All photos (not just the first 3)
- **Height** (even if they don't display it!)
- Smoking/drinking habits
- Education and job details
- Verification status
- And crucially: **everyone who has already liked you**

That last one? That's the $30/month "Gold" feature. I got it for free. *Oops.*

---

 Step 2: Building the Data Pipeline

With access to the raw API, I built a Python pipeline to fetch and store profiles:

```python
def fetch_all_likes(max_pages=100):
    """Fetch everyone who liked you with pagination."""
    all_likes = []
    page_token = None
    
    while page < max_pages:
        result = fetch_endpoint(f"/v2/fast-match?page_token={page_token}")
        all_likes.extend(result['data']['results'])
        page_token = result['data']['next_page_token']
        
         Rate limiting to avoid detection
        time.sleep(2.0)
    
    return all_likes
```

**The haul:** 1,089 Tinder likes + 26 Hinge profiles + 45 recommendations = **1,158 total profiles** to analyze.

But raw data is useless without structure. I extracted these features for each profile:

| Feature | Type | Source |
|---------|------|--------|
| Age | Numeric | Calculated from birth_date |
| Distance | Numeric | API field (in miles, converted to km) |
| Height | Numeric | Hidden in `selected_descriptors` |
| Bio Length | Numeric | len(bio) |
| Photo Count | Numeric | len(photos) |
| Verified | Boolean | Badge check |
| Smokes | Categorical | Descriptor parsing |
| Drinks | Categorical | Descriptor parsing |
| Has Job | Boolean | jobs array presence |
| Education | Boolean | schools array presence |

---

 Step 3: The Ranking Algorithm (Finding "The One" with Math)

Here's where data science gets romantic. I built a **weighted scoring algorithm** to rank profiles by compatibility:

```python
def calculate_profile_score(profile, config):
    score = 50   Base score
    
     Positive signals
    if profile.match_status == "mutual":
        score += 25   Already showed interest!
    if profile.verified:
        score += 15   Real person confirmed
    if profile.age in preferred_range:
        score += 10
    if profile.smokes == "no":
        score += 10   Personal preference
    if len(profile.bio) > 100:
        score += 8    Effort indicator
    
     Penalties
    score -= profile.distance_km * 0.5   Closer is better
    
    return score
```

**The philosophy:** Mutual matches and verified profiles get massive boosts because they represent *real mutual interest* and *authenticity*. Distance matters because let's be honest—no one wants a long-distance situationship.

 My Top 3 Matches (By the Numbers)

| Rank | Name | Score | Why |
|------|------|-------|-----|
| 1 | Billy S. | 127.0 | Mutual match + Verified + Complete profile |
| 2 | Eric | 125.2 | Mutual match + Verified |
| 3 | John | 125.0 | Mutual match + Verified |

The algorithm surfaced profiles I had *completely missed* during manual swiping. Turns out, human attention is the bottleneck—not the algorithm.

---

 Step 4: K-Means Clustering (What Dating Profiles Reveal About Society)

Now for the fun part. I wanted to know: **Are there distinct "types" of people on dating apps?**

To find out, I applied **K-Means clustering**—an unsupervised machine learning algorithm that groups similar data points together.

 The Math Behind K-Means (in case you don't know)

K-Means works by:
1. Randomly placing K "centroids" in the feature space
2. Assigning each data point to its nearest centroid
3. Moving centroids to the mean of their assigned points
4. Repeating until convergence

The **elbow method** helped me find the optimal K:

```python
inertias = []
for k in range(2, 10):
    kmeans = KMeans(n_clusters=k, random_state=42)
    kmeans.fit(X_scaled)
    inertias.append(kmeans.inertia_)
```

The "elbow" appeared at **K=5**, suggesting five distinct profile archetypes.

 Dimensionality Reduction with PCA

With 10 features, visualizing clusters is tricky. **Principal Component Analysis (PCA)** came to the rescue, reducing dimensions while preserving variance:

```python
from sklearn.decomposition import PCA

pca = PCA(n_components=2)
X_pca = pca.fit_transform(X_scaled)
```

PCA finds the axes of maximum variance in your data—essentially asking, "What directions capture the most information?" The first two principal components captured enough variance to reveal clear cluster separation.

---

 Plot Twist: The Data Revealed MY Type

Here's something I didn't expect: by analyzing who I actually matched with, the algorithm revealed preferences I didn't even know I had.

Remember, I'm a dating app newbie. I had no idea what my "type" was. I'd never articulated it. But data doesn't lie.

 The Numbers Don't Lie

Out of **1,089 people** who liked me, I swiped right on exactly **18**.

That's a **1.6% acceptance rate**. Apparently, I'm picky. Who knew?

But here's where it gets interesting. When I compared my 18 matches against the general pool:

| Metric | My Matches | General Pool | Difference |
|--------|-----------|--------------|------------|
| **Has Education Listed** | 83.3% | 52.0% | **+31.3%** |
| **Verified Profile** | 77.8% | 68.0% | +9.8% |
| **Average Bio Length** | 185 chars | 145 chars | +40 chars |
| **Average Height** | 184.4 cm | N/A | (6'0.5") |
| **Average Age** | 39.9 | 42.1 | -2.2 years |

 My Revealed Preferences (That I Didn't Know I Had)

**1. Education Matters... A Lot**

83% of my matches list their education, compared to only 52% in the general pool. I'm 31% more likely to swipe right on someone with education listed.

Remember when I googled "is sapiosexual a real thing"? Turns out, I might be one. The data confirmed it before I did.

**2. Verification = Trust**

As a complete newbie to dating apps, I apparently developed an instinctive suspicion of unverified profiles. 78% of my matches are verified versus 68% in the general pool.

My subconscious was doing fraud detection before I even realized it.

**3. Effort is Attractive**

My matches write 40 more characters in their bios on average. 100% of them have either a job, education, or substantial bio listed.

I'm not swiping on "just ask" profiles. I reward effort.

**4. The Height Thing**

Average height of my matches: **184.4 cm (6'0.5")**. I didn't set out to filter by height, but apparently my thumb had preferences my brain hadn't registered.

**5. Age Sweet Spot: Late 30s to Early 40s**

Most common ages among my matches: 40 (5 people), 41 (3 people), 37 (3 people). The full range was 35-55, but the cluster is clear.

 The Jobs of My Matches (Yes, I Looked)

- I.T. Manager
- Engineer  
- VP
- Project Manager
- Paralegal
- Business Owner (x2)
- Specialist
- "Professional Cuddler" (I have questions)

Spot the pattern? Professionals. People with careers. Stability signals.

 What This Means

```
1,089 people liked me
        |
        v
I saw ~200-300 in my feed
        |
        v
I swiped right on 18 (1.6%)
        |
        v
Those 18 share:
  - Verified badge (trust)
  - Education listed (intelligence)
  - Substantive bio (effort)
  - Professional job (stability)
  - Taller than average (apparently)
```

I went into dating apps with zero preconceptions about my "type." Six weeks and one machine learning project later, I can tell you exactly what it is:

**Educated, verified, tall professionals who write more than "just ask."**

The algorithm knew me better than I knew myself. That's either beautiful or terrifying. I'm choosing to call it efficient.

---

 The Five Archetypes of Dating App Users

After clustering 1,158 profiles, five distinct groups emerged:

  Cluster 0: The Mature & Verified (294 profiles)
- **Average age:** 44
- **Verified:** 100%
- **Bio length:** 77 characters

*The executive summary crowd.* These folks are verified, established, and don't have time for lengthy bios. They know what they want, and they want it efficiently.

  Cluster 1: The Unverified Casual (285 profiles)
- **Average age:** 40
- **Verified:** 0%
- **Bio length:** 90 characters

*The mystery boxes.* No verification, minimal effort. Could be real, could be a catfish, could be your neighbor's burner account. Swipe at your own risk.

  Cluster 2: The Young & Verified (223 profiles)
- **Average age:** 35
- **Verified:** 100%
- **Bio length:** 100 characters

*The sweet spot.* Young enough to have energy, verified enough to be trusted. These are your high-probability matches if you're looking for someone who takes dating seriously but isn't jaded yet.

  Cluster 3: The Moderate Effort (180 profiles)
- **Average age:** 39
- **Verified:** 90%
- **Bio length:** 166 characters

*The try-hards (affectionate).* They wrote more than two sentences! They probably also respond to messages within 24 hours. Wife/husband material.

  Cluster 4: The Detailed Profiles (176 profiles)
- **Average age:** 43
- **Verified:** 85%
- **Bio length:** 418 characters

*The novelists.* These people wrote entire paragraphs about their hiking adventures and coffee preferences. Either they're incredibly thoughtful or incredibly long-winded. Only one way to find out.

---

 The Insights (And They're Spicy)

 1. Verification is the Great Divider
The most significant split in the data was **verified vs. unverified**. Cluster 1 (the unverified group) formed its own distinct island in the PCA visualization. Verification isn't just a badge—it's a signal of investment.

 2. Bio Length Correlates with Age (Sort Of)
Older users wrote longer bios on average. Whether this reflects wisdom, loneliness, or just having more life experiences to share is left as an exercise for the reader.

 3. The "Complete Profile" Premium
Profiles with height, job, education, AND a bio scored significantly higher in my ranking algorithm. Completeness signals effort, and effort signals genuine interest in finding a match.

 4. Distance Matters More Than You Think
After applying distance penalties, my top matches were all within 35 km. Long-distance connections existed in the data, but the algorithm correctly deprioritized them. Love may know no bounds, but my calendar certainly does.

---

 The Tech Stack

For the fellow nerds, here's what powered this project:

| Component | Technology |
|-----------|------------|
| API Interception | mitmproxy |
| Backend | Flask + Python |
| Data Processing | Pandas, NumPy |
| ML/Clustering | scikit-learn (KMeans, PCA) |
| Visualization | Matplotlib |
| Feature Scaling | StandardScaler |
| Storage | SQLite + JSON |

---

 Bonus: I Built an Actual AI Agent (For Real This Time)

Here's where my AI engineer brain couldn't resist going further.

The data pipeline I built worked great, but the *process* of reverse engineering the APIs was tedious. Lots of manual steps: setting up proxies, installing certificates, parsing traffic, figuring out authentication patterns, generating Python code...

So I did what I do professionally: I built an **agentic skill** to automate the boring parts.

 Introducing: `api-reverser`

I created a reusable AI skill that encapsulates everything I learned about mobile API reverse engineering:

```
activate_skill("api-reverser")

You: Help me intercept the Bumble API

Agent: Let's set up mitmproxy to capture Bumble traffic.
       
       Step 1: Start the proxy
       > mitmweb
       
       Step 2: Get your Mac's IP
       > ipconfig getifaddr en0
       
       Step 3: Configure iPhone proxy...
       [continues with full guided workflow]
```

 What Makes It "Agentic"?

Unlike a static tutorial, this skill:

1. **Perceives** - Analyzes mitmproxy flow dumps to identify API patterns
2. **Reasons** - Recognizes authentication schemes, pagination patterns, rate limiting
3. **Acts** - Generates working Python fetcher code from captured traffic
4. **Guides** - Walks through the complete workflow, troubleshoots errors

 The Skill Covers:

| Capability | What It Does |
|------------|-------------|
| **Proxy Setup** | mitmproxy installation, configuration, flow capture |
| **Phone Config** | iPhone/Android proxy settings, finding local IP |
| **SSL Certificates** | The *critical* trust settings step everyone forgets |
| **Flow Analysis** | Python code to parse `.mitm` files, filter by host |
| **Pattern Recognition** | Detect pagination, auth headers, rate limits |
| **Code Generation** | Output working fetcher scripts from captured traffic |
| **Troubleshooting** | Debug 401s, 403s, cert errors, empty responses |

 Why This Matters

The dating app project was a one-off analysis. But the **skill** I built is reusable infrastructure. Next time I want to reverse engineer an API—whether it's a fitness app, a food delivery service, or another dating platform—I have an AI agent that knows exactly how to help.

*That's* what agentic AI is about: not just solving one problem, but building tools that make entire categories of problems easier.

The skill is open-source in the same repo. Because sharing is caring, and also because I want other data nerds to stop manually copy-pasting curl commands.

---

 Ethical Considerations (Because I'm Not a Monster)

Before you @ me, let me address the elephant in the room: **Is this ethical?**

My stance:
1. **I only accessed my own data.** I didn't scrape other people's profiles without consent—I extracted data that was already being sent to *my* device.
2. **No automation of interactions.** I didn't build a bot to auto-swipe or send messages. The human is still in the loop for actual connections.
3. **Personal use only.** This isn't a commercial product. It's a personal tool for making sense of an overwhelming dating landscape.

That said, this project highlights how much data dating apps collect—and how little control users have over it. Food for thought.

---

 What I Learned (Besides What "Sapiosexual" Means)

1. **Dating apps are just recommendation systems.** And like all recommendation systems, they can be understood, analyzed, and optimized. Once I saw them through this lens, the overwhelm disappeared.

2. **Solve the problem, then build the tool.** I could have stopped at the data pipeline. But by packaging my API reverse engineering knowledge into a reusable AI skill, I turned a one-off project into infrastructure. Next time I want to analyze any app's API, I have an agent that knows exactly how to help.

3. **APIs reveal more than UIs.** Dating apps show you a curated subset of data. The actual API returns height, verification status, lifestyle choices, and more. Information asymmetry is real.

4. **Clustering turns chaos into clarity.** 1,158 profiles felt impossible to navigate. 5 archetypes? Suddenly manageable. Sometimes you don't need to understand every data point—you need to understand the *structure*.

5. **Being a newbie is a superpower.** I had no preconceptions about how dating apps "should" work. That fresh perspective let me question everything and build something that made sense to ME.

6. **Automation has limits.** The algorithm can rank and filter, but chemistry still requires a human touch. AI got me to the conversation; the rest is up to me.

---

 The Results

After running my AI dating assistant for six weeks:
- **Time spent swiping:** Down 80%
- **Self-awareness:** Discovered I'm apparently a sapiosexual who values verification and effort
- **Acceptance rate:** 1.6% - turns out I'm selective, not desperate
- **Quality of matches:** Now I understand WHY I like who I like
- **Conversations started:** Up 3x (because I'm messaging the *right* people)
- **New vocabulary acquired:** ENM, situationship, breadcrumbing, and 47 other terms
- **Dates scheduled:** A lady doesn't kiss and tell... but the data looks promising

---

 Try It Yourself

The full codebase is open-source on GitHub:

 **[github.com/Amelieli/dating-assistant](https://github.com/Amelieli/dating-assistant)**

Requirements:
- Python 3.11+
- mitmproxy
- scikit-learn, matplotlib, flask
- A Tinder/Hinge account (and a sense of humor)

---

 Final Thoughts: From Newbie to... Still a Newbie, But With Data

Two months ago, I didn't know what a "situationship" was. I had never swiped right on anyone. The phrase "he's giving love bomber energy" would have made zero sense to me.

Now? I've analyzed 1,158 profiles, identified 5 distinct dating archetypes, and built an AI agent that ranks potential matches using machine learning.

Did I go overboard? Absolutely. 

Do I regret it? Not even a little.

Here's the thing about being a newbie: you're allowed to do things differently. I didn't know the "normal" way to use dating apps, so I invented my own way. And it turns out, applying agentic AI principles to dating works surprisingly well.

By building this system, I didn't just find better matches. I found **clarity**. I went from overwhelmed to informed. From drowning in options to understanding the landscape. From "what does sapiosexual even MEAN" to... okay, I still think that's a bit pretentious, but at least now I know.

Is it romantic? Maybe not in the traditional sense. But you know what's also not romantic? Spending 90 minutes a day swiping through profiles of people holding sedated tigers while your thumb develops RSI.

I'll take the algorithm, thanks.

Besides—someone's gotta be the person who builds AI agents for a living AND uses one to find love. Might as well be me.

---

*If you enjoyed this article, give it a clap (or 50). And if you've built something equally unhinged with AI, I'd love to hear about it in the comments.*

---

**About the Author**

Amelie is an AI engineer who specializes in building agentic solutions—autonomous AI systems that can perceive, reason, and act. By day, she architects AI agents for enterprise applications. By night, apparently, she builds them for her dating life and then open-sources the tooling. She started using dating apps in August 2026 and immediately decided that swiping was an inefficient use of her time. She regrets nothing, and now has a reusable AI skill for reverse engineering any mobile app API.

**Connect with me:**
- GitHub: [@Amelieli](https://github.com/Amelieli)
- The Dating Agent repo: [github.com/Amelieli/dating-assistant](https://github.com/Amelieli/dating-assistant)

---

*Disclaimer: This project is for educational and entertainment purposes. I only accessed my own data sent to my own device. Please respect platform Terms of Service and other users' privacy. Build responsibly. Don't be creepy. And maybe actually message your matches instead of just analyzing them.*
