// Sinew's one shader module: skin, eyes, teeth, cloth and hair, plus proxy passes.
struct Globals {
  view_proj: mat4x4f,
  view: mat4x4f,
  light_proj: mat4x4f,
  eye: vec4f,          // xyz position, w distance to the look-at point
  head_t: vec4f,       // xyz translation, w scale
  head_q: vec4f,
  gaze_l: vec4f,       // gaze directions in neutral-head axes
  gaze_r: vec4f,
  hair_color: vec4f,
  key: vec4f,          // direction to the key light
  size: vec4f,         // target width, height, supersampling, proxy mode
  shadow: vec4f,       // cm of depth in the shadow map, then how much to scale its blur and its bias
  proxy: vec4f,        // middle and extent of the depth pass, in cm
  floor: vec4f,        // y height; w is 1 for a whole, dressed person and 0 for the head alone
  feet: array<vec4f, 4>, // left heel and toe, right heel and toe: x, height off the floor, z
}
struct Vertex { position: vec4f, normal: vec4f }
struct Static { rest: vec4f, paint: vec4f }   // rest xyz + region; lip, occlusion, hair cover
struct Strand { tri: vec3u, kind: u32, bary: vec3f, width: f32, guides: vec3u, tone: f32, weights: vec3f, pad: f32 }

@group(0) @binding(0) var<uniform> g: Globals;
@group(0) @binding(1) var<storage, read> verts: array<Vertex>;
@group(0) @binding(2) var<storage, read> fixed_: array<Static>;
@group(0) @binding(3) var<storage, read> strands: array<Strand>;
@group(0) @binding(4) var<storage, read> strand_rest: array<vec4f>;
@group(0) @binding(5) var<storage, read> guides: array<vec4f>;
@group(1) @binding(0) var shadow_map: texture_depth_2d;

const NODES = 10u;
const PI = 3.14159265;

fn qrot(q: vec4f, v: vec3f) -> vec3f {
  let c = cross(q.xyz, v);
  return v + 2.0 * (q.w * c + cross(q.xyz, c));
}

// ---- noise ----
fn hash3(p: vec3f) -> f32 {
  var q = fract(p * vec3f(0.1031, 0.1030, 0.0973));
  q += dot(q, q.yxz + 33.33);
  return fract((q.x + q.y) * q.z);
}
fn noise(p: vec3f) -> f32 {
  let i = floor(p); let f = fract(p); let u = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(mix(hash3(i), hash3(i + vec3f(1, 0, 0)), u.x), mix(hash3(i + vec3f(0, 1, 0)), hash3(i + vec3f(1, 1, 0)), u.x), u.y),
    mix(mix(hash3(i + vec3f(0, 0, 1)), hash3(i + vec3f(1, 0, 1)), u.x), mix(hash3(i + vec3f(0, 1, 1)), hash3(i + vec3f(1, 1, 1)), u.x), u.y), u.z);
}

// ---- lighting ----
/// Centimetres of material between a point and the key light, averaged over a small disc.
fn light_depth(p: vec3f, bias: f32, spread: f32) -> array<f32, 2> {
  let c = g.light_proj * vec4f(p, 1.0);
  let dim = vec2f(textureDimensions(shadow_map));
  let uv = (c.xy * vec2f(0.5, -0.5) + 0.5) * dim;
  if (any(uv < vec2f(3.0)) || any(uv > dim - 4.0)) { return array(1.0, 0.0); }
  var lit = 0.0; var thick = 0.0;
  let spin = hash3(p * 37.0) * 6.283;
  for (var i = 0; i < 12; i++) {
    let a = spin + f32(i) * 2.39996; let r = sqrt((f32(i) + 0.5) / 12.0) * spread * g.shadow.y;
    let d = textureLoad(shadow_map, vec2i(uv + vec2f(cos(a), sin(a)) * r), 0);
    let gap = (min(c.z, 1.0) - d) * g.shadow.x - bias * g.shadow.z;
    lit += select(0.0, 1.0, gap <= 0.0);
    thick += max(gap, 0.0);
  }
  return array(lit / 12.0, thick / 12.0);
}
fn ggx(n: vec3f, v: vec3f, l: vec3f, rough: f32, f0: f32) -> f32 {
  let h = normalize(v + l); let a = rough * rough; let a2 = a * a;
  let nh = max(dot(n, h), 0.0); let nl = max(dot(n, l), 0.0); let nv = max(dot(n, v), 1e-3);
  let d = nh * nh * (a2 - 1.0) + 1.0;
  let k = (rough + 1.0) * (rough + 1.0) / 8.0;
  let vis = 1.0 / (4.0 * (nl * (1.0 - k) + k) * (nv * (1.0 - k) + k));
  let f = f0 + (1.0 - f0) * pow(1.0 - max(dot(h, v), 0.0), 5.0);
  return a2 / (PI * d * d) * vis * f * nl;
}
const KEY = vec3f(3.0, 2.72, 2.42);
const FILL = vec3f(0.30, 0.33, 0.42);
const RIM_A = vec3f(2.3, 1.20, 0.45);   // amber, behind the character's left
const RIM_B = vec3f(1.15, 0.24, 0.19);   // crimson, behind the character's right
const DIR_FILL = vec3f(0.62, 0.10, 0.78);
const DIR_A = vec3f(0.80, 0.30, -0.52);
const DIR_B = vec3f(-0.85, 0.15, -0.50);
fn ambient(n: vec3f) -> vec3f {
  return mix(vec3f(0.070, 0.045, 0.036), vec3f(0.17, 0.155, 0.16), n.y * 0.5 + 0.5);
}

// ---- mesh ----
struct MeshOut {
  @builtin(position) clip: vec4f,
  @location(0) world: vec3f,
  @location(1) normal: vec3f,
  @location(2) rest: vec3f,
  @location(3) @interpolate(flat) region: u32,
  @location(4) paint: vec2f,
  @location(5) scalp: f32,
}
fn cloth(rest: vec3f) -> f32 {
  // Everything outside an ellipse around the neck, below the jaw. A whole person wears real cloth instead.
  if (g.floor.w > 0.5) { return -9.0; }
  let around = (length(vec2f(rest.x / 8.3, (rest.z + 0.6) / 7.6)) - 1.0) * 7.6;
  return max(min(around, 151.5 - rest.y - 0.8 * max(rest.z - 1.0, 0.0)), 143.0 - rest.y);
}
@vertex fn vs_mesh(@builtin(vertex_index) i: u32) -> MeshOut {
  let v = verts[i]; let s = fixed_[i];
  var o: MeshOut;
  o.region = u32(s.rest.w);
  let dressed = select(0.0, smoothstep(-0.1, 0.5, cloth(s.rest.xyz)), o.region == 0u);
  o.world = v.position.xyz + v.normal.xyz * 0.32 * dressed;
  o.normal = v.normal.xyz;
  o.rest = s.rest.xyz;
  o.paint = s.paint.xy; o.scalp = s.paint.z;
  o.clip = g.view_proj * vec4f(o.world, 1.0);
  return o;
}
@vertex fn vs_mesh_shadow(@builtin(vertex_index) i: u32) -> @builtin(position) vec4f {
  return g.light_proj * vec4f(verts[i].position.xyz, 1.0);
}

fn skin(in: MeshOut, n0: vec3f, v: vec3f, px: f32) -> vec3f {
  let r = in.rest;
  // Fine relief, faded out before it can alias.
  let relief = 0.026 * clamp(1.0 - px * 14.0, 0.0, 1.0);
  let e = 0.03; let f = 9.0;
  let b = noise(r * f);
  let bump = vec3f(noise((r + vec3f(e, 0, 0)) * f) - b, noise((r + vec3f(0, e, 0)) * f) - b, noise((r + vec3f(0, 0, e)) * f) - b) / e;
  let n = normalize(n0 - qrot(g.head_q, bump) * relief * 0.5);

  let lip = in.paint.x; let ao = in.paint.y * mix(1.0, 0.3, in.scalp);
  let mottle = noise(r * 0.9) * 0.6 + noise(r * 2.7) * 0.4 - 0.5;
  // Blood sits nearer the surface in the nose, cheeks and ears.
  let nose = exp(-dot(r - vec3f(0, 159.0, 14.2), r - vec3f(0, 159.0, 14.2)) / 2.6);
  let cx = vec3f(abs(r.x) - 4.7, (r.y - 158.8) * 0.9, 0.0);
  let cheek = exp(-dot(cx, cx) / 4.5) * smoothstep(5.0, 9.0, r.z);
  let ear = smoothstep(7.3, 8.6, abs(r.x)) * smoothstep(154.0, 157.0, r.y);
  let red = clamp(0.55 * nose + 0.42 * cheek + 0.6 * ear + 0.35 * mottle, -0.2, 1.0);
  var albedo = vec3f(0.47, 0.285, 0.205) * (1.0 + 0.10 * mottle);
  albedo = mix(albedo, vec3f(0.47, 0.195, 0.140), red * 0.62);
  albedo = mix(albedo, vec3f(0.42, 0.125, 0.105), lip * 0.78);
  // Under the hair, roots darken the scalp and block side light.
  let scalp = in.scalp;
  albedo = mix(albedo, g.hair_color.rgb * 1.6, 0.72 * scalp);
  var rough = mix(0.47, 0.36, lip); let f0 = 0.028;

  // Cavities turn red rather than grey, because light bleeds through skin.
  let occ = pow(vec3f(ao), vec3f(0.75, 1.15, 1.3));
  let key = normalize(g.key.xyz);
  let s = light_depth(in.world + n0 * 0.12, 0.10, 5.0);
  let wrap = vec3f(0.36, 0.16, 0.10);
  let kl = max((vec3f(dot(n, key)) + wrap) / (1.0 + wrap), vec3f(0.0));
  let shade = mix(vec3f(s[0]), vec3f(1.0), exp(-vec3f(s[1]) * vec3f(3.2, 8.0, 11.0)) * 0.55 * (1.0 - s[0]));
  var c = albedo / PI * KEY * kl * kl * shade * 1.15;
  c += albedo / PI * FILL * max((vec3f(dot(n, normalize(DIR_FILL))) + wrap) / (1.0 + wrap), vec3f(0.0)) * occ;
  c += albedo * ambient(n) * occ;
  let ra = normalize(DIR_A); let rb = normalize(DIR_B);
  c += albedo / PI * (RIM_A * max(dot(n, ra), 0.0) + RIM_B * max(dot(n, rb), 0.0)) * occ;
  let spec = 0.80 * ggx(n, v, key, rough, f0) + 0.20 * ggx(n, v, key, rough * 0.62, f0);
  c += KEY * spec * s[0] * 0.95 * mix(0.6, 1.0, ao);
  c += (RIM_A * ggx(n, v, ra, rough, f0) + RIM_B * ggx(n, v, rb, rough, f0) + FILL * ggx(n, v, normalize(DIR_FILL), rough, f0)) * ao;
  return c;
}

fn eyeball(in: MeshOut, n: vec3f, v: vec3f, px: f32) -> vec3f {
  let left = in.region == 1u;
  let gaze = select(g.gaze_r.xyz, g.gaze_l.xyz, left);
  let qi = vec4f(-g.head_q.xyz, g.head_q.w);
  let nh = normalize(qrot(qi, n)); let vh = normalize(qrot(qi, v));
  // The cornea bends the view ray, so the iris appears to sit behind the surface.
  let at_surface = acos(clamp(dot(nh, gaze), -1.0, 1.0));
  let sunk = normalize(nh - (vh - gaze * dot(vh, gaze)) * 0.13 * smoothstep(0.62, 0.3, at_surface));
  let a = acos(clamp(dot(sunk, gaze), -1.0, 1.0));
  let up = normalize(cross(gaze, vec3f(1, 0, 0))); let side = cross(up, gaze);
  let ang = atan2(dot(sunk, up), dot(sunk, side));
  let fw = max(px * 0.6, 0.004);
  let t = a / 0.50;
  let fibre = noise(vec3f(cos(ang) * 11.0, sin(ang) * 11.0, t * 2.2)) * 0.6 + noise(vec3f(cos(ang) * 26.0, sin(ang) * 26.0, t * 3.0)) * 0.4;
  var iris = mix(vec3f(0.115, 0.052, 0.018), vec3f(0.036, 0.017, 0.008), smoothstep(0.35, 0.95, t));
  iris *= 0.55 + 0.95 * fibre;
  iris *= 1.0 - 0.72 * smoothstep(0.80, 1.0, t);
  iris = mix(vec3f(0.004), iris, smoothstep(0.185 - fw, 0.185 + fw, a));
  let corner = smoothstep(0.35, 1.1, abs(nh.x));
  let vein = noise(nh * 9.0) * corner;
  let white = mix(vec3f(0.60, 0.565, 0.53), vec3f(0.52, 0.27, 0.22), 0.55 * corner + 0.15 * vein);
  let m = smoothstep(0.50 + max(fw, 0.022), 0.50 - max(fw, 0.022), a);
  let albedo = mix(white, iris, m);

  let key = normalize(g.key.xyz);
  let s = light_depth(in.world + n * 0.08, 0.05, 4.0);
  // The upper lid and lashes shade the top of the eye.
  let lid = smoothstep(0.62, 0.02, nh.y) * smoothstep(-0.95, -0.25, nh.y);
  let occ = mix(0.22, 1.0, lid) * mix(1.0, 0.5, corner);
  let inner = normalize(mix(n, -qrot(g.head_q, sunk) + 1.6 * n, m * 0.5)); // concave iris catches light opposite the highlight
  var c = albedo / PI * KEY * max(dot(inner, key) * 0.8 + 0.2, 0.0) * mix(0.25, 1.0, s[0]) * occ;
  c += albedo * (ambient(n) * 1.5 + FILL * 0.25) * occ;
  let bulge = normalize(n + qrot(g.head_q, nh - gaze) * 0.35 * smoothstep(0.55, 0.45, at_surface));
  c += KEY * ggx(bulge, v, key, 0.13, 0.03) * mix(0.35, 1.0, s[0]) * 0.9;
  c += (FILL * ggx(bulge, v, normalize(DIR_FILL), 0.10, 0.03) + RIM_A * 0.4 * ggx(bulge, v, normalize(DIR_A), 0.2, 0.03)) * occ;
  return c;
}

fn plain(in: MeshOut, n: vec3f, v: vec3f, albedo: vec3f, rough: f32, f0: f32, bleed: f32) -> vec3f {
  let key = normalize(g.key.xyz);
  let s = light_depth(in.world + n * 0.1, 0.08, 4.0);
  let ao = in.paint.y;
  var c = albedo / PI * KEY * max((dot(n, key) + bleed) / (1.0 + bleed), 0.0) * mix(bleed * 0.3, 1.0, s[0]) * ao;
  c += albedo * (ambient(n) + FILL / PI * max(dot(n, normalize(DIR_FILL)), 0.0)) * ao;
  c += albedo / PI * (RIM_A * max(dot(n, normalize(DIR_A)), 0.0) + RIM_B * max(dot(n, normalize(DIR_B)), 0.0)) * ao;
  c += KEY * ggx(n, v, key, rough, f0) * s[0] * ao;
  return c;
}

/// The collar, hem and cuffs are ribbed; the rest is a fine knit.
fn knit(in: MeshOut, n: vec3f, v: vec3f, px: f32) -> vec3f {
  let r = in.rest; let edge = in.paint.x;
  let neck = r.y > 125.0; let sleeve = abs(r.x) > 30.0;
  let wide = select(5.0, 1.5, neck);
  // Around the forearm, the hips or the neck.
  let along = vec3f(0.709, -0.429, 0.559); let a = vec3f(abs(r.x), r.yz) - vec3f(54.0, 111.3, 13.2);
  let arm = a - along * dot(a, along);
  var turn = atan2(r.x, r.z - 1.0) * 150.0;
  if (sleeve) { turn = atan2(dot(arm, vec3f(0.0, 0.793, 0.609)), dot(arm, vec3f(0.705, 0.432, -0.562))) * 50.0; }
  let fine = clamp(1.4 - px * 6.0, 0.0, 1.0);
  let band = smoothstep(wide + 0.05, wide - 0.05, edge);
  let weave = (noise(r * 9.0) - 0.5) * fine;
  let seam = smoothstep(0.10, 0.0, abs(edge - wide - 0.02)) * fine;
  let base = vec3f(0.034, 0.026, 0.026) * (1.0 + 0.45 * weave + 0.16 * sin(turn) * band * fine - 0.5 * seam);
  return plain(in, n, v, base * mix(0.4, 1.0, smoothstep(0.0, 0.16, edge)), 0.85, 0.035, 0.1);
}
fn trousers(in: MeshOut, n: vec3f, v: vec3f, px: f32) -> vec3f {
  let r = in.rest; let fine = clamp(1.4 - px * 6.0, 0.0, 1.0);
  let twill = (noise(vec3f(r.x + r.y, r.y * 0.3, r.z) * 16.0) - 0.5) * fine;
  let hem = smoothstep(0.08, 0.0, abs(in.paint.x - 2.4)) * fine;
  let base = vec3f(0.040, 0.043, 0.053) * (1.0 + 0.28 * twill - 0.4 * hem);
  return plain(in, n, v, base * mix(0.5, 1.0, smoothstep(0.0, 0.2, in.paint.x)), 0.78, 0.035, 0.08);
}
/// Brown shoes: a toe cap, and laces over the instep.
fn leather(in: MeshOut, n: vec3f, v: vec3f, px: f32) -> vec3f {
  let r = in.rest; let fine = clamp(1.4 - px * 5.0, 0.0, 1.0);
  let across = abs(abs(r.x) - 19.9); let z = r.z;
  let laced = smoothstep(2.3, 2.1, across) * smoothstep(-2.6, -2.3, z) * smoothstep(6.0, 5.7, z);
  let lace = laced * smoothstep(0.25, 0.55, sin(z * 4.6 + across * 0.5));
  let cap = smoothstep(0.16, 0.06, abs(z - 9.0 + 0.10 * across * across));
  let edge = smoothstep(0.16, 0.06, abs(across - 2.6)) * smoothstep(-3.0, -2.6, z) * smoothstep(6.6, 6.2, z);
  var base = vec3f(0.050, 0.026, 0.015) * (1.0 - 0.6 * max(cap, edge) * fine) * (1.0 - 0.55 * laced);
  base = mix(base, vec3f(0.030, 0.024, 0.021), lace * fine);
  return plain(in, n, v, base, mix(0.42, 0.75, laced), 0.04, 0.05);
}
/// Nickel-plated brass, a little worn. Metal has no colour of its own, so it is all reflections: the lights, and a
/// dim room with a bright ceiling.
fn metal(in: MeshOut, n0: vec3f, v: vec3f, px: f32) -> vec3f {
  let r = in.rest; let fine = clamp(1.4 - px * 20.0, 0.0, 1.0);
  let n = normalize(n0 + (vec3f(noise(r * 30.0), noise(r * 30.0 + 7.0), noise(r * 30.0 + 13.0)) - 0.5) * 0.10 * fine);
  let key = normalize(g.key.xyz);
  let s = light_depth(in.world + n * 0.06, 0.06, 2.5);
  let tint = mix(vec3f(0.66, 0.60, 0.50), vec3f(0.60, 0.47, 0.27), smoothstep(0.45, 0.75, noise(r * 2.3)) * 0.6);
  let m = reflect(-v, n);
  var c = tint * (ambient(m) * 1.3 + FILL * 0.5 * smoothstep(0.1, 0.9, dot(m, normalize(DIR_FILL))));
  c += tint * KEY * (0.30 * max(dot(n, key), 0.0) / PI + 0.9 * ggx(n, v, key, 0.34, 0.9)) * s[0];
  c += tint * (RIM_A * ggx(n, v, normalize(DIR_A), 0.34, 0.9) + RIM_B * ggx(n, v, normalize(DIR_B), 0.34, 0.9));
  return c;
}
/// Slow folds, as a slope to lean the normal by.
fn folds(r: vec3f) -> vec3f {
  let f = vec3f(0.30, 0.16, 0.30); let e = 0.4; let b = noise(r * f);
  return vec3f(noise((r + vec3f(e, 0, 0)) * f) - b, noise((r + vec3f(0, e, 0)) * f) - b, noise((r + vec3f(0, 0, e)) * f) - b) / e;
}

@fragment fn fs_mesh(in: MeshOut, @builtin(front_facing) front: bool) -> @location(0) vec4f {
  // Size of a pixel on the surface, in cm. Derivatives must be taken before any branch.
  let px = length(fwidth(in.rest));
  let v = normalize(g.eye.xyz - in.world);
  var n = normalize(in.normal);
  if (in.region >= 5u && dot(n, v) < 0.0) { n = -n; }
  if (in.region == 0u) {
    let c = cloth(in.rest);
    if (c > 0.0) {
      // A crew-neck collar: ribbed band, then a fine knit.
      let band = smoothstep(1.55, 1.45, c);
      let rib = sin(atan2(in.rest.x, in.rest.z - 1.0) * 150.0);
      let weave = noise(in.rest * vec3f(9, 9, 9)) - 0.5;
      let seam = smoothstep(0.10, 0.0, abs(c - 1.52));
      let lipd = smoothstep(0.0, 0.16, c);
      let base = vec3f(0.034, 0.026, 0.026) * (1.0 + 0.45 * weave + 0.16 * rib * band - 0.5 * seam) * mix(0.4, 1.0, lipd);
      return vec4f(plain(in, n, v, base, 0.85, 0.035, 0.1), 1.0);
    }
    // Soft contact shade where the collar meets the neck.
    let contact = mix(0.45, 1.0, smoothstep(0.0, 0.9, -c));
    return vec4f(skin(in, n, v, px) * contact, 1.0);
  }
  if (in.region <= 2u) { return vec4f(eyeball(in, n, v, px), 1.0); }
  if (in.region == 3u) { return vec4f(plain(in, n, v, vec3f(0.60, 0.53, 0.42), 0.22, 0.045, 0.35), 1.0); }
  if (in.region == 4u) { return vec4f(plain(in, n, v, vec3f(0.34, 0.095, 0.085), 0.32, 0.04, 0.3), 1.0); }
  if (in.region == 5u) { return vec4f(plain(in, n, v, vec3f(0.26, 0.06, 0.05), 0.5, 0.02, 0.35), 1.0); }
  if (in.region == 7u) { return vec4f(knit(in, normalize(n - folds(in.rest) * 0.9), v, px), 1.0); }
  if (in.region == 8u) { return vec4f(trousers(in, normalize(n - folds(in.rest) * 1.1), v, px), 1.0); }
  if (in.region == 9u) { return vec4f(leather(in, n, v, px), 1.0); }
  if (in.region == 10u) { return vec4f(plain(in, n, v, vec3f(0.016, 0.013, 0.012), 0.7, 0.03, 0.05), 1.0); }
  if (in.region == 11u) { return vec4f(metal(in, n, v, px), 1.0); }
  return vec4f(plain(in, n, v, vec3f(0.42, 0.16, 0.13), 0.3, 0.04, 0.3), 1.0);
}

// ---- hair ----
struct HairOut {
  @builtin(position) clip: vec4f,
  @location(0) world: vec3f,
  @location(1) tangent: vec3f,
  @location(2) along: f32,
  @location(3) cover: f32,
  @location(4) @interpolate(flat) tone: f32,
  @location(5) @interpolate(flat) kind: u32,
  @location(6) outward: vec3f,
}
struct Root { p: vec3f, x: vec3f, n: vec3f, z: vec3f }
fn root_of(s: Strand) -> Root {
  let a = verts[s.tri.x].position.xyz; let b = verts[s.tri.y].position.xyz; let c = verts[s.tri.z].position.xyz;
  var r: Root;
  r.p = a * s.bary.x + b * s.bary.y + c * s.bary.z;
  r.x = normalize(b - a); r.n = normalize(cross(b - a, c - a)); r.z = cross(r.x, r.n);
  return r;
}
/// Mirrors `Hair::strand_point` in sinew-core.
fn node(i: u32, s: Strand, r: Root, k: u32) -> vec3f {
  if (k == 0u) { return r.p; }
  let o = strand_rest[i * NODES + k].xyz;
  if (s.kind == 1u) { return r.p + r.x * o.x + r.n * o.y + r.z * o.z; }
  return r.p + qrot(g.head_q, o) * g.head_t.w
    + guides[s.guides.x * NODES + k].xyz * s.weights.x
    + guides[s.guides.y * NODES + k].xyz * s.weights.y
    + guides[s.guides.z * NODES + k].xyz * s.weights.z;
}
fn ribbon(vi: u32, i: u32, eye: vec3f, dir: vec3f, ortho: bool, px: f32) -> HairOut {
  let s = strands[i]; let r = root_of(s);
  let k = vi / 2u; // two vertices per node, one on each edge of the ribbon
  let p = node(i, s, r, k);
  let t = normalize(node(i, s, r, min(k + 1u, NODES - 1u)) - node(i, s, r, max(k, 1u) - 1u));
  let view = select(normalize(eye - p), dir, ortho);
  let along = f32(k) / f32(NODES - 1u);
  let taper = select(1.0 - 0.75 * along * along, 1.0 - 0.9 * along, s.kind == 1u);
  let real = s.width * taper;
  let shown = max(real, px * select(distance(eye, p), 1.0, ortho));
  var o: HairOut;
  o.world = p + normalize(cross(t, view)) * shown * (f32(vi % 2u) * 2.0 - 1.0);
  o.tangent = t; o.along = along; o.cover = real / shown; o.tone = s.tone; o.kind = s.kind;
  o.outward = r.n;
  return o;
}
@vertex fn vs_hair(@builtin(vertex_index) vi: u32, @builtin(instance_index) i: u32) -> HairOut {
  var o = ribbon(vi, i, g.eye.xyz, vec3f(0), false, g.eye.w);
  o.clip = g.view_proj * vec4f(o.world, 1.0);
  return o;
}
@vertex fn vs_hair_shadow(@builtin(vertex_index) vi: u32, @builtin(instance_index) i: u32) -> @builtin(position) vec4f {
  let o = ribbon(vi, i, vec3f(0), normalize(g.key.xyz), true, 0.013);
  return g.light_proj * vec4f(o.world, 1.0);
}
fn lobe(t: vec3f, l: vec3f, v: vec3f, shift: f32, width: f32) -> f32 {
  // Longitudinal Gaussian around the tilted reflection cone, as in Marschner et al. 2003.
  let sl = dot(t, l); let sv = dot(t, v);
  let x = (asin(clamp(sl, -1.0, 1.0)) + asin(clamp(sv, -1.0, 1.0))) * 0.5 - shift;
  return exp(-x * x / (2.0 * width * width)) / (width * 2.5066);
}
fn hair_light(t: vec3f, v: vec3f, l: vec3f, color: vec3f, out_: vec3f) -> vec3f {
  let cl = sqrt(max(1.0 - dot(t, l) * dot(t, l), 0.0));
  let lp = normalize(l - t * dot(t, l)); let vp = normalize(v - t * dot(t, v));
  let phi = dot(lp, vp);
  let front = clamp(phi * 0.5 + 0.5, 0.0, 1.0);
  let r = 0.015 * lobe(t, l, v, -0.06, 0.12) * sqrt(front);
  let trt = pow(color, vec3f(0.55)) * 0.036 * lobe(t, l, v, 0.09, 0.22) * front * front;
  let tt = pow(color, vec3f(0.35)) * 0.050 * lobe(t, l, v, 0.03, 0.14) * pow(1.0 - front, 6.0);
  let body = color * 0.42 * cl * clamp(dot(out_, l) * 0.6 + 0.4, 0.0, 1.0);
  return (vec3f(r) + trt + tt) * cl + body;
}
@fragment fn fs_hair(in: HairOut) -> @location(0) vec4f {
  let v = normalize(g.eye.xyz - in.world); let t = normalize(in.tangent);
  let tint = mix(0.70, 1.45, in.tone);
  var color = g.hair_color.rgb * tint * mix(0.75, 1.25, in.along);
  if (in.kind == 1u) { color = g.hair_color.rgb * select(0.28 * tint, 0.12, in.tone == 0.0); }
  let key = normalize(g.key.xyz);
  let s = light_depth(in.world, 0.05, 3.0);
  // Each strand the light passes through tints it further.
  let pass_ = exp(-s[1] * mix(vec3f(1.9), vec3f(3.4), 1.0 - pow(color, vec3f(0.2))));
  let deep = mix(0.30, 1.0, smoothstep(0.0, 0.7, in.along));
  let n = normalize(in.outward);
  var c = hair_light(t, v, key, color, n) * KEY * pass_;
  c += hair_light(t, v, normalize(DIR_FILL), color, n) * FILL * deep;
  c += hair_light(t, v, normalize(DIR_A), color, n) * RIM_A * deep * smoothstep(-0.5, 0.4, dot(n, normalize(DIR_A)));
  c += hair_light(t, v, normalize(DIR_B), color, n) * RIM_B * deep * smoothstep(-0.5, 0.4, dot(n, normalize(DIR_B)));
  c += color * ambient(n) * 0.9 * deep;
  // Coverage masks repeat, so overlapping strands with equal alpha would leave dots. Vary it.
  let vary = hash3(vec3f(in.tone * 917.0, floor(in.along * 24.0), f32(in.kind)));
  return vec4f(c, clamp(in.cover + (vary - 0.4) * 0.7 * (1.0 - in.cover), 0.0, 1.0));
}

// ---- background ----
struct Screen { @builtin(position) clip: vec4f, @location(0) uv: vec2f }
@vertex fn vs_screen(@builtin(vertex_index) i: u32) -> Screen {
  let p = vec2f(f32((i << 1u) & 2u), f32(i & 2u));
  return Screen(vec4f(p * vec2f(2, -2) + vec2f(-1, 1), 1.0, 1.0), p);
}
fn backdrop(uv: vec2f) -> vec3f {
  let a = vec2f(g.size.x / g.size.y, 1.0);
  let d = length((uv - vec2f(0.5, 0.46)) * a);
  return mix(vec3f(0.036, 0.021, 0.017), vec3f(0.0065, 0.0048, 0.0045), smoothstep(0.0, 0.85, d));
}
@fragment fn fs_background(in: Screen) -> @location(0) vec4f {
  return vec4f(backdrop(in.uv) + (hash3(vec3f(in.clip.xy, 1.0)) - 0.5) * 0.0009, 1.0);
}

// ---- floor ----
struct FloorOut { @builtin(position) clip: vec4f, @location(0) world: vec3f }
@vertex fn vs_floor(@builtin(vertex_index) i: u32) -> FloorOut {
  let corner = vec2f(f32(u32(0x32u >> i) & 1u), f32(u32(0x2cu >> i) & 1u)) * 2.0 - 1.0;
  let p = vec3f(corner.x * 1400.0, g.floor.y, corner.y * 1400.0);
  return FloorOut(g.view_proj * vec4f(p, 1.0), p);
}
/// Light kept out by one shoe. The darkest part is right under it and softens as it lifts.
fn under(p: vec3f, heel: vec4f, toe: vec4f) -> f32 {
  let way = toe.xz - heel.xz;
  let t = clamp(dot(p.xz - heel.xz, way) / max(dot(way, way), 1e-3), 0.0, 1.0);
  let d = max(distance(p.xz, heel.xz + way * t) - 3.4, 0.0);
  let high = max(mix(heel.y, toe.y, t) - 0.6, 0.0);
  return exp(-high / 5.0) * exp(-d * d / (9.0 + 6.0 * high));
}
/// A pool of light around the person, which fades into the backdrop.
@fragment fn fs_floor(in: FloorOut) -> @location(0) vec4f {
  let p = in.world;
  let at = (g.feet[0].xz + g.feet[1].xz + g.feet[2].xz + g.feet[3].xz) * 0.25;
  let far = distance(p.xz, at);
  let s = light_depth(p, 0.10, 7.0);
  let key = normalize(g.key.xyz);
  let close = (1.0 - 0.9 * under(p, g.feet[0], g.feet[1])) * (1.0 - 0.9 * under(p, g.feet[2], g.feet[3]))
    * (1.0 - 0.40 * exp(-far * far / 900.0));
  let pool = exp(-far * far / 19000.0);
  let grain = 1.0 + 0.10 * (noise(vec3f(p.x, 0.0, p.z) * 0.9) - 0.5);
  let albedo = vec3f(0.072, 0.054, 0.046) * grain;
  let lit = albedo / PI * KEY * key.y * s[0] * close;
  let low = backdrop(in.clip.xy / g.size.xy) * mix(1.0, close, pool);
  return vec4f(low + lit * pool + (hash3(vec3f(in.clip.xy, 1.0)) - 0.5) * 0.0009, 1.0);
}

// ---- proxies: guides for a video model ----
fn depth_value(p: vec3f) -> vec4f {
  // White is near.
  let z = -(g.view * vec4f(p, 1.0)).z; let mid = length(g.eye.xyz - g.proxy.xyz);
  return vec4f(vec3f(clamp(1.0 - (z - (mid - 0.4 * g.proxy.w)) / g.proxy.w, 0.0, 1.0)), 1.0);
}
fn normal_value(n: vec3f) -> vec4f { return vec4f((g.view * vec4f(n, 0.0)).xyz * 0.5 + 0.5, 1.0); }
@fragment fn fs_mesh_proxy(in: MeshOut) -> @location(0) vec4f {
  let mode = u32(g.size.w);
  if (mode == 1u) { return depth_value(in.world); }
  if (mode == 2u) {
    var n = normalize(in.normal);
    if (in.region == 1u || in.region == 2u) {
      // Normals alone leave the eyes blank, so the iris is drawn black to show the gaze.
      let gaze = select(g.gaze_r.xyz, g.gaze_l.xyz, in.region == 1u);
      if (dot(n, qrot(g.head_q, gaze)) > cos(0.50)) { return vec4f(0.0, 0.0, 0.0, 1.0); }
    }
    if (in.region >= 5u && dot(n, g.eye.xyz - in.world) < 0.0) { n = -n; }
    return normal_value(n);
  }
  if (in.region == 0u) {
    if (cloth(in.rest) > 0.0) { return vec4f(0.2, 0.2, 0.8, 1); }
    return select(vec4f(1.0, 0.6, 0.4, 1), vec4f(0.9, 0.1, 0.3, 1), in.paint.x > 0.5);
  }
  if (in.region <= 2u) { return vec4f(0.1, 0.9, 0.9, 1); }
  if (in.region == 3u) { return vec4f(1, 1, 1, 1); }
  if (in.region == 7u) { return vec4f(0.2, 0.2, 0.8, 1); }
  if (in.region == 8u) { return vec4f(0.1, 0.5, 0.5, 1); }
  if (in.region == 11u) { return vec4f(1.0, 0.9, 0.1, 1); }
  if (in.region >= 9u) { return vec4f(0.6, 0.3, 0.1, 1); }
  return vec4f(0.4, 0.0, 0.1, 1);
}
@fragment fn fs_floor_proxy(in: FloorOut) -> @location(0) vec4f {
  let mode = u32(g.size.w);
  if (mode == 1u) { return depth_value(in.world); }
  if (mode == 2u) { return normal_value(vec3f(0.0, 1.0, 0.0)); }
  return vec4f(0.25, 0.25, 0.25, 1);
}
@fragment fn fs_hair_proxy(in: HairOut) -> @location(0) vec4f {
  let mode = u32(g.size.w);
  if (mode == 1u) { return depth_value(in.world); }
  if (mode == 2u) {
    let v = normalize(g.eye.xyz - in.world); let t = normalize(in.tangent);
    return normal_value(normalize(v - t * dot(t, v)));
  }
  return select(vec4f(0.3, 0.8, 0.1, 1), vec4f(0.8, 0.8, 0.1, 1), in.kind == 1u);
}
