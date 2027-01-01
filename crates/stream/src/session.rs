//! One viewer's character: simulate, render, encode.
use std::{
    io::{Read, Write},
    process::{Child, Command, Stdio},
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
        mpsc,
    },
    thread,
    time::{Duration, Instant},
};

use anyhow::{Context, Result, anyhow};
use sinew_core::{control::Scene, hair::Hair, head::Head, live::Live};
use sinew_render::{Camera, Capture, Options, Pass, Renderer};
use tokio::sync::mpsc::Sender;

use crate::h264::Splitter;

/// Everything sessions share.
pub struct Stage {
    pub device: wgpu::Device,
    pub queue: wgpu::Queue,
    pub head: Arc<Head>,
    pub hair: Arc<Hair>,
    pub demo: Scene,
    pub encoder: String,
    pub size: [u32; 2],
    pub fps: u32,
    pub bitrate_kbps: u32,
}

pub enum Message {
    Control(String),
    Play,
    Idle(bool),
    Camera(Camera),
}

/// Kills the encoder when the session ends, however it ends.
struct Encoder(Child);
impl Drop for Encoder {
    fn drop(&mut self) {
        // Both fail only if ffmpeg has already exited.
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn encoder(stage: &Stage) -> Result<Encoder> {
    let [w, h] = stage.size;
    let (fps, rate) = (stage.fps.to_string(), format!("{}k", stage.bitrate_kbps));
    let mut c = Command::new("ffmpeg");
    c.args([
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgba",
        "-s",
        &format!("{w}x{h}"),
        "-r",
        &fps,
    ]);
    c.args(["-i", "-", "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-pix_fmt", "yuv420p"]);
    c.args(["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "iec61966-2-1"]);
    c.args(["-c:v", &stage.encoder, "-b:v", &rate, "-maxrate", &rate, "-bufsize", &rate, "-bf", "0"]);
    // A key frame every two seconds lets a decoder recover.
    c.args(["-g", &(stage.fps * 2).to_string()]);
    match stage.encoder.as_str() {
        "h264_nvenc" => {
            c.args(["-preset", "p3", "-tune", "ull", "-aud", "1", "-forced-idr", "1", "-delay", "0"])
        }
        _ => {
            c.args(["-preset", "ultrafast", "-tune", "zerolatency", "-x264-params", "aud=1:sliced-threads=0"])
        }
    };
    c.args(["-flush_packets", "1", "-f", "h264", "-"]);
    let child = c
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .spawn()
        .context("cannot start ffmpeg; is it installed?")?;
    Ok(Encoder(child))
}

/// Run until `stop` is set or the viewer goes away. Blocking; call from its own thread.
pub fn run(
    stage: &Stage,
    inbox: mpsc::Receiver<Message>,
    video: Sender<Vec<u8>>,
    stop: &AtomicBool,
) -> Result<()> {
    let [width, height] = stage.size;
    let options = Options {
        width,
        height,
        supersample: 1,
        shadow_size: 2048,
        hair_color: stage.demo.hair.color,
        bare: false,
    };
    let mut live = Live::with_hair(stage.head.clone(), stage.hair.clone());
    let mut renderer =
        Renderer::new(&stage.device, &stage.queue, Capture::FORMAT, &stage.head, live.hair(), options);
    let capture = Capture::new(&stage.device, width, height);
    let mut encoder = encoder(stage)?;
    let mut input = encoder.0.stdin.take().context("ffmpeg has no input")?;
    let mut output = encoder.0.stdout.take().context("ffmpeg has no output")?;

    let reader = thread::spawn(move || -> Result<()> {
        let (mut split, mut chunk) = (Splitter::default(), vec![0u8; 64 << 10]);
        let mut watched = true;
        loop {
            let n = output.read(&mut chunk)?;
            if n == 0 {
                return Ok(());
            }
            for unit in split.push(&chunk[..n]).map_err(|e| anyhow!(e))? {
                // Blocks when the viewer is slow, which stalls ffmpeg and then the renderer.
                // Once the viewer has gone, keep draining so that ffmpeg can finish quietly.
                watched = watched && video.blocking_send(unit).is_ok();
            }
        }
    });

    let period = Duration::from_secs(1) / stage.fps;
    let (mut last, mut next) = (Instant::now(), Instant::now());
    let mut camera = Camera { orbit: 0.0, elevation: 0.0, distance: 68.0 };
    let mut pixels = vec![];
    while !stop.load(Ordering::Relaxed) && !reader.is_finished() {
        for c in inbox.try_iter() {
            match c {
                // The socket task has already checked that this parses.
                Message::Control(json) => live.control(&json)?,
                Message::Play => live.play(stage.demo.clone()),
                Message::Idle(on) => live.idle = on,
                Message::Camera(c) => camera = c,
            }
        }
        let now = Instant::now();
        live.advance((now - last).as_secs_f64());
        last = now;
        renderer.draw(live.frame(), camera, Pass::Beauty, &capture.view, |enc| capture.copy(enc));
        capture.read(&mut pixels).map_err(|e| anyhow!(e))?;
        if input.write_all(&pixels).is_err() {
            break; // ffmpeg stopped; its own message is on stderr
        }
        next += period;
        match next.checked_duration_since(Instant::now()) {
            Some(wait) => thread::sleep(wait),
            None => next = Instant::now(), // behind schedule: skip ahead instead of queueing
        }
    }
    drop(input);
    drop(encoder);
    reader.join().map_err(|_| anyhow!("the video reader crashed"))?
}
