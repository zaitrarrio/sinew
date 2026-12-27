/** Partial control update; see `Controls` in sinew-core. Angles are in degrees. */
export interface Patch {
  muscles?: Record<string, number>;
  head?: [twist: number, lean: number, bend: number];
  gaze?: [yaw: number, pitch: number];
  wind?: [x: number, y: number, z: number];
}

/** A running character, wherever it is rendered. */
export interface Avatar {
  readonly canvas: HTMLCanvasElement;
  control(patch: Patch): void;
  camera(orbit: number, elevation: number, distance: number): void;
  idle(on: boolean): void;
  play(): void;
  /** The current picture as a PNG. */
  still(): Promise<Blob>;
  close(): void;
}

export function png(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("The picture could not be encoded."))), "image/png"),
  );
}

export interface Events {
  /** One line of measurements, about twice a second. */
  stats(text: string): void;
  /** The avatar stopped and will not recover by itself. */
  failed(message: string): void;
}
