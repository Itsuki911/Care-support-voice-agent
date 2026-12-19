use std::hint::black_box;
use std::time::Instant;

use conversation_controller_core::audio::extract_features;
use conversation_controller_core::controller::{decide, Context, Mode};
use conversation_controller_core::guard::Guard;

fn summarize(name: &str, mut samples_ns: Vec<u128>) -> String {
    samples_ns.sort_unstable();
    let n = samples_ns.len();
    let pct = |p: f64| -> f64 {
        let idx = ((n as f64) * p).ceil() as usize;
        let clamped = idx.saturating_sub(1).min(n - 1);
        (samples_ns[clamped] as f64) / 1000.0
    };
    let total_ns: u128 = samples_ns.iter().sum();
    let total_ms = (total_ns as f64) / 1_000_000.0;
    let ops = if total_ms > 0.0 {
        (n as f64) / (total_ms / 1000.0)
    } else {
        0.0
    };
    format!(
        "  \"{}\": {{\"iterations\": {}, \"total_ms\": {:.3}, \"p50_us\": {:.3}, \"p95_us\": {:.3}, \"p99_us\": {:.3}, \"ops_per_sec\": {:.1}}}",
        name,
        n,
        total_ms,
        pct(0.50),
        pct(0.95),
        pct(0.99),
        ops
    )
}

fn main() {
    // 1. Controller 10,000 iterations
    let ctx = Context {
        user_speaking: true,
        agent_busy: false,
        safety_halted: false,
        user_speech_ms: 2400,
        silence_ms: 0,
        since_last_backchannel_ms: 5000,
        turn_backchannel_count: 0,
    };
    let mut c_ns = Vec::with_capacity(10_000);
    for _ in 0..10_000 {
        let t0 = Instant::now();
        black_box(decide(black_box(&ctx), Mode::Active, Mode::Active, 1, 1, 1, 1));
        c_ns.push(t0.elapsed().as_nanos());
    }

    // 2. Guard 10,000 iterations
    let mut guard = Guard::new(20_000, 3, 12);
    let mut g_ns = Vec::with_capacity(10_000);
    for i in 0..10_000 {
        let key = format!("get_schedule:d-{}", i % 50);
        let t0 = Instant::now();
        let _ = black_box(guard.check(key, false));
        g_ns.push(t0.elapsed().as_nanos());
    }

    // 3. Audio 16kHz/20ms (320 samples) x 1,000 frames
    let frame: Vec<i16> = (0..320)
        .map(|i| (16384.0 * (2.0 * std::f64::consts::PI * 440.0 * (i as f64) / 16000.0).sin()) as i16)
        .collect();
    let mut a_ns = Vec::with_capacity(1_000);
    for _ in 0..1_000 {
        let t0 = Instant::now();
        black_box(extract_features(black_box(&frame)));
        a_ns.push(t0.elapsed().as_nanos());
    }

    println!(
        "{{\n{},\n{},\n{}\n}}",
        summarize("controller_10k", c_ns),
        summarize("guard_10k", g_ns),
        summarize("audio_16khz_20ms_1k", a_ns),
    );
}
