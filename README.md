# Real-Time Notification & Messaging Service
**Real-Time Notification & Messaging Service** · Category: Backend (Backend)

> The source code is not published in this repository.

## Overview
Notification and messaging service: channels, subscriptions, direct messages and an inbox, delivered live over WebSocket.

## Highlights
- Live delivery over WebSocket, with an inbox for offline users
- Channels, subscriptions and direct messages
- Docker image, deployed on a free Render service

## Role
Backend Developer: design and build backend services and APIs, manage databases and caching, implement authentication and security, and optimize performance.

## Technologies
ASP.NET Core, SignalR, WebSockets, Redis Pub/Sub, RabbitMQ, Docker, Prometheus

Details in [TECHSTACK.md](./TECHSTACK.md).

## Running web service (`web/`)

The original repository is a design overview with no source code. The `web/` folder adds a working service for the same domain. It is a separate implementation (Python, FastAPI, SQLAlchemy) and is not the ASP.NET Core, SignalR, Redis or RabbitMQ stack in the overview. The connection-count and uptime figures in the overview were removed because they were never measured.

What it does:
- Anyone can create a user and gets a token (stored as a hash, shown once).
- Staff (with the `ADMIN_TOKEN`) create channels and publish notifications to a channel.
- Users subscribe to channels and send direct messages to other users.
- Every notification or message is stored in the recipient's inbox (with read/unread state). Users who are connected over WebSocket (`/ws?token=...`) also receive it live.
- Interactive API docs (Swagger) at `/docs`. Channels, users and messages start empty.

Measured locally (SQLite, in-process test client, 100 live WebSocket connections, one publish): median 23 ms until all 100 connections received it (max 27 ms over 15 publishes). This is not a load test and says nothing about 5,000 connections or production behavior.

What it does not include: SignalR, Redis backplane, RabbitMQ, circuit breakers, metrics, multi-instance delivery (live connections are held in the memory of one process; other instances would only deliver through the inbox), push to mobile, and any load or uptime testing.

Run locally with Docker:

```
cd web
docker build -t notify-service .
docker run -p 8000:8000 -e ADMIN_TOKEN=change-me-please notify-service
```

Set `DATABASE_URL` to use PostgreSQL; without it the service uses a local SQLite file. Tests: `cd web && python -m pytest tests`.
