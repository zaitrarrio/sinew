//! wgpu renderer shared by the CLI, the streaming server and the browser.
#![forbid(unsafe_code)]

use std::num::NonZeroU64;

use bytemuck::{Pod, Zeroable};
use sinew_core::{
    asset::{Asset, region},
    control::FACE,
    hair::{Hair, Kind, NODES, Strand},
    head::Head,
    math::{V3, add, cos, cross, dot, norm, scale, sin, sub},
    sim::Frame,
};

mod capture;
pub use capture::Capture;

const HDR: wgpu::TextureFormat = wgpu::TextureFormat::Rgba16Float;
const DEPTH: wgpu::TextureFormat = wgpu::TextureFormat::Depth32Float;
const SAMPLES: u32 = 4;
/// Vertical field of view in radians: about a 70 mm lens.
const FOV: f32 = 0.50;
/// Half the width of the shadow map in a head shot, and the depth it covers, in cm.
const LIGHT_SPAN: f32 = 21.0;
const LIGHT_DEPTH: f32 = 80.0;
/// The same for a whole person.
const BODY_SPAN: f32 = 105.0;
const BODY_DEPTH: f32 = 340.0;
/// Depth shown by the depth pass in a head shot, in cm.
const PROXY_RANGE: f32 = 40.0;
const BODY_RANGE: f32 = 150.0;

/// What a picture shows. Everything but `Beauty` is a guide for a video model.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Pass {
    Beauty,
    /// White is near.
    Depth,
    /// View-space normals.
    Normal,
    /// Flat colour per part.
    Id,
}
impl std::str::FromStr for Pass {
    type Err = String;
    fn from_str(s: &str) -> Result<Self, String> {
        match s {
            "beauty" => Ok(Pass::Beauty),
            "depth" => Ok(Pass::Depth),
            "normal" => Ok(Pass::Normal),
            "id" => Ok(Pass::Id),
            _ => Err(format!("unknown pass `{s}`; use beauty, depth, normal or id")),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Camera {
    /// Degrees around the aim; positive moves toward the character's left.
    pub orbit: f32,
    pub elevation: f32,
    /// cm
    pub distance: f32,
    /// The point it looks at and turns about, in cm.
    pub aim: V3,
}
/// A camera on the face, from orbit, elevation and distance.
impl From<V3> for Camera {
    fn from([orbit, elevation, distance]: V3) -> Self {
        Camera { orbit, elevation, distance, aim: FACE }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Options {
    pub width: u32,
    pub height: u32,
    /// Render at this multiple of the output size and average down.
    pub supersample: u32,
    pub shadow_size: u32,
    pub hair_color: V3,
    /// Leave out scalp hair and brows, so a video model takes them from somewhere else. Lashes stay.
    pub bare: bool,
}

type M4 = [[f32; 4]; 4];

fn look(eye: V3, target: V3) -> M4 {
    let f = norm(sub(target, eye));
    let s = norm(cross(f, [0.0, 1.0, 0.0]));
    let u = cross(s, f);
    [
        [s[0], u[0], -f[0], 0.0],
        [s[1], u[1], -f[1], 0.0],
        [s[2], u[2], -f[2], 0.0],
        [-dot(s, eye), -dot(u, eye), dot(f, eye), 1.0],
    ]
}
fn mul(a: M4, b: M4) -> M4 {
    std::array::from_fn(|c| std::array::from_fn(|r| (0..4).map(|k| a[k][r] * b[c][k]).sum()))
}
fn perspective(aspect: f32, near: f32, far: f32) -> M4 {
    let f = 1.0 / (FOV * 0.5).tan();
    let z = far / (near - far);
    [[f / aspect, 0.0, 0.0, 0.0], [0.0, f, 0.0, 0.0], [0.0, 0.0, z, -1.0], [0.0, 0.0, near * z, 0.0]]
}
fn orthographic(span: f32, depth: f32) -> M4 {
    [
        [1.0 / span, 0.0, 0.0, 0.0],
        [0.0, 1.0 / span, 0.0, 0.0],
        [0.0, 0.0, -1.0 / depth, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ]
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Globals {
    view_proj: M4,
    view: M4,
    light_proj: M4,
    eye: [f32; 4],
    head_t: [f32; 4],
    head_q: [f32; 4],
    gaze_l: [f32; 4],
    gaze_r: [f32; 4],
    hair_color: [f32; 4],
    key: [f32; 4],
    size: [f32; 4],
    shadow: [f32; 4],
    proxy: [f32; 4],
    floor: [f32; 4],
    feet: [[f32; 4]; 4],
}

/// The floor under a whole person, and the parts of the soles that press on it.
struct Stage {
    height: f32,
    /// Sole vertices at the left heel, left toe, right heel and right toe.
    contacts: [Vec<u32>; 4],
}

impl Stage {
    fn new(a: &Asset) -> Option<Stage> {
        let height = a.body.as_ref()?.floor;
        let pick = |left: bool, toe: bool| {
            let at = |i: &u32| a.base[*i as usize];
            (0..a.base.len() as u32)
                .filter(|i| a.region[*i as usize] == region::SOLE && (at(i)[0] > 0.0) == left)
                .filter(|i| if toe { at(i)[2] > 9.0 } else { at(i)[2] < -8.0 })
                .collect()
        };
        Some(Stage {
            height,
            contacts: [pick(true, false), pick(true, true), pick(false, false), pick(false, true)],
        })
    }

    fn feet(&self, positions: &[V3]) -> [[f32; 4]; 4] {
        self.contacts.each_ref().map(|of| {
            let share = 1.0 / of.len().max(1) as f32;
            let c = of.iter().fold([0.0; 3], |sum, i| add(sum, scale(positions[*i as usize], share)));
            [c[0], c[1] - self.height, c[2], 0.0]
        })
    }
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct GpuStrand {
    tri: [u32; 3],
    kind: u32,
    bary: V3,
    width: f32,
    guides: [u32; 3],
    tone: f32,
    weights: V3,
    pad: f32,
}

struct Targets {
    color: wgpu::TextureView,
    resolved: wgpu::TextureView,
    depth: wgpu::TextureView,
    proxy_depth: wgpu::TextureView,
    resolve_group: wgpu::BindGroup,
}

impl Targets {
    fn new(
        device: &wgpu::Device,
        o: &Options,
        layout: &wgpu::BindGroupLayout,
        sampler: &wgpu::Sampler,
    ) -> Targets {
        let size = [o.width * o.supersample, o.height * o.supersample];
        let none = wgpu::TextureUsages::empty();
        let resolved = texture(device, "resolved", size, HDR, 1, wgpu::TextureUsages::TEXTURE_BINDING);
        Targets {
            color: texture(device, "color", size, HDR, SAMPLES, none),
            depth: texture(device, "depth", size, DEPTH, SAMPLES, none),
            proxy_depth: texture(device, "proxy depth", [o.width, o.height], DEPTH, 1, none),
            resolve_group: device.create_bind_group(&wgpu::BindGroupDescriptor {
                label: Some("resolve"),
                layout,
                entries: &[
                    wgpu::BindGroupEntry {
                        binding: 0,
                        resource: wgpu::BindingResource::TextureView(&resolved),
                    },
                    wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::Sampler(sampler) },
                ],
            }),
            resolved,
        }
    }
}

pub struct Renderer {
    device: wgpu::Device,
    queue: wgpu::Queue,
    options: Options,
    globals: wgpu::Buffer,
    verts: wgpu::Buffer,
    guides: wgpu::Buffer,
    index: wgpu::Buffer,
    /// Triangles of one strand, drawn once per strand.
    ribbon: wgpu::Buffer,
    index_count: u32,
    strand_count: u32,
    scene: wgpu::BindGroup,
    shadow_group: wgpu::BindGroup,
    shadow_view: wgpu::TextureView,
    targets: Targets,
    resolve_layout: wgpu::BindGroupLayout,
    sampler: wgpu::Sampler,
    mesh: wgpu::RenderPipeline,
    hair: wgpu::RenderPipeline,
    background: wgpu::RenderPipeline,
    mesh_shadow: wgpu::RenderPipeline,
    hair_shadow: wgpu::RenderPipeline,
    mesh_proxy: wgpu::RenderPipeline,
    hair_proxy: wgpu::RenderPipeline,
    resolve: wgpu::RenderPipeline,
    floor: wgpu::RenderPipeline,
    floor_proxy: wgpu::RenderPipeline,
    stage: Option<Stage>,
    scratch: Vec<[f32; 4]>,
}

fn buffer(device: &wgpu::Device, label: &str, bytes: &[u8], usage: wgpu::BufferUsages) -> wgpu::Buffer {
    let b = device.create_buffer(&wgpu::BufferDescriptor {
        label: Some(label),
        size: (bytes.len() as u64).next_multiple_of(4).max(16),
        usage: usage | wgpu::BufferUsages::COPY_DST,
        mapped_at_creation: true,
    });
    if let Ok(mut m) = b.get_mapped_range_mut(..) {
        m.slice(..bytes.len()).copy_from_slice(bytes);
    }
    b.unmap();
    b
}

fn texture(
    device: &wgpu::Device,
    label: &str,
    size: [u32; 2],
    format: wgpu::TextureFormat,
    samples: u32,
    usage: wgpu::TextureUsages,
) -> wgpu::TextureView {
    device
        .create_texture(&wgpu::TextureDescriptor {
            label: Some(label),
            size: wgpu::Extent3d { width: size[0], height: size[1], depth_or_array_layers: 1 },
            mip_level_count: 1,
            sample_count: samples,
            dimension: wgpu::TextureDimension::D2,
            format,
            usage: usage | wgpu::TextureUsages::RENDER_ATTACHMENT,
            view_formats: &[],
            texture_binding_view_dimension: None,
        })
        .create_view(&wgpu::TextureViewDescriptor::default())
}

impl Renderer {
    /// `format` must be an 8-bit, non-sRGB colour format: the shader applies the sRGB curve.
    pub fn new(
        device: &wgpu::Device,
        queue: &wgpu::Queue,
        format: wgpu::TextureFormat,
        head: &Head,
        hair: &Hair,
        options: Options,
    ) -> Renderer {
        use wgpu::BufferUsages as U;
        let a = &*head.asset;
        let fixed: Vec<[[f32; 4]; 2]> = (0..a.base.len())
            .map(|i| {
                let (p, paint) = (a.base[i], a.paint[i]);
                [
                    [p[0], p[1], p[2], a.region[i] as f32],
                    [paint[0], paint[1], if options.bare { 0.0 } else { hair.cover[i] }, 0.0],
                ]
            })
            .collect();
        let shown: Vec<&Strand> = hair.strands.iter().filter(|s| !options.bare || s.is_lash()).collect();
        let strands: Vec<GpuStrand> = shown
            .iter()
            .map(|s| GpuStrand {
                tri: s.tri,
                kind: u32::from(s.kind == Kind::Fixed),
                bary: s.bary,
                width: s.width,
                guides: s.guides,
                tone: s.tone,
                weights: s.weights,
                pad: 0.0,
            })
            .collect();
        let rest: Vec<[f32; 4]> =
            shown.iter().flat_map(|s| s.rest.iter().map(|p| [p[0], p[1], p[2], 0.0])).collect();

        let globals = buffer(device, "globals", bytemuck::bytes_of(&Globals::zeroed()), U::UNIFORM);
        let verts = buffer(device, "vertices", &vec![0; a.base.len() * 32], U::STORAGE);
        let fixed = buffer(device, "static", bytemuck::cast_slice(&fixed), U::STORAGE);
        let strand_buf = buffer(device, "strands", bytemuck::cast_slice(&strands), U::STORAGE);
        let rest = buffer(device, "strand rest", bytemuck::cast_slice(&rest), U::STORAGE);
        let guides = buffer(device, "guides", &vec![0; hair.guide_count() * NODES * 16], U::STORAGE);
        let index = buffer(device, "indices", bytemuck::cast_slice(&a.faces), U::INDEX);
        let quads: Vec<u16> =
            (0..NODES as u16 - 1).flat_map(|k| [0, 1, 2, 2, 1, 3].map(|c| k * 2 + c)).collect();
        let ribbon = buffer(device, "ribbon", bytemuck::cast_slice(&quads), U::INDEX);

        let entry =
            |binding, visibility, ty| wgpu::BindGroupLayoutEntry { binding, visibility, ty, count: None };
        let storage = wgpu::BindingType::Buffer {
            ty: wgpu::BufferBindingType::Storage { read_only: true },
            has_dynamic_offset: false,
            min_binding_size: None,
        };
        let uniform = wgpu::BindingType::Buffer {
            ty: wgpu::BufferBindingType::Uniform,
            has_dynamic_offset: false,
            min_binding_size: NonZeroU64::new(size_of::<Globals>() as u64),
        };
        let both = wgpu::ShaderStages::VERTEX_FRAGMENT;
        let mut entries = vec![entry(0, both, uniform)];
        entries.extend((1..=5).map(|b| entry(b, wgpu::ShaderStages::VERTEX, storage)));
        let scene_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("scene"),
            entries: &entries,
        });
        let shadow_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("shadow"),
            entries: &[entry(
                0,
                wgpu::ShaderStages::FRAGMENT,
                wgpu::BindingType::Texture {
                    sample_type: wgpu::TextureSampleType::Depth,
                    view_dimension: wgpu::TextureViewDimension::D2,
                    multisampled: false,
                },
            )],
        });
        let resolve_layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("resolve"),
            entries: &[
                entry(
                    0,
                    wgpu::ShaderStages::FRAGMENT,
                    wgpu::BindingType::Texture {
                        sample_type: wgpu::TextureSampleType::Float { filterable: true },
                        view_dimension: wgpu::TextureViewDimension::D2,
                        multisampled: false,
                    },
                ),
                entry(
                    1,
                    wgpu::ShaderStages::FRAGMENT,
                    wgpu::BindingType::Sampler(wgpu::SamplerBindingType::Filtering),
                ),
            ],
        });
        let group = |layout: &wgpu::BindGroupLayout, resources: Vec<wgpu::BindingResource>| {
            let entries: Vec<_> = resources
                .into_iter()
                .enumerate()
                .map(|(i, resource)| wgpu::BindGroupEntry { binding: i as u32, resource })
                .collect();
            device.create_bind_group(&wgpu::BindGroupDescriptor { label: None, layout, entries: &entries })
        };
        let scene = group(
            &scene_layout,
            [&globals, &verts, &fixed, &strand_buf, &rest, &guides].map(|b| b.as_entire_binding()).to_vec(),
        );
        let shadow_view = texture(
            device,
            "shadow map",
            [options.shadow_size; 2],
            DEPTH,
            1,
            wgpu::TextureUsages::TEXTURE_BINDING,
        );
        let shadow_group = group(&shadow_layout, vec![wgpu::BindingResource::TextureView(&shadow_view)]);

        let sampler = device.create_sampler(&wgpu::SamplerDescriptor {
            mag_filter: wgpu::FilterMode::Linear,
            min_filter: wgpu::FilterMode::Linear,
            ..Default::default()
        });
        let targets = Targets::new(device, &options, &resolve_layout, &sampler);

        let main = device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("sinew"),
            source: wgpu::ShaderSource::Wgsl(include_str!("shader.wgsl").into()),
        });
        let last = device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("resolve"),
            source: wgpu::ShaderSource::Wgsl(include_str!("resolve.wgsl").into()),
        });
        let layout = |groups: &[Option<&wgpu::BindGroupLayout>]| {
            device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
                label: None,
                bind_group_layouts: groups,
                immediate_size: 0,
            })
        };
        let lit = layout(&[Some(&scene_layout), Some(&shadow_layout)]);
        let unlit = layout(&[Some(&scene_layout)]);
        let tone = layout(&[Some(&resolve_layout)]);
        struct P<'a> {
            layout: &'a wgpu::PipelineLayout,
            vs: &'a str,
            fs: Option<(&'a str, wgpu::TextureFormat)>,
            /// Depth writes, or `None` for no depth test.
            depth: Option<bool>,
            samples: u32,
            coverage: bool,
        }
        let pipeline = |module: &wgpu::ShaderModule, p: P| {
            let target = p.fs.map(|f| {
                [Some(wgpu::ColorTargetState {
                    format: f.1,
                    blend: None,
                    write_mask: wgpu::ColorWrites::ALL,
                })]
            });
            device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
                label: Some(p.vs),
                layout: Some(p.layout),
                vertex: wgpu::VertexState {
                    module,
                    entry_point: Some(p.vs),
                    compilation_options: Default::default(),
                    buffers: &[],
                },
                primitive: wgpu::PrimitiveState::default(),
                depth_stencil: p.depth.map(|write| wgpu::DepthStencilState {
                    format: DEPTH,
                    depth_write_enabled: Some(write),
                    depth_compare: Some(wgpu::CompareFunction::LessEqual),
                    stencil: Default::default(),
                    bias: Default::default(),
                }),
                multisample: wgpu::MultisampleState {
                    count: p.samples,
                    mask: !0,
                    alpha_to_coverage_enabled: p.coverage,
                },
                fragment: p.fs.zip(target.as_ref()).map(|(f, targets)| wgpu::FragmentState {
                    module,
                    entry_point: Some(f.0),
                    compilation_options: Default::default(),
                    targets,
                }),
                multiview_mask: None,
                cache: None,
            })
        };
        let beauty = |vs, fs, coverage| P {
            layout: &lit,
            vs,
            fs: Some((fs, HDR)),
            depth: Some(true),
            samples: SAMPLES,
            coverage,
        };
        let shadow = |vs| P { layout: &unlit, vs, fs: None, depth: Some(true), samples: 1, coverage: false };
        let proxy = |vs, fs| P {
            layout: &unlit,
            vs,
            fs: Some((fs, format)),
            depth: Some(true),
            samples: 1,
            coverage: false,
        };
        Renderer {
            mesh: pipeline(&main, beauty("vs_mesh", "fs_mesh", false)),
            hair: pipeline(&main, beauty("vs_hair", "fs_hair", true)),
            background: pipeline(
                &main,
                P { depth: Some(false), ..beauty("vs_screen", "fs_background", false) },
            ),
            mesh_shadow: pipeline(&main, shadow("vs_mesh_shadow")),
            hair_shadow: pipeline(&main, shadow("vs_hair_shadow")),
            mesh_proxy: pipeline(&main, proxy("vs_mesh", "fs_mesh_proxy")),
            hair_proxy: pipeline(&main, proxy("vs_hair", "fs_hair_proxy")),
            floor: pipeline(&main, beauty("vs_floor", "fs_floor", false)),
            floor_proxy: pipeline(&main, proxy("vs_floor", "fs_floor_proxy")),
            stage: Stage::new(a),
            resolve: pipeline(
                &last,
                P {
                    layout: &tone,
                    vs: "vs",
                    fs: Some(("fs", format)),
                    depth: None,
                    samples: 1,
                    coverage: false,
                },
            ),
            device: device.clone(),
            queue: queue.clone(),
            globals,
            verts,
            guides,
            index,
            ribbon,
            index_count: a.faces.len() as u32 * 3,
            strand_count: shown.len() as u32,
            scene,
            shadow_group,
            shadow_view,
            targets,
            resolve_layout,
            sampler,
            options,
            scratch: vec![],
        }
    }

    /// Change the output size.
    pub fn resize(&mut self, width: u32, height: u32) {
        self.options.width = width;
        self.options.height = height;
        self.targets = Targets::new(&self.device, &self.options, &self.resolve_layout, &self.sampler);
    }

    fn upload(&mut self, frame: &Frame, camera: Camera, pass: Pass) {
        let g = &frame.geometry;
        self.scratch.clear();
        self.scratch.extend(
            g.positions
                .iter()
                .zip(&g.normals)
                .flat_map(|(p, n)| [[p[0], p[1], p[2], 1.0], [n[0], n[1], n[2], 0.0]]),
        );
        self.queue.write_buffer(&self.verts, 0, bytemuck::cast_slice(&self.scratch));
        self.scratch.clear();
        self.scratch.extend(frame.guides.iter().flatten().map(|p| [p[0], p[1], p[2], 0.0]));
        self.queue.write_buffer(&self.guides, 0, bytemuck::cast_slice(&self.scratch));

        let (o, e) = (camera.orbit.to_radians(), camera.elevation.to_radians());
        let target = camera.aim;
        let back = [sin(o) * cos(e), sin(e), cos(o) * cos(e)];
        let eye = add(target, scale(back, camera.distance));
        let view = look(eye, target);
        let (w, h) = (self.options.width as f32, self.options.height as f32);
        let ss = if pass == Pass::Beauty { self.options.supersample as f32 } else { 1.0 };
        let key = norm([-0.52, 0.62, 0.80]);
        // A whole person needs a wider shadow map, so it follows the framing: as fine as ever on a face,
        // and coarser from further away.
        let (far, span, depth, light_at, middle, range) = match self.stage {
            None => (400.0, LIGHT_SPAN, LIGHT_DEPTH, [0.0, 159.0, 3.0], [0.0, 158.0, 4.0], PROXY_RANGE),
            Some(_) => {
                let wide = (camera.distance / 70.0).max(1.0);
                let span = (LIGHT_SPAN * wide).min(BODY_SPAN);
                (1500.0, span, BODY_DEPTH, target, target, (PROXY_RANGE * wide).min(BODY_RANGE))
            }
        };
        let coarse = span / LIGHT_SPAN;
        let light = mul(orthographic(span, depth), look(add(light_at, scale(key, depth * 0.5)), light_at));
        // The eyes converge on a point one metre away along the gaze.
        let [yaw, pitch] = frame.gaze;
        let aim = scale([sin(yaw) * cos(pitch), sin(pitch), cos(yaw) * cos(pitch)], 100.0);
        let gaze = |x: f32| {
            let d = norm(sub(aim, [x, 0.0, 0.0]));
            [d[0], d[1], d[2], 0.0]
        };
        let t = g.head.t;
        let c = self.options.hair_color;
        let globals = Globals {
            view_proj: mul(perspective(w / h, 5.0, far), view),
            view,
            light_proj: light,
            eye: [eye[0], eye[1], eye[2], 1.05 * (FOV * 0.5).tan() / (h * ss)],
            head_t: [t[0], t[1], t[2], g.head.s],
            head_q: g.head.q,
            gaze_l: gaze(3.1),
            gaze_r: gaze(-3.1),
            hair_color: [c[0], c[1], c[2], 1.0],
            key: [key[0], key[1], key[2], 0.0],
            size: [w * ss, h * ss, ss, pass as u32 as f32],
            shadow: [depth, (1.0 / coarse).max(0.4), 1.0 + 0.5 * (coarse - 1.0), 0.0],
            proxy: [middle[0], middle[1], middle[2], range],
            floor: match &self.stage {
                Some(s) => [0.0, s.height, 0.0, 1.0],
                None => [0.0; 4],
            },
            feet: self.stage.as_ref().map_or([[0.0; 4]; 4], |s| s.feet(&g.positions)),
        };
        self.queue.write_buffer(&self.globals, 0, bytemuck::bytes_of(&globals));
    }

    fn shapes(&self, p: &mut wgpu::RenderPass, mesh: &wgpu::RenderPipeline, hair: &wgpu::RenderPipeline) {
        p.set_bind_group(0, &self.scene, &[]);
        p.set_index_buffer(self.index.slice(..), wgpu::IndexFormat::Uint32);
        p.set_pipeline(mesh);
        p.draw_indexed(0..self.index_count, 0, 0..1);
        p.set_pipeline(hair);
        p.set_index_buffer(self.ribbon.slice(..), wgpu::IndexFormat::Uint16);
        p.draw_indexed(0..(NODES as u32 - 1) * 6, 0, 0..self.strand_count);
    }

    /// Draw one picture into `target`, which must match the size and format given to `new`.
    /// `finish` can add commands, such as a readback copy, to the same submission.
    pub fn draw(
        &mut self,
        frame: &Frame,
        camera: Camera,
        pass: Pass,
        target: &wgpu::TextureView,
        finish: impl FnOnce(&mut wgpu::CommandEncoder),
    ) {
        self.upload(frame, camera, pass);
        let mut enc = self.device.create_command_encoder(&Default::default());
        let depth = |view, store| wgpu::RenderPassDepthStencilAttachment {
            view,
            depth_ops: Some(wgpu::Operations { load: wgpu::LoadOp::Clear(1.0), store }),
            stencil_ops: None,
        };
        let color = |view, resolve_target, store| {
            Some(wgpu::RenderPassColorAttachment {
                view,
                depth_slice: None,
                resolve_target,
                ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::BLACK), store },
            })
        };
        let (keep, drop_) = (wgpu::StoreOp::Store, wgpu::StoreOp::Discard);
        if pass == Pass::Beauty {
            {
                let mut p = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                    label: Some("shadow"),
                    depth_stencil_attachment: Some(depth(&self.shadow_view, keep)),
                    ..Default::default()
                });
                self.shapes(&mut p, &self.mesh_shadow, &self.hair_shadow);
            }
            {
                let mut p = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                    label: Some("beauty"),
                    color_attachments: &[color(&self.targets.color, Some(&self.targets.resolved), drop_)],
                    depth_stencil_attachment: Some(depth(&self.targets.depth, drop_)),
                    ..Default::default()
                });
                p.set_bind_group(1, &self.shadow_group, &[]);
                self.shapes(&mut p, &self.mesh, &self.hair);
                if self.stage.is_some() {
                    p.set_pipeline(&self.floor);
                    p.draw(0..6, 0..1);
                }
                p.set_pipeline(&self.background);
                p.draw(0..3, 0..1);
            }
            let mut p = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("resolve"),
                color_attachments: &[color(target, None, keep)],
                ..Default::default()
            });
            p.set_pipeline(&self.resolve);
            p.set_bind_group(0, &self.targets.resolve_group, &[]);
            p.draw(0..3, 0..1);
        } else {
            let mut p = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: Some("proxy"),
                color_attachments: &[color(target, None, keep)],
                depth_stencil_attachment: Some(depth(&self.targets.proxy_depth, drop_)),
                ..Default::default()
            });
            self.shapes(&mut p, &self.mesh_proxy, &self.hair_proxy);
            if self.stage.is_some() {
                p.set_pipeline(&self.floor_proxy);
                p.draw(0..6, 0..1);
            }
        }
        finish(&mut enc);
        self.queue.submit([enc.finish()]);
    }
}

/// Request a device able to run the renderer.
pub async fn open_device(
    instance: &wgpu::Instance,
    surface: Option<&wgpu::Surface<'_>>,
) -> Result<(wgpu::Adapter, wgpu::Device, wgpu::Queue), String> {
    let adapter = instance
        .request_adapter(&wgpu::RequestAdapterOptions {
            power_preference: wgpu::PowerPreference::HighPerformance,
            compatible_surface: surface,
            ..Default::default()
        })
        .await
        .map_err(|e| format!("no usable GPU: {e}"))?;
    let (device, queue) = adapter
        .request_device(&wgpu::DeviceDescriptor { label: Some("sinew"), ..Default::default() })
        .await
        .map_err(|e| format!("the GPU refused a device: {e}"))?;
    Ok((adapter, device, queue))
}
