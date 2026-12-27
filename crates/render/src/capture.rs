//! Reading finished pictures back to memory.
use std::{
    future::poll_fn,
    sync::{Arc, Mutex, mpsc},
    task::{Poll, Waker},
};

pub const FORMAT: wgpu::TextureFormat = wgpu::TextureFormat::Rgba8Unorm;

/// An offscreen RGBA target with a readback buffer.
pub struct Capture {
    device: wgpu::Device,
    texture: wgpu::Texture,
    pub view: wgpu::TextureView,
    buffer: wgpu::Buffer,
    size: [u32; 2],
    stride: u32,
}

impl Capture {
    pub const FORMAT: wgpu::TextureFormat = FORMAT;

    pub fn new(device: &wgpu::Device, width: u32, height: u32) -> Capture {
        Capture::with_format(device, FORMAT, width, height)
    }

    /// `format` must be `Rgba8Unorm` or `Bgra8Unorm`; pixels are returned in its order.
    pub fn with_format(
        device: &wgpu::Device,
        format: wgpu::TextureFormat,
        width: u32,
        height: u32,
    ) -> Capture {
        let texture = device.create_texture(&wgpu::TextureDescriptor {
            label: Some("capture"),
            size: wgpu::Extent3d { width, height, depth_or_array_layers: 1 },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format,
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT | wgpu::TextureUsages::COPY_SRC,
            view_formats: &[],
            texture_binding_view_dimension: None,
        });
        let stride = (width * 4).next_multiple_of(wgpu::COPY_BYTES_PER_ROW_ALIGNMENT);
        let buffer = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("readback"),
            size: u64::from(stride) * u64::from(height),
            usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
            mapped_at_creation: false,
        });
        Capture {
            view: texture.create_view(&Default::default()),
            device: device.clone(),
            texture,
            buffer,
            size: [width, height],
            stride,
        }
    }

    /// Record the copy to memory. Pass this as `finish` to [`crate::Renderer::draw`].
    pub fn copy(&self, enc: &mut wgpu::CommandEncoder) {
        enc.copy_texture_to_buffer(
            self.texture.as_image_copy(),
            wgpu::TexelCopyBufferInfo {
                buffer: &self.buffer,
                layout: wgpu::TexelCopyBufferLayout {
                    offset: 0,
                    bytes_per_row: Some(self.stride),
                    rows_per_image: None,
                },
            },
            wgpu::Extent3d { width: self.size[0], height: self.size[1], depth_or_array_layers: 1 },
        );
    }

    /// Wait for the GPU and return tightly packed RGBA rows. Native targets only.
    pub fn read(&self, out: &mut Vec<u8>) -> Result<(), String> {
        let (tx, rx) = mpsc::channel();
        self.buffer.map_async(wgpu::MapMode::Read, .., move |r| {
            // The receiver only goes away if this function already returned an error.
            let _ = tx.send(r);
        });
        self.device
            .poll(wgpu::PollType::Wait { submission_index: None, timeout: None })
            .map_err(|e| format!("the GPU stopped responding: {e}"))?;
        rx.recv().map_err(|e| e.to_string())?.map_err(|e| format!("readback failed: {e}"))?;
        self.take(out)
    }

    /// Like [`Capture::read`], for the browser, where blocking is not possible.
    pub async fn read_async(self) -> Result<Vec<u8>, String> {
        type Slot = (Option<Result<(), wgpu::BufferAsyncError>>, Option<Waker>);
        let slot = Arc::<Mutex<Slot>>::default();
        let done = slot.clone();
        self.buffer.map_async(wgpu::MapMode::Read, .., move |r| {
            if let Ok(mut s) = done.lock() {
                s.0 = Some(r);
                if let Some(w) = s.1.take() {
                    w.wake();
                }
            }
        });
        poll_fn(|cx| match slot.lock() {
            Ok(mut s) => match s.0.take() {
                Some(r) => Poll::Ready(r.map_err(|e| format!("readback failed: {e}"))),
                None => {
                    s.1 = Some(cx.waker().clone());
                    Poll::Pending
                }
            },
            Err(e) => Poll::Ready(Err(e.to_string())),
        })
        .await?;
        let mut out = vec![];
        self.take(&mut out)?;
        Ok(out)
    }

    fn take(&self, out: &mut Vec<u8>) -> Result<(), String> {
        out.clear();
        {
            let data = self.buffer.get_mapped_range(..).map_err(|e| e.to_string())?;
            for row in data.chunks_exact(self.stride as usize) {
                out.extend_from_slice(&row[..self.size[0] as usize * 4]);
            }
        }
        self.buffer.unmap();
        Ok(())
    }
}
