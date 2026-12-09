# 📅 AI Calendar Assistant

A chat-based assistant that manages your **Google Calendar** in plain English.
Ask it what's on your schedule, book a meeting, move or cancel an event, or get a weekly report. It uses an LLM that calls **tools** to read and change your calendar.

Built as a **tool-calling** exercise with **LangChain**, **Google Gemini**, the **Google Calendar API**, and a **Gradio** chat UI.

---

## Features

- **Check availability**: "Am I free tomorrow from 2 to 4 PM?"
- **List events in a range**: "What do I have today between 9 and 11 AM?"
- **Search events**: "Find my appointment with Bob Johnson"
- **Create events** with a title, time, location, description, and attendees (attendees get email invites)
- **Update events**: change only the fields you mention, e.g. "Move my project review to 3 PM"
- **Delete events**, after confirming which event you mean
- **Generate reports**: a day-by-day summary of a date range, saved as a Markdown file
- **Understands relative dates** like "tomorrow" or "next Friday"
- **Uses your calendar's time zone** automatically
- **Remembers the conversation**, so follow-ups like "make it 30 minutes longer" work

---

## How it works

```
 You (Gradio chat)
        │  "Cancel my project review on Friday"
        ▼
 ┌────────────────────────────┐
 │  LangChain AgentExecutor   │  system prompt + chat history
 │  + Gemini (tool calling)   │
 └─────────────┬──────────────┘
               │ decides which tool(s) to call, with what arguments
               ▼
 ┌────────────────────────────┐
 │  Tools (src/tools/)        │  search_events → delete_event
 └─────────────┬──────────────┘
               ▼
 ┌────────────────────────────┐
 │  Google Calendar service   │  sign-in, time zones, API calls
 │  (src/services/)           │
 └─────────────┬──────────────┘
               ▼
        Google Calendar API
```

1. You send a message in the Gradio chat.
2. The agent sends Gemini your message, the chat history, the system prompt, and the list of available tools.
3. Gemini either replies directly or asks for a tool call, e.g. `search_events(query="project review")`.
4. LangChain runs the tool and returns the result (JSON) to Gemini.
5. Steps 3 and 4 repeat until Gemini has what it needs (up to 8 steps). Then it writes the final answer.

**Example**: *"Delete my project review"*
`search_events("project review")` → the agent asks you to confirm the event → `delete_event("<event id>")` → "Done, your project review on Dec 11 is cancelled."

---

## Tools

All tools return a dict with `"success": true/false`. On failure they return an `"error"` message instead of crashing, so the agent can explain what went wrong.

| Tool | Arguments | What it does |
|---|---|---|
| `check_availability` | `start_time`, `end_time` | Says whether the slot is free and lists the events that overlap it, with their ids |
| `search_events` | `query`, `start_date?`, `end_date?` | Free-text search over titles, descriptions, locations, and attendees (default window: 30 days ago to 90 days ahead) |
| `get_event` | `event_id` | Full details of one event |
| `create_event` | `summary`, `start_time`, `end_time`, `description?`, `location?`, `attendee_emails?` | Creates a timed or all-day event and emails invites to attendees |
| `update_event` | `event_id`, plus any fields to change | Partial update: only the fields you pass are changed |
| `delete_event` | `event_id` | Deletes the event and notifies attendees |
| `generate_report` | `start_date`, `end_date` | Day-by-day summary with event counts and durations, saved to `Reports/` |

**Date and time formats**: `YYYY-MM-DD` for dates and all-day events, `YYYY-MM-DDTHH:MM:SS` for times. Times without a UTC offset are read in your calendar's time zone.

### Example report

`Reports/report_2026-12-09_to_2026-12-12.md`:

```markdown
# Calendar report: 2026-12-09 to 2026-12-12

Time zone: UTC

## 2026-12-09
- No events

## 2026-12-10 (1 event, 1 h busy)
- **10:00-11:00 (1 h)** Team standup

## 2026-12-11 (2 events, 2 h 15 min busy)
- **13:15-14:00 (45 min)** Project review
- **15:00-16:30 (1 h 30 min)** Client call

## 2026-12-12
- No events

## Totals
- Events: 3
- Busy time: 3 h 15 min
```

---

## Project structure

```
Calendar Assisstant/
├── app.py                          # Entry point: launches the Gradio app
├── requirements.txt
├── .env                            # GOOGLE_API_KEY (not committed)
├── credentials.json                # Google OAuth client (not committed)
├── token.json                      # Created after first sign-in (not committed)
├── Reports/                        # Generated reports (not committed)
└── src/
    ├── calendar_assisstant_agent/
    │   ├── agent.py                # Builds the AgentExecutor, converts chat history
    │   ├── config.py               # Settings loaded from .env (model, temperature, paths)
    │   ├── llm.py                  # Gemini model factory
    │   └── prompt.py               # System prompt and rules for the agent
    ├── services/
    │   └── google_calendar.py      # OAuth sign-in, API client, time-zone and event helpers
    ├── tools/
    │   ├── __init__.py             # ALL_TOOLS list given to the agent
    │   ├── manage_event.py         # Availability, search, get/create/update/delete
    │   └── generate_report.py      # Report tool
    └── ui/
        └── gradio_app.py           # Chat interface and error messages
```

**Design notes**

- **Tools vs. services**: tools (`@tool` functions) define *what* the agent can do. They're described to Gemini through their docstrings and type hints. `services/google_calendar.py` handles *how* to talk to Google, so every tool shares one sign-in and one API client.
- **Plain arguments instead of a dict**: tools take simple named arguments (`summary`, `start_time`, ...), which Gemini fills in much more reliably than a free-form `dict`.
- **Trimmed results**: events are reduced to about 10 useful fields before going back to the LLM. This saves tokens and avoids confusing the model.
- **Safety rules in the prompt**: the agent must look up real event ids (never guess them), confirm before deleting, and never invent calendar data.

---

## Setup

This project needs your own Google credentials. They are **not** included in the repo.

### 1. Install dependencies
```bash
python -m venv .venv
.venv\Scripts\activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Get a Gemini API key
1. Go to [Google AI Studio](https://aistudio.google.com/apikey) and create an API key.
2. Create a `.env` file in the project root:
   ```
   GOOGLE_API_KEY=your-key-here
   ```

### 3. Enable the Google Calendar API
1. Open the [Google Cloud Console](https://console.cloud.google.com/) and create a project (or select an existing one).
2. Go to **APIs & Services → Library**, search for **Google Calendar API**, and click **Enable**.

### 4. Configure the OAuth consent screen
1. Go to **APIs & Services → OAuth consent screen** (or **Google Auth Platform**).
2. Choose **External** as the user type and fill in the app name and your email.
3. Under **Test users**, add the Google account whose calendar you want to use.
   > Without this step, sign-in fails with *"Error 403: access_denied"*.

### 5. Create the OAuth client (`credentials.json`)
1. Go to **APIs & Services → Credentials → Create credentials → OAuth client ID**.
2. Choose **Desktop app** as the application type.
3. Download the JSON file, rename it to `credentials.json`, and put it in the project root.

### 6. Run the app
```bash
python app.py
```
Then open the local URL shown in the terminal (usually http://127.0.0.1:7860).

The first time you use a calendar feature, a browser window opens so you can sign in to Google and allow calendar access.
If you see *"Google hasn't verified this app"*, click **Advanced → Go to Calendar Assistant**.
This is expected for personal projects in testing mode.

After you sign in, a `token.json` file is created automatically, so you won't have to sign in again.

> **Never commit `.env`, `credentials.json`, or `token.json`.** They are already listed in `.gitignore`.

---

## Configuration

Optional settings in `.env`:

| Variable | Default | Description |
|---|---|---|
| `GOOGLE_API_KEY` | (required) | Gemini API key |
| `GEMINI_MODEL` | `gemini-3.5-flash` | Model to use. Switch to `gemini-3.5-flash-lite` if you hit free-tier limits. |
| `GEMINI_TEMPERATURE` | `0.2` | Lower values give more predictable tool calls |

---

## Example prompts

- "What do I have tomorrow?"
- "Am I free on Friday between 1 and 3 PM?"
- "Schedule a meeting with John Doe (john@example.com) tomorrow at 2 PM for 1 hour, called 'Project sync'"
- "Move my team standup to 11 AM"
- "Add the location 'Room 204' to my meeting with Jane Smith"
- "Cancel my appointment with Bob Johnson"
- "Give me a report for this week"

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `Error 403: access_denied` | Add your account as a test user (step 4). |
| `insufficient permissions` / scope errors | Delete `token.json` and run again to sign in fresh. |
| Asked to sign in again after about 7 days | Normal in testing mode: refresh tokens expire after 7 days. The app opens the sign-in page automatically. |
| `GOOGLE_API_KEY is missing` | Check that `.env` exists in the project root (step 2). |
| "The free Gemini quota was hit" | Wait a minute, or set `GEMINI_MODEL=gemini-3.5-flash-lite` in `.env`. |
| `ModuleNotFoundError: No module named 'src'` | Run `python app.py` from the project root, not from inside `src/`. |

---

## Limitations

- Works with your **primary** calendar only.
- Reports skip cancelled events, count all-day events as 0 busy minutes, and list multi-day events only on their start day.
- In Google's testing mode, only accounts added as test users can sign in.

## Tech stack

- [LangChain](https://python.langchain.com/) (`langchain-classic` AgentExecutor, `langchain-core` tools)
- [Google Gemini](https://ai.google.dev/) via `langchain-google-genai`
- [Google Calendar API v3](https://developers.google.com/calendar/api)
- [Gradio](https://www.gradio.app/) for the chat UI
