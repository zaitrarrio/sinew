FROM rust:1.100-bookworm AS build
RUN rustup target add wasm32-unknown-unknown \
 && cargo install wasm-bindgen-cli --version 0.2.131 --locked
COPY --from=node:22-bookworm /usr/local /opt/node
ENV PATH="/opt/node/bin:${PATH}"
RUN npm install -g pnpm@10.28.0
WORKDIR /src
COPY . .
RUN cargo build --release --locked -p sinew-stream \
 && cargo build --release --locked -p sinew-web --target wasm32-unknown-unknown \
 && wasm-bindgen --target web --out-dir web/src/pkg target/wasm32-unknown-unknown/release/sinew_web.wasm \
 && mkdir -p web/public/data && cp assets/head.sinew scenes/hello.json web/public/data/ \
 && cd web && pnpm install --frozen-lockfile && pnpm build

FROM debian:bookworm-slim
# Mesa provides a software fallback; NVIDIA's driver is mounted in by its container runtime.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl ffmpeg libvulkan1 mesa-vulkan-drivers \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home sinew
WORKDIR /app
COPY --from=build /src/target/release/sinew-stream /usr/local/bin/
COPY --from=build /src/web/dist web/dist
COPY assets/head.sinew assets/
COPY scenes scenes
USER sinew
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=30s CMD curl -fsS http://127.0.0.1:8080/healthz
CMD ["sinew-stream"]
