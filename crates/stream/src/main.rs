//! `sinew-stream`: render live avatars on this machine and stream them as H.264.
#![forbid(unsafe_code)]

mod h264;
mod session;

use std::{
    net::SocketAddr,
    path::PathBuf,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
        mpsc,
    },
    time::Duration,
};

use anyhow::{Context, Result, ensure};
use axum::{
    Router,
    extract::{
        State, WebSocketUpgrade,
        ws::{Message as Ws, WebSocket},
    },
    http::{HeaderMap, HeaderName, HeaderValue, StatusCode, header},
    response::{IntoResponse, Response},
    routing::get,
};
use clap::Parser;
use futures_util::{SinkExt, StreamExt};
use serde::Deserialize;
use sinew_core::{
    asset::Asset,
    control::{Controls, Scene},
    hair::Hair,
    head::Head,
    sim::Profile,
};
use sinew_render::Camera;
use subtle::ConstantTimeEq;
use tokio::{
    signal::unix::{SignalKind, signal},
    sync::{OwnedSemaphorePermit, Semaphore, watch},
};
use tower_http::{services::ServeDir, set_header::SetResponseHeaderLayer};

use session::{Message, Stage};

#[derive(Parser)]
#[command(version, about)]
struct Config {
    #[arg(long, env = "SINEW_LISTEN", default_value = "127.0.0.1:8080")]
    listen: SocketAddr,
    #[arg(long, env = "SINEW_ASSET", default_value = "assets/head.sinew")]
    asset: PathBuf,
    #[arg(long, env = "SINEW_SCENE", default_value = "scenes/hello.json")]
    scene: PathBuf,
    /// Built web client to serve.
    #[arg(long, env = "SINEW_WEB", default_value = "web/dist")]
    web: PathBuf,
    /// Shared secret that clients must send first. Required unless listening on loopback.
    #[arg(long, env = "SINEW_TOKEN", default_value = "", hide_env_values = true)]
    token: String,
    /// Extra browser origin allowed to connect, such as https://app.example.com.
    #[arg(long, env = "SINEW_ORIGIN", default_value = "")]
    origin: String,
    /// h264_nvenc on NVIDIA GPUs, libx264 elsewhere.
    #[arg(long, env = "SINEW_ENCODER", default_value = "libx264")]
    encoder: String,
    #[arg(long, env = "SINEW_WIDTH", default_value_t = 1280)]
    width: u32,
    #[arg(long, env = "SINEW_HEIGHT", default_value_t = 720)]
    height: u32,
    #[arg(long, env = "SINEW_FPS", default_value_t = 60)]
    fps: u32,
    #[arg(long, env = "SINEW_BITRATE_KBPS", default_value_t = 8000)]
    bitrate_kbps: u32,
    #[arg(long, env = "SINEW_MAX_SESSIONS", default_value_t = 4)]
    max_sessions: usize,
}

struct App {
    stage: Stage,
    token: String,
    origin: String,
    slots: Arc<Semaphore>,
    /// Becomes true when the server is shutting down.
    closing: watch::Receiver<bool>,
}

/// Messages from the browser.
#[derive(Deserialize)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
enum Incoming {
    Hello {
        #[serde(default)]
        token: String,
    },
    Control {
        patch: serde_json::Value,
    },
    Camera {
        orbit: f32,
        elevation: f32,
        distance: f32,
    },
    Idle {
        on: bool,
    },
    Play,
}

/// Browsers send cookies and reach localhost from any site, so check where the page came from.
fn allowed_origin(headers: &HeaderMap, extra: &str) -> bool {
    let Some(origin) = headers.get(header::ORIGIN) else {
        return true;
    }; // not a browser
    let (Ok(origin), Some(Ok(host))) = (origin.to_str(), headers.get(header::HOST).map(|h| h.to_str()))
    else {
        return false;
    };
    (!extra.is_empty() && origin == extra) || origin.split_once("://").is_some_and(|(_, o)| o == host)
}

async fn socket(State(app): State<Arc<App>>, headers: HeaderMap, upgrade: WebSocketUpgrade) -> Response {
    if !allowed_origin(&headers, &app.origin) {
        return (StatusCode::FORBIDDEN, "origin not allowed").into_response();
    }
    let Ok(slot) = app.slots.clone().try_acquire_owned() else {
        return (StatusCode::SERVICE_UNAVAILABLE, "all sessions are in use").into_response();
    };
    upgrade.max_message_size(16 << 10).on_upgrade(move |ws| async move {
        if let Err(e) = serve(app, ws, slot).await {
            tracing::warn!("session ended: {e:#}");
        }
    })
}

fn problem(text: impl std::fmt::Display) -> Ws {
    Ws::Text(serde_json::json!({ "type": "error", "message": text.to_string() }).to_string().into())
}

async fn serve(app: Arc<App>, mut ws: WebSocket, slot: OwnedSemaphorePermit) -> Result<()> {
    let hello = tokio::time::timeout(Duration::from_secs(5), ws.recv()).await.context("no greeting")?;
    let ok = match hello {
        Some(Ok(Ws::Text(t))) => matches!(
            serde_json::from_str(&t),
            Ok(Incoming::Hello { token }) if bool::from(token.as_bytes().ct_eq(app.token.as_bytes()))
        ),
        _ => false,
    };
    if !ok {
        ws.send(problem("wrong or missing token")).await?;
        return Ok(());
    }
    let s = &app.stage;
    let ready = serde_json::json!({
        "type": "ready", "width": s.size[0], "height": s.size[1], "fps": s.fps,
    });
    ws.send(Ws::Text(ready.to_string().into())).await?;

    let (to_session, inbox) = mpsc::sync_channel(64);
    let (video, mut units) = tokio::sync::mpsc::channel::<Vec<u8>>(3);
    let stop = Arc::new(AtomicBool::new(false));
    let worker = {
        let (app, stop) = (app.clone(), stop.clone());
        tokio::task::spawn_blocking(move || {
            // Hold the slot until the GPU work has really finished.
            let _slot = slot;
            session::run(&app.stage, inbox, video, &stop)
        })
    };

    let (mut tx, mut rx) = ws.split();
    // Validate against a scratch copy, so the viewer hears about mistakes and the session never does.
    let mut scratch = Controls::default();
    let mut closing = app.closing.clone();
    let result: Result<()> = async {
        loop {
            tokio::select! {
                () = async { drop(closing.wait_for(|c| *c).await) } => return Ok(()),
                unit = units.recv() => match unit {
                    Some(u) => {
                        // One flag byte, then the access unit.
                        let mut m = Vec::with_capacity(u.len() + 1);
                        m.push(u8::from(h264::is_key(&u)));
                        m.extend_from_slice(&u);
                        tx.send(Ws::Binary(m.into())).await?;
                    }
                    None => return Ok(()),
                },
                message = rx.next() => {
                    let text = match message {
                        Some(Ok(Ws::Text(t))) => t,
                        Some(Ok(Ws::Close(_))) | None => return Ok(()),
                        Some(Ok(_)) => continue,
                        Some(Err(e)) => return Err(e.into()),
                    };
                    let next = match serde_json::from_str::<Incoming>(&text) {
                        Ok(Incoming::Control { patch }) => {
                            let json = patch.to_string();
                            match scratch.merge_json(&json) {
                                Ok(()) => Message::Control(json),
                                Err(e) => { tx.send(problem(e)).await?; continue }
                            }
                        }
                        Ok(Incoming::Camera { orbit, elevation, distance })
                            if [orbit, elevation, distance].iter().all(|x| x.is_finite()) =>
                        {
                            Message::Camera(Camera::from([
                                orbit % 360.0,
                                elevation.clamp(-30.0, 45.0),
                                distance.clamp(30.0, 160.0),
                            ]))
                        }
                        Ok(Incoming::Idle { on }) => Message::Idle(on),
                        Ok(Incoming::Play) => Message::Play,
                        Ok(_) => continue,
                        Err(e) => { tx.send(problem(e)).await?; continue }
                    };
                    // A full inbox means the renderer is behind; newer controls will follow.
                    let _ = to_session.try_send(next);
                }
            }
        }
    }
    .await;
    stop.store(true, Ordering::Relaxed);
    drop(units);
    worker.await.context("the render thread crashed")??;
    result
}

#[tokio::main]
async fn main() -> Result<()> {
    tracing_subscriber::fmt().init();
    let c = Config::parse();
    ensure!(
        c.listen.ip().is_loopback() || c.token.len() >= 16,
        "set SINEW_TOKEN to at least 16 characters before listening on {}",
        c.listen
    );
    ensure!(c.width.is_multiple_of(2) && c.height.is_multiple_of(2), "width and height must be even");
    ensure!((1..=120).contains(&c.fps), "fps must be between 1 and 120");
    ensure!(["libx264", "h264_nvenc"].contains(&c.encoder.as_str()), "encoder must be libx264 or h264_nvenc");

    let bytes = std::fs::read(&c.asset)
        .with_context(|| format!("cannot read {}; build it with `task asset`", c.asset.display()))?;
    let demo = Scene::parse(&std::fs::read_to_string(&c.scene).context("cannot read the scene")?)?;
    let asset = Asset::parse(&bytes)?;
    demo.suits(&asset)?;
    let head = Arc::new(Head::new(Arc::new(asset), &demo.identity));
    let hair = Arc::new(Hair::new(&head, &demo.hair, Profile::LIVE));
    let instance = wgpu::Instance::new(wgpu::InstanceDescriptor::new_without_display_handle_from_env());
    let (adapter, device, queue) =
        sinew_render::open_device(&instance, None).await.map_err(anyhow::Error::msg)?;
    tracing::info!("rendering on {}", adapter.get_info().name);

    let (close, closing) = watch::channel(false);
    let mut term = signal(SignalKind::terminate())?;
    let app = Arc::new(App {
        closing,
        stage: Stage {
            device,
            queue,
            head,
            hair,
            demo,
            encoder: c.encoder,
            size: [c.width, c.height],
            fps: c.fps,
            bitrate_kbps: c.bitrate_kbps,
        },
        token: c.token,
        origin: c.origin,
        slots: Arc::new(Semaphore::new(c.max_sessions)),
    });
    let nosniff = SetResponseHeaderLayer::overriding(
        HeaderName::from_static("x-content-type-options"),
        HeaderValue::from_static("nosniff"),
    );
    let router = Router::new()
        .route("/healthz", get(|| async { "ok" }))
        .route("/stream", get(socket))
        .fallback_service(ServeDir::new(&c.web))
        .layer(nosniff)
        .with_state(app);
    let listener = tokio::net::TcpListener::bind(c.listen).await?;
    tracing::info!("listening on http://{}", c.listen);
    axum::serve(listener, router)
        .with_graceful_shutdown(async move {
            tokio::select! {
                _ = tokio::signal::ctrl_c() => {}
                _ = term.recv() => {}
            }
            tracing::info!("shutting down");
            close.send_replace(true);
        })
        .await?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_our_own_pages_may_connect() {
        let headers = |origin: &'static str| {
            let mut h = HeaderMap::new();
            h.insert(header::HOST, HeaderValue::from_static("localhost:8080"));
            h.insert(header::ORIGIN, HeaderValue::from_static(origin));
            h
        };
        assert!(allowed_origin(&headers("http://localhost:8080"), ""));
        assert!(!allowed_origin(&headers("https://evil.example"), ""));
        assert!(!allowed_origin(&headers("null"), ""));
        assert!(allowed_origin(&headers("https://app.example.com"), "https://app.example.com"));
        assert!(allowed_origin(&HeaderMap::new(), ""));
    }
}
