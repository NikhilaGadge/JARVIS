# Jarvis

A sarcastic voice assistant for your Windows terminal. Type or talk to Jarvis, and it answers out loud. It can check the weather, my Apple Calendar and my job applications, and it gives me a morning briefing.

Jarvis uses a simple agent loop: he picks his own tools, reads the results and decides again.

**Windows only.** Speech, the microphone and push-to-talk use Windows' own audio and keyboard functions, so Jarvis won't run on macOS or Linux.

## Features

- **Chat** with a dry, British personality. Replies appear as they are written.
- **Spoken replies** in a natural voice, with a built-in Windows voice as backup.
- **Push-to-talk.** Hold Space, speak in English, let go.
- **Weather** for any city, for today and the next two days.
- **Calendar.** Reads today's Apple Calendar events.
- **Job search.** Summarises a Google Sheets tracker: new jobs, rejections, replies, and the open jobs that fit you best.
- **Morning briefing** that puts all of this together, plus a quote.

Jarvis only reads your calendar and tracker. It never changes them.

## Example

All names and data here are made up.

```text
Jarvis: Good morning, Sam. What can I do for you?

You: Do I need an umbrella today?
Jarvis: There's a 70 percent chance of rain, so yes. Though I do admire
your optimism in asking.

You: /morning
Jarvis: Good morning, Sam. It's Wednesday, 15 May 2030. In London it's
8 degrees right now, with light rain. Today's forecast is light rain, with a
high of 12, a low of 6 and a 70 percent chance of rain. Do take an umbrella,
unless you intend to ignore me and arrive as a cautionary tale. You have 2
events today: Dentist, from 10:00 to 10:30; Coffee with Alex, from 15:00 to
16:00. On the job hunt, 4 new jobs found since yesterday, and you've applied
to 12 in total. 1 new reply: Globex. Waiting for you: 3 open jobs with a fit
of 7 or higher. Fit 9: Acme; fit 8: Initech; fit 7.5: Hooli. Here's a thought
from Louis Pasteur: “Chance favours only the prepared mind.”
```

## Setup

You need Windows, [uv](https://docs.astral.sh/uv/getting-started/installation/) and a free [Groq API key](https://console.groq.com/keys). uv installs Python and the packages.

1. Get the code and create the settings file:

   ```powershell
   git clone https://github.com/NikhilaGadge/JARVIS.git
   cd JARVIS
   copy .env.example .env
   ```

2. Open `.env` and set `GROQ_API_KEY`. Everything else is optional:

   | Setting | What it does |
   | --- | --- |
   | `JARVIS_USER_NAME`, `JARVIS_NICKNAME` | Who you are and what Jarvis calls you |
   | `JARVIS_CITY` | Your city for the weather (default: London) |
   | `ICLOUD_USERNAME`, `ICLOUD_APP_PASSWORD` | Apple Calendar. Use an [app-specific password](https://account.apple.com), not your normal one |
   | `GOOGLE_SERVICE_ACCOUNT_FILE`, `JOB_SHEET_ID` | Job tracker, see below |
   | `GROQ_MODEL` | A different Groq chat model |

3. Start Jarvis:

   ```powershell
   .\jarvis.cmd
   ```

Commands: `/morning` gives the briefing, `/reset` clears the conversation and `/exit` quits. Press Enter to stop Jarvis talking.

### Job tracker (optional)

1. In Google Cloud, turn on the Google Sheets API, create a service account and download its JSON key. Keep the key outside this folder.
2. Shared my sheet with the service account's email address, as a viewer.
3. Name the tab `Jobs` and put these headings in the first row, anywhere in columns A to R:

   `Date found`, `Title`, `Company`, `Fit (1-10)`, `Open status`, `Link`, `CV + letter made`, `Applied on`, `Status`, `Status date`, `Notes`

Write dates as `2030-05-15`. Jarvis treats `Not yet`, `Applied`, `Rejected`, `Closed` and `Posting closed` as routine statuses. Any other status, such as `Interview`, counts as a reply.

## Where your data goes

Jarvis has no server of its own, but it relies on online services:

| Service | What it receives |
| --- | --- |
| **Groq** (chat and speech recognition) | Your messages, your push-to-talk recordings, and your name, nickname and city. When you ask about them, also today's event titles and times, and a job summary with company names, statuses, fit scores and totals. After `/morning`, the briefing is part of the conversation, so it is sent with your next messages. |
| **Microsoft** (online voice) | The text of everything Jarvis says aloud. That includes your nickname, and any events and companies it mentions. |
| **Open-Meteo** (weather) | The city you ask about. |
| **Apple and Google** | Your login details, to read your own calendar and sheet. |

Groq doesn't receive the sheet's notes or links, or your passwords and Google key.

If you don't want calendar or job details sent to Groq and Microsoft, leave those settings blank. There is no setting yet to turn off the online voice. The Windows voice only takes over when the online one fails.

On your computer, `.env` holds your passwords, `.job_state.json` remembers your job tracker between checks and `.advice_log.json` remembers recent jokes. They are plain text, and Git ignores all three.

## How it works

1. `jarvis.py` sends your message to a model on Groq, along with a list of tools it may use.
2. If the model needs facts, it asks for a tool. Jarvis runs it on your computer and sends back the result.
3. The reply is printed as it arrives, then spoken in the background.

The briefing works differently. Ordinary code writes it, so the facts don't depend on the model, which only words the weather advice. If a service is down, the briefing says so and carries on.

| File | Purpose |
| --- | --- |
| `jarvis.py` | Chat loop and personality |
| `config.py` | Your name, nickname and city, from `.env` |
| `tools.py` | Tools the model can use, and the weather |
| `morning.py` | Morning briefing |
| `apple_calendar.py` | Today's events, from iCloud |
| `job_search.py` | Job tracker summary |
| `talk.py` | Typing, recording and speech recognition |
| `voice.py` | Spoken replies |

Speech uses [edge-tts](https://github.com/rany2/edge-tts), an unofficial way to reach Microsoft Edge's online voices, so it could stop working one day.

### Tests

```powershell
uv run python -m unittest
```

The tests cover the briefing and the job summary. They use invented data and need no accounts or internet connection.

## What's next

- A setting to use only the offline Windows voice
- Calendar events beyond today
- Push-to-talk in other languages

## Licence

[MIT](LICENSE)
