# Paper Folk

Paper Folk turns the people in your [Immich](https://immich.app) library into things you can print: a family birthday calendar, photo playing cards, a Trump Cards game, a Pairs matching game and more. It's a small web app to run on Unraid (or anywhere with Docker).

![Reviewing a month: the page as it will print, with photos of the birthday people](images/review.jpg)

- Everyone in Immich with a **date of birth** gets their face on their birthday.
- Each month's picture is a **collage of that month's birthday people**; months without birthdays use your favourites, and an album like `Calendar 2027 - March` hand-picks a month.
- Review every month in the browser: **click a photo to cycle it**, pin, swap, or **move and zoom** onto a face, then approve and finalise.
- Export an **A4 PDF**, **A4/A3 Double** (middle-binding) calendars, a **Vistaprint upload pack**, or print-ready PDFs for **YouLovePrint** and **Doxzoo**.
- **Read-only**: it never changes anything in Immich.

## Documentation

| | |
| --- | --- |
| [Install and set up](install.md) | Immich API key, Unraid template or Docker Compose, settings, printing, troubleshooting |
| [Birthday cards](birthday-cards.md) | Folded cards to print at home, started from Upcoming birthdays |
| [Through the years](years.md) | A poster of one person with a photo for every year of their life |
| [Perpetual birthday calendar](perpetual.md) | Every birthday on its date, no weekdays or year: A4 pages or a one-page A3 poster |
| [User guide](user-guide.md) | Step by step with screenshots: people and groups, generating, reviewing, exporting |
| [Coming from Google Photos](google-photos.md) | No Immich yet? Move your photos from Google Photos (or folders) into Immich, then make the calendar |
| [Cards](cards-guide.md) | Photo playing cards, the Trump Cards game and Pairs: making a deck, fair stats, printing at home or with a card printer |
| [AI enhancements](ai-guide.md) | Optional: change chosen photos with AI (Gemini, OpenAI, FLUX or your own server), and what each allows |
| [ComfyUI](comfyui.md) | Optional: run the AI jobs on your own ComfyUI server, with built-in or imported workflows; AMD notes |

## Get it

- Image: `ghcr.io/welshstew/paper-folk:latest` (amd64 and arm64)
- Source and issues: [github.com/welshstew/paper-folk](https://github.com/welshstew/paper-folk)
- Releases: [github.com/welshstew/paper-folk/releases](https://github.com/welshstew/paper-folk/releases)

*The people in the screenshots are fictional and AI-generated.*
