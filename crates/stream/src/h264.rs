//! Splitting an Annex B H.264 byte stream into access units.

/// Collects encoder output and yields one access unit per picture.
///
/// The encoder must emit access unit delimiters (NAL type 9), which mark every boundary.
/// A unit is complete once the next delimiter arrives, so this adds one frame of delay.
#[derive(Default)]
pub struct Splitter {
    buffer: Vec<u8>,
    scanned: usize,
}

/// Stop buffering if the encoder never sends a delimiter.
const LIMIT: usize = 16 << 20;

impl Splitter {
    /// Add bytes and return every access unit they complete.
    pub fn push(&mut self, bytes: &[u8]) -> Result<Vec<Vec<u8>>, &'static str> {
        self.buffer.extend_from_slice(bytes);
        let mut out = vec![];
        // The first delimiter opens the first unit, so start looking after it.
        let mut i = self.scanned.max(4);
        while i + 5 <= self.buffer.len() {
            if self.buffer[i..i + 4] == [0, 0, 0, 1] && self.buffer[i + 4] & 0x1f == 9 {
                let rest = self.buffer.split_off(i);
                out.push(std::mem::replace(&mut self.buffer, rest));
                i = 4;
            } else {
                i += 1;
            }
        }
        self.scanned = i;
        if self.buffer.len() > LIMIT {
            return Err("the encoder sent no access unit delimiters");
        }
        Ok(out)
    }
}

/// Whether an access unit holds an IDR picture, from which decoding can start.
pub fn is_key(unit: &[u8]) -> bool {
    unit.windows(4).any(|w| w[..3] == [0, 0, 1] && w[3] & 0x1f == 5)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn unit(kind: u8, fill: usize) -> Vec<u8> {
        let mut u = vec![0, 0, 0, 1, 9, 0x10, 0, 0, 1, kind];
        u.extend(std::iter::repeat_n(0xAB, fill));
        u
    }

    #[test]
    fn units_survive_any_chunking() {
        let units = [unit(0x65, 40), unit(0x41, 3), unit(0x41, 900), unit(0x65, 1)];
        let stream: Vec<u8> = units.iter().flatten().copied().chain([0, 0, 0, 1, 9]).collect();
        for chunk in [1, 2, 3, 7, 64, 5000] {
            let mut s = Splitter::default();
            let got: Vec<Vec<u8>> = stream.chunks(chunk).flat_map(|c| s.push(c).unwrap()).collect();
            assert_eq!(got, units, "chunk size {chunk}");
        }
    }

    #[test]
    fn only_idr_pictures_are_keys() {
        assert!(is_key(&unit(0x65, 5)));
        assert!(!is_key(&unit(0x41, 5)));
    }
}
