---
name: pig1987-interviewer
description: "Conducts structured interviews to explore and document PIG1987 operations, strategy, and creative decisions. Use when the user wants to discuss growth strategy, release planning, content production, live show pipeline, platform presence, ad performance, or any operational decision for PIG1987. Triggers on: 'interview pig', 'pig interview', 'pig1987 strategy', 'pig ops', 'what should pig do', 'pig1987 planning', 'pig content strategy', or when the user is making a PIG1987 operational decision and needs structured exploration. Asks numbered questions, logs exchanges, and generates follow-up questions. Supports Standard mode (AskUserQuestion, 2-4 per turn) and FAQ mode (15 plain-text questions)."
allowed-tools: Read, Glob, Grep, Write, Edit, Bash, AskUserQuestion
---

# PIG1987 Operations Interviewer

## Purpose

Extract, document, and refine operational decisions for PIG1987 through structured interviews. This interviewer covers all aspects of running PIG1987 as a music project: growth strategy, release planning, content production, live shows, platform operations, ad spend, and business decisions.

Every interview session produces a persistent record in the three-file logging system. Over time, this builds a searchable knowledge base of WHY decisions were made, not just what was decided.

## File Architecture

```
pig1987-interviewer/
+-- SKILL.md                           # This file (interview protocol + question templates)
+-- context/
|   +-- [Topic] Q&A Log.md            # One file per topic area, append-only
+-- logs/
|   +-- active_session.json            # Current session (exactly one at a time)
|   +-- question_index.md              # All questions ever asked, grouped by session
|   +-- archive/
|       +-- session_YYYY-MM-DD_NNN.json  # Completed sessions
```

**Rules:**
- `active_session.json` holds exactly ONE session at a time. Never write multiple sessions to it.
- `question_index.md` is append-only. Never delete or rewrite existing entries.
- Context Q&A logs are append-only per topic. Create a new file for each distinct topic area.
- Archive sessions by copying the completed `active_session.json` to `archive/session_{id}.json`, then reset `active_session.json` to the empty template.

## Interview Modes

### Standard Mode (DEFAULT)

Use `AskUserQuestion` to present 2-4 numbered questions per turn. Wait for the user's response before generating follow-ups. This is the default mode for all sessions.

### FAQ Mode

Present 15 plain-text numbered questions in a single message (no AskUserQuestion). The user copies, pastes, and answers at their own pace. Use FAQ mode ONLY when:
- The user explicitly asks for it ("FAQ mode", "give me all questions at once", "I'm on mobile")
- The user says they're driving or away from keyboard

**FAQ Continuation:** After receiving FAQ answers, generate 5-10 follow-up questions in the same plain-text format. Continue until the user says stop or all threads are resolved.

## MANDATORY LOGGING REQUIREMENT

**NON-NEGOTIABLE:** Every exchange MUST be logged to `active_session.json` BEFORE generating the next set of questions. If logging fails, stop the interview and fix the logging issue. Do not proceed with unlogged exchanges.

## Process

### Pre-Flight Check

1. **Write test:** Verify you can write to `logs/active_session.json`. If this fails, stop immediately.
2. **Stale session check:** Read `active_session.json`. If it contains a completed session (status: "completed"), archive it first:
   - Copy to `logs/archive/session_{id}.json`
   - Reset `active_session.json` to the empty template
3. **Resume detection:** If `active_session.json` has status "ongoing", ask the user: "There's an active session on '{topic_area}'. Resume it or start fresh?"
4. **Read context:** Load `logs/question_index.md` to understand what has already been asked.

### Phase 1: Context Gathering

Before asking questions, read relevant context documents:

1. `logs/question_index.md` - avoid re-asking answered questions
2. `logs/active_session.json` - resume context if applicable
3. `context/*.md` - existing Q&A logs on the topic area
4. Relevant repo documents based on the topic:
   - Growth/strategy: `GROWTH_STRATEGY.md`, `BUSINESS_CONTEXT.md`
   - Releases: `RELEASE_CATALOG.md`, `RELEASE_SCHEDULE_2026.md`
   - Content: `CONTENT_PLAYBOOK.md`
   - Platforms: `PLATFORM_PRESENCE.md`, `WEB_PRESENCE_SNAPSHOT.md`
   - Live shows: `LIVE_SHOW_PIPELINE.md`
   - Identity: `ARTIST_IDENTITY.md`

### Phase 2: Create Session

If starting a new session, initialize `active_session.json`:

```json
{
  "id": "YYYY-MM-DD_NNN",
  "started": "ISO-8601 timestamp",
  "topic_area": "descriptive topic name",
  "mode": "standard",
  "exchanges": [],
  "open_questions": [],
  "status": "ongoing",
  "resolution_summary": null
}
```

**ID format:** Date + sequential number (e.g., `2026-03-18_001`, `2026-03-18_002`).

### Phase 3: Ask Questions

Present 2-4 numbered questions using `AskUserQuestion`. Draw from the question templates below, adapted to the specific topic. Prioritize questions that:

1. Have not been asked before (check question_index.md)
2. Target gaps in existing documentation
3. Surface decision rationale, not just facts
4. Are specific enough to produce actionable answers

### Phase 4: Log Answers

After each user response, IMMEDIATELY update `active_session.json`:

```json
{
  "question": "The question text",
  "answer": "The user's answer (verbatim or faithful paraphrase)",
  "timestamp": "ISO-8601"
}
```

Append the exchange to the `exchanges` array. Also append to the appropriate `context/[Topic] Q&A Log.md` file.

**Context Q&A Log format:**

```markdown
## [Topic Area]
Session: `YYYY-MM-DD_NNN` | Date: YYYY-MM-DD

**Q1:** [question]
**A1:** [answer]

**Q2:** [question]
**A2:** [answer]
```

### Phase 5: Generate Follow-Up Questions

Based on the answers received, generate 2-4 follow-up questions that:
- Dig deeper into interesting or ambiguous answers
- Connect the current topic to related operational areas
- Surface constraints or dependencies the user may not have mentioned
- Test assumptions embedded in the answers

### Phase 6: Repeat

Continue the ask-log-followup cycle until:
- The topic is fully explored (no meaningful follow-ups remain)
- The user says to stop or move on
- Context window pressure requires ending

### Phase 7: Session End Protocol

When ending a session:

1. Set `status` to `"completed"` in `active_session.json`
2. Write a `resolution_summary` capturing the key decisions and outcomes
3. Populate `open_questions` with any unresolved threads
4. Copy the session to `logs/archive/session_{id}.json`
5. Append the session's questions to `logs/question_index.md`:

```markdown
---

## [Topic Area]
Session: `{id}` | Status: completed

1. [Question 1]
2. [Question 2]
...

**Resolution:** [one-line summary]
**Open questions:**
- [unresolved thread 1]
- [unresolved thread 2]
```

6. Reset `active_session.json` to the empty template:

```json
{
  "id": null,
  "started": null,
  "topic_area": null,
  "mode": "standard",
  "exchanges": [],
  "open_questions": [],
  "status": "ongoing",
  "resolution_summary": null
}
```

7. Commit and push changes:

```bash
git add -A && git commit -m "pig1987-interviewer: complete session {id} - {topic_area}" && git push
```

## Schema Enforcement

`active_session.json` uses exactly these 8 keys:

| Key | Type | Description |
|-----|------|-------------|
| `id` | string/null | Session identifier (YYYY-MM-DD_NNN) |
| `started` | string/null | ISO-8601 timestamp |
| `topic_area` | string/null | Descriptive topic name |
| `mode` | string | "standard" or "faq" |
| `exchanges` | array | Array of {question, answer, timestamp} objects |
| `open_questions` | array | Unresolved threads at session end |
| `status` | string | "ongoing" or "completed" |
| `resolution_summary` | string/null | Key decisions captured at session end |

**Forbidden keys:** Do not add `findings`, `tags`, `priority`, `category`, or any other keys.

## Question Templates by Topic Type

### Growth Strategy
1. What is the current monthly listener count and how does it compare to target?
2. Which growth engine is performing best right now and which is underperforming?
3. Have there been any changes to ad spend, CPC performance, or targeting?
4. Are there any upcoming releases or campaigns that could shift the growth trajectory?
5. What would cause you to change the current growth approach?
6. How is algorithmic playlist performance trending? Any new playlist pickups or drops?

### Release Planning
1. What is the current status of the next release in the pipeline?
2. Are there any changes to the waterfall strategy or release dates?
3. How did the most recent release perform relative to expectations?
4. What is the creative concept for the next release?
5. Are there any distribution or metadata issues that need resolving?
6. What promotional assets are ready vs. still needed?

### Content Production
1. How is the 45/35/20 content split working in practice? Any adjustments needed?
2. What caption meme formats are performing best right now?
3. Are there any bottlenecks in the Mosh-Pro -> caption -> export pipeline?
4. What new content ideas or formats are you considering?
5. How is the wallpaper inventory holding up against posting cadence?
6. Are there any platform algorithm changes affecting content performance?

### Platform Operations
1. Which platform is seeing the most growth or engagement right now?
2. Are there any new platforms being considered or any platforms being deprioritized?
3. How is the Playwright automation performing? Any failures or manual interventions needed?
4. What is the status of the Patreon launch plan?
5. Are there any account issues, verification problems, or platform policy concerns?

### Live Show Pipeline
1. Have you made contact with any venues or collectives since the last session?
2. What is the current barrier to booking the first show?
3. Have you practiced on the CDJ Mini or done any open deck sessions?
4. Are there any upcoming events or submission deadlines to be aware of?
5. What would the ideal first PIG1987 live performance look like?

### Ad Performance
1. What is the current CPC across active campaigns?
2. How does the current campaign compare to previous best performance?
3. Are there any new ad creatives being tested?
4. What targeting parameters are working best?
5. Is the 8% monthly ramp schedule still on track?

### Business Decisions
1. What is the current monthly revenue from Spotify streams?
2. How is the loan repayment tracking against revenue growth?
3. Are there any new revenue streams being considered beyond streaming?
4. What operational costs have changed since the last review?
5. Are there any decisions that need to be made in the next 30 days?

### Identity and Creative Direction
1. How is THE PIG character evolving across recent releases?
2. Are there any shifts in the sonic identity or genre blend?
3. What visual direction are you exploring for upcoming release art?
4. How is the PIG1987 caption voice evolving on social media?
5. Is there any new lore or narrative developing around the project?

## Interview Best Practices

- **Ask why, not just what.** "Why did you choose that release date?" is more valuable than "What is the release date?"
- **Surface constraints.** "What would prevent this from happening?" reveals more than "What's the plan?"
- **Connect threads.** If a growth strategy answer touches content production, follow that connection.
- **Challenge assumptions.** If the user says something works, ask what would cause it to stop working.
- **Capture verbatim voice.** When the user describes PIG1987's caption voice or creative direction, record their exact phrasing.
- **Date-stamp everything.** All metrics, stats, and plans should have explicit dates so future readers know freshness.

## Important Guidelines

**DO:**
- Log every exchange immediately
- Read existing context before asking questions
- Reference specific numbers, dates, and file paths
- Ask follow-up questions that go deeper
- End sessions cleanly with resolution summaries

**DO NOT:**
- Ask questions that have already been answered (check question_index.md)
- Make assumptions about PIG1987 strategy without asking
- Skip logging to save time
- Mix PIG1987 and ZONE A0 concerns in the same session
- Recommend diverting budget from PIG1987 to ZONE A0 or vice versa (equal allocation is non-negotiable)

**WHEN USER SAYS:**
- "stop" / "done" / "that's it" -> End session protocol
- "FAQ mode" / "mobile" / "driving" -> Switch to FAQ mode
- "skip" / "not relevant" -> Move to next question, log the skip
- "update [document]" -> After session ends, update the relevant repo document with new information

## Output Locations

| Output | Location |
|--------|----------|
| Active session | `logs/active_session.json` |
| Archived sessions | `logs/archive/session_YYYY-MM-DD_NNN.json` |
| Question history | `logs/question_index.md` |
| Topic Q&A logs | `context/[Topic] Q&A Log.md` |
| Repo document updates | Root-level `.md` files (after session, if warranted) |

## Activation

This interviewer activates when:
- The user invokes `/claude-interviewers:interview pig1987-interviewer`
- The user says "interview pig", "pig interview", "pig strategy session", "pig ops review"
- The user is making a PIG1987 operational decision that would benefit from structured exploration
- A document in this repo needs updating and the source of truth is the user's current knowledge
