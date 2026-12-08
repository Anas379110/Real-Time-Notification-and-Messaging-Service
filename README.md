# Real-Time Notification & Messaging Service
**Real-Time Notification & Messaging Service** · Category: Backend (Backend)

> The source code is not published in this repository.

## Overview
Notification and messaging service: channels, subscriptions, direct messages and an inbox with read state. Live delivery works locally over an in-process WebSocket; on the hosted instance the Ably transport was failing (account on MAU pricing rejects basic-auth publish and old SDKs) and has been fixed and verified end to end against the production Ably account; the hosted instance runs the fixed code once the next deployment is applied (see the hosted-instance section).

## Highlights
- Live delivery over WebSocket in local mode, with an inbox for offline users
- Channels, subscriptions and direct messages
- Docker image, deployed on a free host. The hosted instance is configured to publish through Ably's free plan (no card, 500 concurrent connections, 6M messages a month); delivery through Ably is verified end to end with the fixed code (details below) and the hosted instance is being redeployed with it. The API runs as plain HTTP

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
- Every notification or message is stored in the recipient's inbox (with read/unread state); this is verified in production. Connected users are also meant to receive it live. Two transports: with `ABLY_API_KEY` set, the service publishes to a per-user Ably channel and browsers subscribe directly with a short-lived JWT from `/api/realtime/token` (limited to subscribing to their own channel). **Status (measured Dec 8, 2026): the account is on MAU pricing, which rejects basic-auth publish (error 40161) and old SDKs (40168). The fix publishes per channel with a short-lived token (clientId notify-server) and was verified end to end against the production Ably account with this repository's own code: publish returned 201 and a subscriber holding a JWT from this service's `make_token` received the message over Ably's SSE endpoint. Redeployment of the hosted instance with this fix is pending host deploy quota.** Without it, an in-process WebSocket (`/ws?token=...`) is used, single instance only.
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

## Hosted instance

Live: https://notify-messaging-dd7ab.containers.snapdeploy.app (SnapDeploy free plan, PostgreSQL on Neon; Ably live delivery fixed and verified against the production Ably account, hosted redeploy pending deploy quota).

Checked on the hosted instance: `/health` returns `status: ok` with `live_transport: ably`, `/api/inbox` and `/api/realtime/token` return 401 without a user token, the page returns 200.

Limits of the free host: the container sleeps after 15 minutes without traffic and wakes in about a minute on the next visit, the plan allows 100 running hours a month, and deploys are limited to 5 per 12 hours. The hosted instance runs from a Python zip upload (same `app/`, `requirements.txt` and start command as the Dockerfile) because the free host builds from an upload, not from this repo's Dockerfile; the Dockerfile is the supported way to run it elsewhere.
