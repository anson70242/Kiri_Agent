<div align="center">

# Kiri Agent

English | [简体中文](README.zh-CN.md)

**A live-stream footage assistant for clipping groups**

Downloads stream replays on its own, makes Chinese subtitles and a highlight table (路灯表), and helps you find the moments worth clipping.

[![CI](https://github.com/anson70242/Kiri_Agent/actions/workflows/ci.yml/badge.svg)](https://github.com/anson70242/Kiri_Agent/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.13%2B-blue)
[![License](https://img.shields.io/badge/license-AGPL--3.0-green)](LICENSE)

</div>

## 📖 Overview

Kiri Agent watches streamers' channels. When a stream ends, it downloads the replay, transcribes it into subtitles and translates them into Chinese.
It then builds a highlight table: the whole stream split into time segments, each saying what was talked about and whether it is worth clipping.
The results can be synced to an online spreadsheet and a cloud drive so the team can share the work. What gets clipped is still up to people.

## ✨ Features

- 📡 **Live monitoring**: checks regularly whether streamers on YouTube, Twitch or TwitCasting are live
- 🔔 **Notifications**: stream start, stream end and processing results go to Discord and QQ groups; each group picks its own streamers and kinds of message
- ⬇️ **Auto download**: replays and chat are downloaded when a stream ends; only each streamer's latest few are kept
- 💬 **Subtitles**: speech is transcribed into subtitles in the original language, then translated into Chinese; watch them side by side online or download SRT files
- 🏮 **Highlight table**: an LLM writes a topic summary and a score for each time segment, and chat activity marks the highlights
- 🖥️ **Web dashboard**: see who is live, browse replays and highlight tables, manage notifications and user accounts
- 📊 **Online spreadsheets**: highlight tables are uploaded to Tencent Docs, and a replay's download links can be logged in a sheet
- ☁️ **Cloud drive backup**: processed replays are zipped and kept on the Quark cloud drive for good, with a share link
- ⚡ **QQ flash transfer**: processed replays are sent through QQ's flash transfer (闪传), and the "all done" message gives its link, so editors in mainland China download faster
- 📁 **Group file filing**: files posted in a QQ group are saved into the matching cloud drive folder by their file names

## 🔄 How it works

```mermaid
flowchart LR
    A[Stream ends] --> B[Download replay and chat]
    B --> C[Transcribe subtitles]
    C --> D[Highlight table]
    C --> E[Translate into Chinese]
    D --> F[Upload to online sheet]
    E --> F
    F --> G[Cloud drive backup]
```

Each step is retried when it fails, and the results are reported on Discord.

## 🚀 Getting started

### Requirements

- Python 3.13+
- [uv](https://docs.astral.sh/uv/)
- ffmpeg

### Install

```sh
git clone https://github.com/anson70242/Kiri_Agent.git
cd Kiri_Agent
uv sync
cp .env.example .env    # then fill in the values you need
```

### Run

```sh
uv run -m backend.monitor.server
```

Then open <http://127.0.0.1:8770>.

Each step can also be run by hand, for example:

```sh
uv run -m backend.monitor --once      # check once who is live
uv run -m backend.downloader <url>    # download one replay and its chat
```

> Transcription needs a whisper service running on a GPU, and analysis and translation need an LLM key; both are set in the configuration.
> The other commands are in [docs/reference.md](docs/reference.md).

## 🖥️ Web pages

| Page | What it is for |
| --- | --- |
| Live status | Who is live and who has a waiting room open; add streamers and set each one's auto download, auto upload and drive backup |
| Replays | Downloaded replays and how far their processing is; play them online (with subtitles and chat), download the video, subtitles, highlight table or everything |
| Highlight tables | Each replay's highlight table, filtered by score and chat activity |
| Notifications | The state of the Discord and QQ bots; the streamers and kinds of message each QQ group subscribes to |
| Users | With sign-in turned on, admins manage accounts here |

## ⚙️ Configuration

| Where | What |
| --- | --- |
| `config.json` | Settings that can be committed: monitoring, notifications, LLM, transcription, download, upload, cloud drive and more |
| `.env` | Keys and tokens; see [.env.example](.env.example) |
| `data/` | Settings changed on the web pages and the running state; a deploy never touches this folder |

## 🗂️ Project layout

```
backend/     backend: monitoring, notifications, download, transcription, analysis, translation, upload, cloud drive
frontend/    web pages
services/    whisper transcription service
tests/       tests
docs/        documentation
```

## 🧪 Tests

```sh
uv run pytest                     # offline tests, skipping the slower stress tests
uv run pytest -m "not network"    # every offline test; this is what CI runs
uv run ruff check                 # lint
```

## 📦 Deployment

After a push to main, CI runs the tests and, when they pass, deploys to the server (Docker).
The web pages are only reachable on the private network by default; with sign-in turned on they can be served publicly over HTTPS.

Setting up a server and turning each feature on: [docs/deploy.md](docs/deploy.md) (in Chinese).

## 📚 Documentation

| Document | Contents |
| --- | --- |
| [docs/deploy.md](docs/deploy.md) | Server setup, deployment, day-to-day operation and turning features on (in Chinese) |
| [docs/reference.md](docs/reference.md) | How each feature works, in detail |
| [docs/monitor-limitations.md](docs/monitor-limitations.md) | What live monitoring cannot do (in Chinese) |
| [GLOSSARY.md](GLOSSARY.md) · [docs/adr/](docs/adr/) | The project's terms and design decisions |

## 📄 License

This project is released under [AGPL-3.0](LICENSE). You are free to use, modify and distribute it,
but if you offer a modified version to others as a network service, you must publish its source code too.

The prompts for highlight table analysis and translation are adapted from [AutoKiri](https://github.com/anson70242/AutoKiri), also AGPL-3.0.
