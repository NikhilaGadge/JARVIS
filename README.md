# Jarvis

<img width="1908" height="1008" alt="Jarvis" src="https://github.com/user-attachments/assets/7a0c063f-328d-4eac-82fd-53f6e0cbf210" />

A sarcastic voice assistant for your Windows desktop. Type or talk to Jarvis, and he answers out loud. He can check the weather, the markets, your Apple Calendar and your job applications, and he talks you through a morning brief.

Jarvis uses a simple agent loop: he picks his own tools, reads the results and decides again.

**Windows only.** Speech, the microphone and push-to-talk use Windows' own audio and keyboard functions, so Jarvis won't run on macOS or Linux.

## Features

- **Dashboard.** A hologram-style window with your day, to-do list, job search and the markets around a ring that moves with the sound of your voice and Jarvis's.
- **Knowledge graph.** Your open jobs, tasks, events and Jarvis's tools drift behind the dashboard as dots. Point at one for its name, click it for details, and watch a tool light up when Jarvis uses it. The button in the bottom right corner turns it off.
- **Chat** with a dry, British personality. Replies appear as they are written.
- **Spoken replies** in a natural voice, with a built-in Windows voice as backup.
- **Push-to-talk.** Hold Space, speak in English, let go.
- **Weather** for any city, for today and the next two days.
- **Calendar.** Reads your Apple Calendar for today or any day in the coming year, such as tomorrow, Friday or next week.
- **Job search.** Summarises a Google Sheets tracker: new jobs, rejections, replies, and the open jobs that fit you best.
- **Markets.** Shows the S&P 500, DAX and Nifty 50 with a small chart of the day, and looks up any listed company you ask about.
- **To-do list.** Reads every open task in the same sheet, and suggests what to do first if you ask. The brief names the first three.
- **Morning brief** that puts all of this together as a short conversation, worded afresh each time.

Jarvis only reads your calendar and tracker. He never changes them.

## Example

All names and data here are made up.

```text
Jarvis: Good morning, Sam. Wednesday has arrived, and so, against all odds,
have you.

You: Morning, Jarvis.
Jarvis: And to you, Sam. Your brief is served, though I make no promises about
the flavour. Will you take it now?

You: Yes, go on.
Jarvis: Consider it done. In London it is 8 degrees with light rain, a high of
12, a low of 6 and a 70 percent chance of more. Do take an umbrella, unless you
intend to ignore me as usual. You have Dentist from 10:00 to 10:30, then Coffee
with Alex from 15:00 to 16:00. There are 4 open tasks: ring the plumber, finish
the pottery essay and buy Alex a present. The job update: now, or later?

You: Now.
Jarvis: I'll see to it. There are 4 new jobs since yesterday, and you have
applied to 12 in total. Globex has replied. You have been busy; I barely had to
nag. Still open are 3 jobs with a fit of 7 or higher: Acme at 9, Initech at 8
and Hooli at 7.5. As Louis Pasteur put it: “Chance favours only the prepared
mind.” I shall be with the silver, should you need me.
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

4. To open Jarvis from an icon on your desktop, run this once:

   ```powershell
   .\jarvis.cmd --shortcut
   ```

   Run it again if you move the folder.

| Command | What it does |
| --- | --- |
| `jarvis.cmd` | Opens the window |
| `jarvis.cmd --text` | Chats in the terminal instead |
| `jarvis.cmd --shortcut` | Puts an icon on the desktop |
| `jarvis.cmd --hud --demo` | Opens the window with invented data |
| `jarvis.cmd --shortcut --demo` | Puts a "Jarvis Demo" icon on the desktop |

In the window, hold Space or the Talk button to speak, or type a message. Interrupt stops Jarvis mid-sentence. If Jarvis can't start, the reason is in `.dashboard.log`.

The brief starts by itself the first time you open Jarvis each day. Say "later" to the brief or the job update and you can ask for it at any time.

In the chat, `/morning` starts the brief again, or skips straight to it once Jarvis has greeted you, `/reset` clears the conversation and `/exit` quits. In the terminal, press Enter to stop Jarvis talking.

### Demo mode

Demo mode is for recording or showing Jarvis without giving away your own day. The name, city, calendar, to-do list and job search come from `assistant/demo_data.json`, which you can edit. The weather and markets are real. You still need a Groq key.

From `.env`, it uses only the two Groq settings. It never contacts your calendar or sheet, and leaves the files Jarvis keeps about you alone. If `demo_data.json` is missing or incomplete, Jarvis shows an error and doesn't start. Every start is a fresh one, so the brief is offered each time.

### Job tracker (optional)

1. In Google Cloud, turn on the Google Sheets API, create a service account and download its JSON key. Keep the key outside this folder.
2. Share your sheet with the service account's email address, as a viewer.
3. Name the tab `Jobs` and put these headings in the first row, anywhere in columns A to R:

   `Date found`, `Title`, `Company`, `Fit (1-10)`, `Open status`, `Link`, `CV + letter made`, `Applied on`, `Status`, `Status date`, `Notes`

Write dates as `2030-05-15`. Jarvis treats `Not yet`, `Applied`, `Rejected`, `Closed` and `Posting closed` as routine statuses. Any other status, such as `Interview`, counts as a reply.

For the to-do list, add a tab named `To-Do` with the headings `Task` and `Done` in the first row. Checkboxes work well for `Done`. Jarvis skips tasks that are ticked, names the first three in the brief, can read them all if you ask, and leaves out links, email addresses and phone numbers. He ignores any other column, such as `ID`.

## Where your data goes

Jarvis has no server of his own, but he relies on online services:

| Service | What it receives |
| --- | --- |
| **Groq** (chat and speech recognition) | Your messages, your push-to-talk recordings, and your name, nickname and city. When you ask about them, or Jarvis decides they would help him answer, also event titles and times for the days in question, a job summary with company names, statuses, fit scores and totals, and all your open tasks, without links, email addresses or phone numbers. The brief sends today's events, the job summary and your first three open tasks. It then stays part of the conversation, so it is sent with your next messages. |
| **Microsoft** (online voice) | The text of everything Jarvis says aloud. That includes your nickname, and any events, tasks and companies he mentions. |
| **Open-Meteo** (weather) | The city you ask about. |
| **Yahoo Finance** (markets and share prices) | The companies and indices you ask about, and the three on the dashboard. |
| **Apple and Google** | Your login details, to read your own calendar and sheet. |

Groq doesn't receive the sheet's notes or links, or your passwords and Google key.

If you don't want calendar or job details sent to Groq and Microsoft, leave those settings blank. There is no setting yet to turn off the online voice. The Windows voice only takes over when the online one fails.

On your computer, `.env` holds your passwords, `.job_state.json` remembers your job tracker between checks and `.brief_log.json` remembers the day of your last brief and some recent lines, but no events, tasks or jobs. `.hud_settings.json` remembers whether the graph is on, and `.dashboard.log` holds any problems since the window was last opened (`.demo.log` in demo mode). They are plain text, and Git ignores them all.

## How it works

1. `assistant/chat.py` sends your message to a model on Groq, along with a list of tools it may use.
2. If the model needs facts, it asks for a tool. Jarvis runs it on your computer and sends back the result.
3. The reply is printed as it arrives, then spoken in the background.

The brief works differently. Ordinary code gathers the facts and decides the order, and the model only puts them into words. Each line is then checked: it must include the key facts, such as temperatures, event times and company names, and no figures that weren't in them. A line that fails twice, or can't be fetched, is replaced by a plain one. The checks can't catch every wrong turn of phrase. Quotes come from a fixed list, so they are always genuine. If a service is down, the brief says so and carries on.

Groq's free plan limits requests per minute and per day. A brief takes about five.

| File | Purpose |
| --- | --- |
| `jarvis.py` | Starts the window, or the terminal chat |
| **`assistant/`** | |
| `chat.py` | Conversation and personality |
| `conversation.py` | Talking to Jarvis from the window |
| `morning.py` | Morning brief |
| `tools.py` | Tools the model can use, and the weather |
| `config.py` | Your name, nickname and city, from `.env` |
| `errors.py` | Problems worth explaining to you |
| `demo.py`, `demo_data.json` | Demo mode and its invented data |
| **`assistant/audio/`** | |
| `voice.py` | Spoken replies |
| `talk.py` | Typing, recording and speech recognition |
| `levels.py` | Sound levels and frequencies for the ring |
| **`assistant/sources/`** | |
| `apple_calendar.py` | Calendar events, from iCloud |
| `sheets.py` | Reads the Google Sheet |
| `job_search.py` | Job tracker summary |
| `todo.py` | Open tasks from the to-do list |
| `markets.py` | Stock market indices and share prices |
| **`assistant/window/`** | |
| `dashboard.py`, `hud/` | Dashboard window and its page |
| `desktop.py` | Title bar, icon and desktop shortcut |
| **`tests/`** | Tests, with invented data |

The graph is drawn by [force-graph](https://github.com/vasturiano/force-graph) (MIT), which is included in `assistant/window/hud/lib`. The lettering is [Chakra Petch](https://github.com/m4rc1e/Chakra-Petch) and [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono), both under the SIL Open Font License and included in the same folder.

Speech uses [edge-tts](https://github.com/rany2/edge-tts), an unofficial way to reach Microsoft Edge's online voices, so it could stop working one day.

### Tests

```powershell
uv run python -m unittest
```

The tests cover the brief, the conversation, the dashboard, the markets, the to-do list, the job summary and the privacy of demo mode. They use invented data and need no accounts or internet connection.

## What's next

- A setting to use only the offline Windows voice
- Push-to-talk in other languages

## Licence

[MIT](LICENSE)
