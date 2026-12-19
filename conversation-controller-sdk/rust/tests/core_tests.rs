use conversation_controller_core::audio::extract_features;
use conversation_controller_core::controller::{decide, Action, Context, Decision, Mode};
use conversation_controller_core::guard::{Guard, StopReason};

#[test]
fn controller_parity_with_python_modes_and_fencing() {
    let ctx = Context {
        user_speaking: true,
        agent_busy: false,
        safety_halted: false,
        user_speech_ms: 2500,
        silence_ms: 0,
        since_last_backchannel_ms: 5000,
        turn_backchannel_count: 0,
    };
    // Passthrough -> None
    assert_eq!(decide(&ctx, Mode::Passthrough, Mode::Shadow, 1, 1, 1, 1), None);
    // Shadow -> Backchannel, should_execute=false
    assert_eq!(
        decide(&ctx, Mode::Shadow, Mode::Shadow, 1, 1, 1, 1),
        Some(Decision {
            action: Action::Backchannel,
            should_execute: false
        })
    );
    // Active -> Backchannel, should_execute=true
    assert_eq!(
        decide(&ctx, Mode::Active, Mode::Shadow, 1, 1, 1, 1),
        Some(Decision {
            action: Action::Backchannel,
            should_execute: true
        })
    );
    // Stale epoch -> None
    assert_eq!(decide(&ctx, Mode::Active, Mode::Active, 2, 1, 1, 1), None);
}

#[test]
fn guard_parity_loop_and_budget() {
    let mut g = Guard::new(30, 3, 12);
    assert_eq!(g.check("fp-a".to_string(), false), Ok(()));
    assert_eq!(g.check("fp-a".to_string(), false), Ok(()));
    assert_eq!(g.check("fp-a".to_string(), false), Ok(()));
    assert_eq!(g.check("fp-a".to_string(), false), Err(StopReason::IdenticalLoop));
    assert_eq!(g.check("fp-b".to_string(), true), Err(StopReason::BudgetExhausted));
}

#[test]
fn audio_parity_silence_sine_and_clipping() {
    let silence = vec![0_i16; 320];
    let f0 = extract_features(&silence);
    assert_eq!(f0.rms, 0.0);
    assert!(f0.is_low_volume);

    let sine: Vec<i16> = (0..320)
        .map(|i| (16384.0 * (2.0 * std::f64::consts::PI * 440.0 * (i as f64) / 16000.0).sin()) as i16)
        .collect();
    let f1 = extract_features(&sine);
    assert!((0.34..=0.37).contains(&f1.rms), "unexpected rms={}", f1.rms);
    assert!(!f1.is_low_volume);
    assert_eq!(f1.clipping_rate, 0.0);

    let clipped = vec![32767_i16; 320];
    let f2 = extract_features(&clipped);
    assert_eq!(f2.clipping_rate, 1.0);
}
