# ADR-004: Stream server-rendered avatars as H.264 over WebSocket

**Status:** Accepted · **Date:** 2026-12-27

## Context
The server path must work behind ordinary HTTP proxies and use NVENC when present.

## Decision
One WebSocket per session: JSON controls up, one H.264 access unit per binary message down. The browser
decodes with WebCodecs. The server renders each session in its own thread and drops frames rather than queueing.

## Alternatives considered
- **WebRTC:** better on lossy networks, but needs signalling, TURN and an SFU. The upgrade path if loss matters.
- **HLS or DASH:** seconds of latency. Rejected.

## Consequences
- Packet loss causes stalls (TCP). Use on good networks until WebRTC is added.
- The access token is sent in the first message, never in the URL.
