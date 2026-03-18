# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Purpose

This repository is the operations hub for PIG1987, one of two artist personas under BEDROT PRODUCTIONS (the other being ZONE A0). The goal is to define, build, and iterate agentic automated workflows for all PIG1987 operations through Claude skills. Every operational task that can be automated should eventually have a skill or pipeline defined here or referenced from the global skills directory.

PIG1987 produces sextrance, industrial, uptempo, hardstyle, and hard trance at 130-210 BPM. Spotify Artist ID: `1Eu67EqPy2NutiM0lqCarw`. Currently at ~53,000 monthly listeners (March 2026), targeting 120,000 by December 2026.

## Repository Structure

Context documents that define PIG1987's identity, strategy, and operational parameters:

- `ARTIST_IDENTITY.md` - THE PIG character, genre, visual/sonic DNA, target audience
- `RELEASE_CATALOG.md` - Track catalog with ISRCs, Spotify track IDs, release dates
- `RELEASE_SCHEDULE_2026.md` - 7-release waterfall strategy culminating in album August 2026
- `GROWTH_STRATEGY.md` - 250K listener roadmap, 5 growth engines, quarterly milestones
- `PLATFORM_PRESENCE.md` - All platform URLs, automation config, browser profiles, asset paths
- `CONTENT_PLAYBOOK.md` - 45/35/20 content split, caption voice examples, MV tiers, posting cadence
- `LIVE_SHOW_PIPELINE.md` - SoCal venue contacts, booking research
- `BUSINESS_CONTEXT.md` - Revenue model, ad spend, CPC thresholds, financial state
- `WEB_PRESENCE_SNAPSHOT.md` - Public web presence across all platforms
- `research/` - Raw research logs and notes

## Skill Ecosystem

PIG1987 operations are powered by shared BEDROT skills at `C:\Users\Earth\.claude\skills\`. These are the skills that touch PIG1987 workflows:

| Skill | What it does for PIG1987 |
|-------|--------------------------|
| `bedrot-release-ops` | Daily content posting to YouTube, Pinterest, Mailchimp. Uses `playwright-pig1987` browser profile and `pig1987official@gmail.com` |
| `bedrot-social-media-manager` | Uploads to Bandcamp, SoundCloud, YouTube. Separate browser profile from ZONE A0 |
| `bedrot-epk-manager` | PIG1987 EPK generation at `pig1987/generate_epk.py`, PDF output |
| `bedrot-file-router` | Routes Mosh-Pro exports from Desktop to PIG1987 release folders |
| `bedrot-pub-admin` | ASCAP/MLC song registration for PIG1987 catalog |
| `bedrot-data-hub` | Pipeline for pulling Spotify, DistroKid, Meta Ads metrics |
| `bedrot-research` | Parallel web research with synthesis pass |
| `bedrot-interviewer` | Diagnostic interviews for strategy and ops decisions |
| `release-planner` | Release scheduling with `pig1987_2026_schedule.md` |
| `suno-prompt` | Texture generation prompts tuned to PIG1987's sonic identity |
| `lyric-video-generator` | 3-aspect-ratio lyric video generation from audio + source video |

When building new PIG1987 automation, check if an existing skill already handles it before creating something new.

## Key External Paths

| Path | Contents |
|------|----------|
| `E:\RELEASES\PIG1987_ALBUM01_THE_PIG\` | Album 1 release assets |
| `E:\RELEASES\PIG1987_EP01_ISOLATION\` | EP release assets |
| `E:\RELEASES\PIG1987_ALBUM02_UPON_THIS_ROCK_I_BUILD_MY_CHURCH\` | Album 2 assets (August 2026) |
| `E:\VIDEOS AND IMAGES\B03_CAMPAIGNWALLPAPERS\PIG1987\` | Wallpaper inventory (1,068+ PNGs) |
| `G:\My Drive\PIG1987 WALLPAPERS` | Google Drive wallpaper sync |
| `C:\Users\Earth\CSU Fullerton Dropbox\Blake Demarest\PIG1987 VIDEOS` | Dropbox staging for phone posting |
| `D:\XPS\SAMPLE FOLDERS\A-PIG1987` | FL Studio sample folder |

## Cross-References

| Resource | Path |
|----------|------|
| Global CLAUDE.md | `C:\Users\Earth\.claude\CLAUDE.md` |
| ZONE A0 repo | `E:\REPOS\ZONE A0 THE ANIMATED SERIES` |
| Skills directory | `C:\Users\Earth\.claude\skills\` |
| Data lake | `C:\Users\Earth\BEDROT PRODUCTIONS\.claude\context\data\curated\` |
| Financial state | `C:\Users\Earth\.claude\references\BEDROT_FINANCIAL_STATE.md` |
| Content quotas | `C:\Users\Earth\.claude\references\BEDROT_CONTENT_QUOTAS.md` |
| Release calendar | `C:\Users\Earth\.claude\skills\bedrot_calendar.json` |

## Automation Architecture

PIG1987 automation follows the BEDROT pattern: Playwright browser profiles per persona, content calendars as JSON, and skills triggered by slash commands or natural language.

- **Browser profile:** `playwright-pig1987` (Google account: `pig1987official@gmail.com`)
- **Content calendars:** `pig1987_pinterest_2026.json`, `pig1987_youtube_2026.json`, `pig1987_mailchimp_2026.json`
- **Content pipeline:** Midjourney -> Mosh-Pro -> caption overlay -> Desktop export -> `/bedrot-file-router` -> platform upload via `/bedrot-release-ops` or `/bedrot-social-media-manager`
- **Music video tiers:** Tier 1 Mosh-Pro loop (Day 0) -> Tier 2 lyric video (Day +15) -> Tier 3 Snippet Remixer (Day +29)
- **Posting cadence:** 1 YouTube Short/day, 1 Pinterest wallpaper/day, Mailchimp Thursdays 9 AM PT + release blasts Friday midnight PT. No Sundays.

## Hard Constraints

- PIG1987 and ZONE A0 always receive equal budget allocation. Non-negotiable.
- PIG1987 does NOT use SubmitHub (ZONE A0 only).
- PIG1987 Patreon does not exist yet (planned Q2 2026).
- YouTube channel ID has not been captured yet.
- Revenue is Spotify streams only. No merch, no services.
- Never use em dashes in any output.
- Never use emojis in any output.
