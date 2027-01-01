//! `sinew`: turn scene files into video, stills and proxy passes.
#![forbid(unsafe_code)]

use std::{
    io::Write,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::Arc,
    time::Instant,
};

use anyhow::{Context, Result, bail, ensure};
use clap::{Args, Parser, Subcommand, ValueEnum};
use sinew_core::{
    asset::Asset,
    body,
    control::Scene,
    head::Head,
    sim::{DT, Profile, Sim, Take},
};
use sinew_render::{Camera, Capture, Options, Pass, Renderer, open_device};

#[derive(Parser)]
#[command(version, about)]
struct Cli {
    /// Asset built by `task asset`. Defaults to assets/body.sinew for a scene with a `body` block, and to
    /// assets/head.sinew for any other.
    #[arg(long, global = true)]
    asset: Option<PathBuf>,
    #[command(subcommand)]
    command: Cmd,
}

#[derive(Subcommand)]
enum Cmd {
    /// Render a scene to an .mp4, or one frame to a .png.
    Render(RenderArgs),
    /// Print a fingerprint of the geometry, to compare against the browser build.
    Fingerprint { scene: PathBuf },
    /// Time the CPU work of the live profile.
    Bench { scene: PathBuf },
    /// List the channels of a scene's `body` block as JSON: name, unit, rest, min, max and meaning.
    Channels,
}

#[derive(Clone, Copy, ValueEnum)]
enum Quality {
    Video,
    Live,
}

#[derive(Args)]
struct RenderArgs {
    scene: PathBuf,
    /// `.mp4` for the whole scene, `.png` with --frame.
    #[arg(short, long)]
    out: PathBuf,
    /// Render only this frame.
    #[arg(long)]
    frame: Option<usize>,
    /// Frame rate to export at. Defaults to the scene's own.
    #[arg(long, value_parser = clap::value_parser!(u32).range(1..=120))]
    fps: Option<u32>,
    /// First frame to write.
    #[arg(long, default_value_t = 0)]
    start: usize,
    /// How many frames to write. Defaults to the rest of the scene.
    #[arg(long)]
    count: Option<usize>,
    /// beauty, depth, normal or id.
    #[arg(long, default_value = "beauty")]
    pass: Pass,
    /// Leave out scalp hair and brows, for a video model that takes them from a photograph.
    #[arg(long)]
    bare: bool,
    #[arg(long, value_enum, default_value = "video")]
    quality: Quality,
    #[arg(long, default_value_t = 1280)]
    width: u32,
    #[arg(long, default_value_t = 720)]
    height: u32,
    /// Render at this multiple of the size, then average down.
    #[arg(long, default_value_t = 2, value_parser = clap::value_parser!(u32).range(1..=4))]
    supersample: u32,
}

fn load(asset: Option<&Path>, scene: &Path) -> Result<(Arc<Head>, Scene)> {
    let text = std::fs::read_to_string(scene).with_context(|| format!("cannot read {}", scene.display()))?;
    let scene = Scene::parse(&text)?;
    let usual = if scene.body.is_some() { "assets/body.sinew" } else { "assets/head.sinew" };
    let asset = asset.unwrap_or(Path::new(usual));
    let bytes = std::fs::read(asset)
        .with_context(|| format!("cannot read {}; build it with `task asset`", asset.display()))?;
    let asset = Asset::parse(&bytes)?;
    scene.suits(&asset)?;
    let head = Head::new(Arc::new(asset), &scene.identity);
    Ok((Arc::new(head), scene))
}

fn render(asset: Option<&Path>, a: &RenderArgs) -> Result<()> {
    ensure!(a.width.is_multiple_of(2) && a.height.is_multiple_of(2), "width and height must be even");
    let (head, mut scene) = load(asset, &a.scene)?;
    let fps = a.fps.unwrap_or(scene.fps);
    let total = (scene.duration * fps as f32).round() as usize;
    let first = a.frame.unwrap_or(a.start);
    ensure!(first < total, "the scene has only {total} frames at {fps} fps");
    let end = if a.frame.is_some() { first + 1 } else { a.count.map_or(total, |n| (first + n).min(total)) };
    ensure!(end > first, "--count must be at least 1");
    scene.duration = end as f32 / fps as f32;
    let profile = match a.quality {
        Quality::Video => Profile::VIDEO,
        Quality::Live => Profile::LIVE,
    };
    let start = Instant::now();
    let take = Take::bake_at(head.clone(), &scene, profile, fps)?;
    eprintln!("simulated {} frames in {:.1?}", take.len(), start.elapsed());

    let instance = wgpu::Instance::new(wgpu::InstanceDescriptor::new_without_display_handle_from_env());
    let (adapter, device, queue) =
        pollster::block_on(open_device(&instance, None)).map_err(anyhow::Error::msg)?;
    eprintln!("rendering on {}", adapter.get_info().name);
    let options = Options {
        width: a.width,
        height: a.height,
        supersample: a.supersample,
        shadow_size: 3072,
        hair_color: scene.hair.color,
        bare: a.bare,
    };
    let mut renderer = Renderer::new(&device, &queue, Capture::FORMAT, &head, &take.hair, options);
    let capture = Capture::new(&device, a.width, a.height);
    let mut pixels = vec![];
    let mut shoot = |n: usize| -> Result<Vec<u8>> {
        let t = n as f32 / fps as f32;
        let camera = Camera { aim: scene.aim(t), ..scene.camera(t).into() };
        renderer.draw(&take.frame(n), camera, a.pass, &capture.view, |enc| capture.copy(enc));
        capture.read(&mut pixels).map_err(anyhow::Error::msg)?;
        Ok(std::mem::take(&mut pixels))
    };
    if let Some(dir) = a.out.parent().filter(|d| !d.as_os_str().is_empty()) {
        std::fs::create_dir_all(dir)?;
    }

    if let Some(f) = a.frame {
        let mut e = png::Encoder::new(std::fs::File::create(&a.out)?, a.width, a.height);
        e.set_color(png::ColorType::Rgba);
        e.set_depth(png::BitDepth::Eight);
        e.write_header()?.write_image_data(&shoot(f)?)?;
    } else {
        ensure!(a.out.extension().is_some_and(|e| e == "mp4"), "use an .mp4 output, or --frame N for a .png");
        let mut ffmpeg = Command::new("ffmpeg")
            .args(["-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba"])
            .args(["-s", &format!("{}x{}", a.width, a.height), "-r", &fps.to_string(), "-i", "-"])
            .args(["-vf", "scale=out_color_matrix=bt709:out_range=tv", "-pix_fmt", "yuv420p"])
            .args(["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "iec61966-2-1"])
            .args(["-c:v", "libx264", "-crf", "16", "-preset", "medium", "-movflags", "+faststart"])
            .arg(&a.out)
            .stdin(Stdio::piped())
            .spawn()
            .context("cannot start ffmpeg; is it installed?")?;
        let mut pipe = ffmpeg.stdin.take().context("ffmpeg closed its input")?;
        for n in first..take.len() {
            pipe.write_all(&shoot(n)?).context("ffmpeg stopped early")?;
            if n % 30 == 29 {
                eprintln!("frame {}/{}", n + 1, take.len());
            }
        }
        drop(pipe);
        if !ffmpeg.wait()?.success() {
            bail!("ffmpeg failed");
        }
    }
    eprintln!("wrote {} in {:.1?}", a.out.display(), start.elapsed());
    Ok(())
}

fn main() -> Result<()> {
    let cli = Cli::parse();
    let asset = cli.asset.as_deref();
    match &cli.command {
        Cmd::Render(a) => render(asset, a),
        Cmd::Fingerprint { scene } => {
            let (head, scene) = load(asset, scene)?;
            println!("{:016x}", sinew_core::sim::fingerprint(head, &scene));
            Ok(())
        }
        Cmd::Channels => {
            let all: Vec<_> = body::channels()
                .map(|(name, c)| {
                    serde_json::json!({
                        "name": name, "unit": c.unit, "rest": c.rest, "min": c.min, "max": c.max, "about": c.about
                    })
                })
                .collect();
            println!("{}", serde_json::to_string_pretty(&all)?);
            Ok(())
        }
        Cmd::Bench { scene } => {
            let (head, scene) = load(asset, scene)?;
            let mut sim = Sim::new(head, &scene.hair, Profile::LIVE);
            sim.preroll(&scene.controls(0.0));
            let ticks = (scene.duration / DT) as usize;
            let start = Instant::now();
            for t in 0..ticks {
                sim.step(&scene.controls(t as f32 * DT));
            }
            let ms = start.elapsed().as_secs_f64() * 1000.0 / ticks as f64;
            println!("{ms:.2} ms per tick, {:.2} ms of a 16.67 ms frame at 60 fps", ms * 2.0);
            Ok(())
        }
    }
}
