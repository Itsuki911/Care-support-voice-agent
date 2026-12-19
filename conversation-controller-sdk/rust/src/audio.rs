//! 16-bit PCM time-domain feature extractor (parity with Python AudioPreprocessor).

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct AudioFeatures {
    pub rms: f32,
    pub peak: f32,
    pub clipping_rate: f32,
    pub zero_crossing_rate: f32,
    pub is_low_volume: bool,
    pub sample_count: usize,
}

pub fn extract_features(pcm: &[i16]) -> AudioFeatures {
    let n = pcm.len();
    if n == 0 {
        return AudioFeatures {
            rms: 0.0,
            peak: 0.0,
            clipping_rate: 0.0,
            zero_crossing_rate: 0.0,
            is_low_volume: true,
            sample_count: 0,
        };
    }

    let mut energy_sum: f64 = 0.0;
    let mut peak_abs: i32 = 0;
    let mut clipped: usize = 0;
    let mut zero_crossings: usize = 0;
    let mut prev: i16 = pcm[0];

    for (i, &s) in pcm.iter().enumerate() {
        let abs_s = (s as i32).abs();
        if abs_s > peak_abs {
            peak_abs = abs_s;
        }
        if abs_s >= 32700 {
            clipped += 1;
        }
        let norm = (s as f64) / 32768.0;
        energy_sum += norm * norm;
        if i > 0 && ((prev < 0 && s >= 0) || (prev >= 0 && s < 0)) {
            zero_crossings += 1;
        }
        prev = s;
    }

    let rms = ((energy_sum / (n as f64)).sqrt()).min(1.0) as f32;
    let peak = ((peak_abs as f64) / 32768.0).min(1.0) as f32;
    let clipping_rate = (clipped as f32) / (n as f32);
    let zcr = (zero_crossings as f32) / ((n.saturating_sub(1)).max(1) as f32);

    AudioFeatures {
        rms,
        peak,
        clipping_rate,
        zero_crossing_rate: zcr,
        is_low_volume: rms < 0.01,
        sample_count: n,
    }
}
