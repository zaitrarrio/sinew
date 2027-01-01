//! Browser bindings: the live character on a WebGPU canvas.
#![cfg(target_arch = "wasm32")]

use std::sync::{
    Arc, Mutex,
    atomic::{AtomicU32, Ordering},
};

use sinew_core::{asset::Asset, control::Scene, head::Head, live::Live, muscles, sim};
use sinew_render::{Camera, Capture, Options, Pass, Renderer, open_device};
use wasm_bindgen::prelude::*;
use web_sys::HtmlCanvasElement;

fn js(e: impl std::fmt::Display) -> JsError {
    JsError::new(&e.to_string())
}

#[wasm_bindgen(start)]
pub fn start() {
    console_error_panic_hook::set_once();
}

/// Every muscle name, left and right listed separately.
#[wasm_bindgen]
pub fn muscle_names() -> Vec<String> {
    muscles::names().collect()
}

/// Same fingerprint as `sinew fingerprint`; the two must match (test T9).
#[wasm_bindgen]
pub fn fingerprint(asset: &[u8], scene: &str) -> Result<String, JsError> {
    let scene = Scene::parse(scene).map_err(js)?;
    let asset = Asset::parse(asset).map_err(js)?;
    scene.suits(&asset).map_err(js)?;
    let head = Head::new(Arc::new(asset), &scene.identity);
    Ok(format!("{:016x}", sim::fingerprint(Arc::new(head), &scene)))
}

#[wasm_bindgen]
pub struct Avatar {
    live: Live,
    scene: Scene,
    device: wgpu::Device,
    queue: wgpu::Queue,
    surface: wgpu::Surface<'static>,
    config: wgpu::SurfaceConfiguration,
    renderer: Renderer,
    camera: Camera,
    /// Frames handed to the GPU that it has not finished.
    in_flight: Arc<AtomicU32>,
    /// First error reported by the GPU, which arrives after the call that caused it.
    fault: Arc<Mutex<Option<String>>>,
}

/// Submitting faster than the GPU can draw only adds delay.
const MAX_IN_FLIGHT: u32 = 2;

#[wasm_bindgen]
impl Avatar {
    /// Fails if the browser has no WebGPU.
    pub async fn create(canvas: HtmlCanvasElement, asset: Vec<u8>, scene: String) -> Result<Avatar, JsError> {
        let scene = Scene::parse(&scene).map_err(js)?;
        let asset = Asset::parse(&asset).map_err(js)?;
        scene.suits(&asset).map_err(js)?;
        let head = Arc::new(Head::new(Arc::new(asset), &scene.identity));
        let (width, height) = (canvas.width().max(2), canvas.height().max(2));
        let mut desc = wgpu::InstanceDescriptor::new_without_display_handle();
        desc.backends = wgpu::Backends::BROWSER_WEBGPU;
        let instance = wgpu::Instance::new(desc);
        let surface = instance.create_surface(wgpu::SurfaceTarget::Canvas(canvas)).map_err(js)?;
        let (adapter, device, queue) = open_device(&instance, Some(&surface)).await.map_err(js)?;
        let fault = Arc::<Mutex<Option<String>>>::default();
        let note = fault.clone();
        device.on_uncaptured_error(Arc::new(move |e: wgpu::Error| {
            if let Ok(mut f) = note.lock() {
                f.get_or_insert_with(|| e.to_string());
            }
        }));
        let mut config = surface
            .get_default_config(&adapter, width, height)
            .ok_or_else(|| JsError::new("this GPU cannot draw to the page"))?;
        // The shader writes display values itself.
        config.format = config.format.remove_srgb_suffix();
        surface.configure(&device, &config);
        let live = Live::new(head.clone(), &scene.hair);
        let options = Options {
            width,
            height,
            supersample: 1,
            shadow_size: 2048,
            hair_color: scene.hair.color,
            bare: false,
        };
        let renderer = Renderer::new(&device, &queue, config.format, &head, live.hair(), options);
        let camera = Camera::from([0.0, 0.0, 68.0]);
        Ok(Avatar {
            live,
            scene,
            device,
            queue,
            surface,
            config,
            renderer,
            camera,
            in_flight: Arc::default(),
            fault,
        })
    }

    /// Apply a JSON control patch.
    pub fn control(&mut self, json: &str) -> Result<(), JsError> {
        self.live.control(json).map_err(js)
    }
    pub fn play(&mut self) {
        self.live.play(self.scene.clone());
    }
    pub fn set_idle(&mut self, on: bool) {
        self.live.idle = on;
    }
    pub fn set_camera(&mut self, orbit: f32, elevation: f32, distance: f32) {
        self.camera = Camera::from([orbit, elevation, distance]);
    }

    pub fn resize(&mut self, width: u32, height: u32) {
        (self.config.width, self.config.height) = (width.max(2), height.max(2));
        self.surface.configure(&self.device, &self.config);
        self.renderer.resize(self.config.width, self.config.height);
    }

    /// Advance by `seconds`.
    pub fn simulate(&mut self, seconds: f64) {
        self.live.advance(seconds);
    }

    /// Draw the current state off screen. Resolves to RGBA bytes at the canvas size.
    pub fn still(&mut self) -> js_sys::Promise {
        let (format, w, h) = (self.config.format, self.config.width, self.config.height);
        let capture = Capture::with_format(&self.device, format, w, h);
        self.renderer
            .draw(self.live.frame(), self.camera, Pass::Beauty, &capture.view, |enc| capture.copy(enc));
        wasm_bindgen_futures::future_to_promise(async move {
            let mut pixels = capture.read_async().await.map_err(|e| JsValue::from(js(e)))?;
            if format == wgpu::TextureFormat::Bgra8Unorm {
                pixels.as_chunks_mut::<4>().0.iter_mut().for_each(|p| p.swap(0, 2));
            }
            Ok(js_sys::Uint8ClampedArray::from(&pixels[..]).into())
        })
    }

    /// Draw the current state to the canvas. Returns false if the GPU is still busy.
    pub fn draw(&mut self) -> Result<bool, JsError> {
        use wgpu::CurrentSurfaceTexture as T;
        if let Some(e) = self.fault.lock().ok().and_then(|mut f| f.take()) {
            return Err(JsError::new(&format!("The GPU reported an error: {e}")));
        }
        if self.in_flight.load(Ordering::Relaxed) >= MAX_IN_FLIGHT {
            return Ok(false);
        }
        let picture = match self.surface.get_current_texture() {
            T::Success(t) | T::Suboptimal(t) => t,
            T::Timeout | T::Occluded => return Ok(false),
            T::Outdated | T::Lost => {
                self.surface.configure(&self.device, &self.config);
                return Ok(false);
            }
            T::Validation => return Err(JsError::new("the canvas could not be drawn to")),
        };
        let view = picture.texture.create_view(&Default::default());
        self.renderer.draw(self.live.frame(), self.camera, Pass::Beauty, &view, |_| {});
        self.queue.present(picture);
        self.in_flight.fetch_add(1, Ordering::Relaxed);
        let done = self.in_flight.clone();
        self.queue.on_submitted_work_done(move || {
            done.fetch_sub(1, Ordering::Relaxed);
        });
        Ok(true)
    }
}
