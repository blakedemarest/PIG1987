# PIG1987 Platform Presence

Reference document covering all active and planned platforms for PIG1987, including URLs, stats, automation identifiers, and asset locations. Current as of February 2026.

---

## Spotify

- **Artist ID:** `1Eu67EqPy2NutiM0lqCarw`
- **Public URL:** https://open.spotify.com/artist/1Eu67EqPy2NutiM0lqCarw
- **Spotify for Artists Dashboard:** https://artists.spotify.com/c/artist/1Eu67EqPy2NutiM0lqCarw/home
- **Monthly listeners:** 53,000+ (as of Feb 2026, 20% month-over-month growth)
- **Playlist placements:** 4,768
- **Save rate:** 3.4%
- **Total streams (2025):** 2M+
- **Stats data source:** `C:\Users\Earth\BEDROT PRODUCTIONS\BEDROT MONTHLY INCOME AND STREAM REPORTS\streaming data\spotify-stats-info-pig1987.txt`

Spotify for Artists uses a shared cookie session. Switching between PIG1987 and ZONE A0 happens within the dashboard rather than via separate logins.

---

## TikTok

- **Handle:** @pig1987
- **Followers:** 27,800
- **Likes:** 1.2M

TikTok is a manual-only platform. There is no automation for TikTok posting. No enforced daily or weekly schedule.

---

## Instagram

- **Handle:** pig1987.of
- **URL:** https://www.instagram.com/pig1987.of/

Instagram is a manual-only platform. No enforced weekly schedule.

---

## YouTube

- **Handle:** @PIG1987official
- **Channel URL:** https://www.youtube.com/@PIG1987official
- **Channel ID:** TBD - to be captured during the first upload session
- **Studio Upload URL:** TBD - to be captured during the first upload session

PIG1987 uses a separate Google account (`pig1987official@gmail.com`) from ZONE A0. Cookie files are per-channel. YouTube Shorts are automated via the `bedrot-release-ops` skill at a cadence of 1 short per day, excluding Sundays.

---

## Bandcamp

- **Artist page:** https://pig1987.bandcamp.com/

---

## SoundCloud

- **Profile:** https://soundcloud.com/pig1987

SoundCloud uses a normalized upload URL (`soundcloud.com/upload`) and a shared artists dashboard. The logged-in account determines which artist is being managed.

---

## Pinterest

- **Profile:** https://www.pinterest.com/pig1987of/
- **Primary tags:** #webcore #aesthetic #wallpaper

Pinterest posts are fully automated at 1 wallpaper per day, excluding Sundays. PIG1987 uses a dedicated Pinterest account with its own login, persisted in the `playwright-pig1987` Chromium browser profile.

---

## Beacons (Link-in-Bio)

- **Public profile:** https://beacons.ai/pig1987

Beacons uses Firebase auth (localStorage/IndexedDB), not cookies. Manual login is required. The dashboard URL is shared across artists (`account.beacons.ai/account/home/home`) - the logged-in account determines which artist is being edited.

---

## Email

- **Mailchimp template:** PIG1987WEEKLYWPDROP
- **Weekly send day:** Thursday at 9 AM PT
- **Release blast:** Friday midnight PT (release day only)
- **2026 email total:** 61 (37 weekly, 16 teaser, 8 release)
- **Content calendar file:** `pig1987_mailchimp_2026.json`

Teasers activate automatically within 14 days of a scheduled release.

---

## Automation Configuration

### Google Account

- **pig1987official@gmail.com** - Used for YouTube and as the bound identity for the PIG1987 Playwright browser profile.

### Playwright Browser Profile

- **Profile name:** `playwright-pig1987`
- **MCP tool prefix:** `mcp__playwright-pig1987__`

This profile maintains its own cookies, logins, and session state. Only one browser profile can be active at a time. Always close the active profile before switching to another.

### Content Calendar Files

All calendars live in the `bedrot-release-ops` skill's `calendars/` directory:

| File | Platform |
|------|----------|
| `pig1987_pinterest_2026.json` | Pinterest |
| `pig1987_youtube_2026.json` | YouTube Shorts |
| `pig1987_mailchimp_2026.json` | Mailchimp |

---

## Platforms Not Used

- **SubmitHub:** PIG1987 does not use SubmitHub for curator submissions. Curator submissions are ZONE A0 only.
- **Patreon:** No PIG1987 Patreon exists as of March 2026. Planned for Q2 2026.

---

## Image Assets

### Release Art

| Release | File |
|---------|------|
| Album 1: THE PIG | `E:\RELEASES\PIG1987_ALBUM01_THE_PIG\0_0 (2).png` |
| EP 1: ISOLATION | `E:\RELEASES\PIG1987_EP01_ISOLATION\0_0 (2)-moshed-09-23-11-05-46-417.png` |
| Album 2: UPON THIS ROCK I BUILD MY CHURCH | `E:\RELEASES\PIG1987_ALBUM02_UPON_THIS_ROCK_I_BUILD_MY_CHURCH\bedrotprod_httpss.mj.run-Tcdg8-moshed-11-25-10-37-50-282.png` |
| Background overlay | `E:\VIDEOS AND IMAGES\B02_PFPS\artists\bedrotprod_cybercore_gothic_an-moshed-03-04-06-46-23-043.png` |

### Wallpaper Inventory

- **Local source:** `E:\VIDEOS AND IMAGES\B03_CAMPAIGNWALLPAPERS\PIG1987\`
- **Total count:** 1,261 PNGs across 4 style folders (as of 2026-03-13)
- **Weekly distribution folder:** `E:\VIDEOS AND IMAGES\B03_CAMPAIGNWALLPAPERS\PIG1987\{YEAR}\WEEK {N}\`
- **Wallpaper specs:** Mobile 1632x2912, Desktop 2912x1632
- **Filename convention:** `week{WW}{NNNN}.png`

### Cloud Storage

- **Google Drive (Mailchimp use):** `G:\My Drive\PIG1987 WALLPAPERS\`
- **Dropbox staging (video):** `C:\Users\Earth\CSU Fullerton Dropbox\Blake Demarest\PIG1987 VIDEOS`
