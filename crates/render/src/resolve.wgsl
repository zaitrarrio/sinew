// HDR to display: exposure, filmic curve and sRGB encoding.
@group(0) @binding(0) var hdr: texture_2d<f32>;
@group(0) @binding(1) var linear_: sampler;
struct Screen { @builtin(position) clip: vec4f, @location(0) uv: vec2f }
@vertex fn vs(@builtin(vertex_index) i: u32) -> Screen {
  let p = vec2f(f32((i << 1u) & 2u), f32(i & 2u));
  return Screen(vec4f(p * vec2f(2, -2) + vec2f(-1, 1), 0.0, 1.0), p);
}
fn film(x: vec3f) -> vec3f { // Narkowicz's ACES fit
  return clamp(x * (2.51 * x + 0.03) / (x * (2.43 * x + 0.59) + 0.14), vec3f(0), vec3f(1));
}
@fragment fn fs(in: Screen) -> @location(0) vec4f {
  let c = film(textureSampleLevel(hdr, linear_, in.uv, 0.0).rgb * 0.92);
  let s = select(1.055 * pow(c, vec3f(1.0 / 2.4)) - 0.055, c * 12.92, c <= vec3f(0.0031308));
  return vec4f(s, 1.0);
}
