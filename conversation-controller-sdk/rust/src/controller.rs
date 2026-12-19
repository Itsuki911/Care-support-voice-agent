//! Deterministic rule-based Conversation Controller (parity with Python RuleBasedController).

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    Passthrough,
    Shadow,
    Active,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Action {
    Stop,
    Backchannel,
    Prompt,
    Wait,
}

#[derive(Clone, Copy, Debug)]
pub struct Context {
    pub user_speaking: bool,
    pub agent_busy: bool,
    pub safety_halted: bool,
    pub user_speech_ms: u64,
    pub silence_ms: u64,
    pub since_last_backchannel_ms: u64,
    pub turn_backchannel_count: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Decision {
    pub action: Action,
    pub should_execute: bool,
}

pub fn decide(
    ctx: &Context,
    backchannel_mode: Mode,
    silence_mode: Mode,
    expected_epoch: u64,
    owner_epoch: u64,
    expected_generation: u64,
    generation: u64,
) -> Option<Decision> {
    if expected_epoch != owner_epoch || expected_generation != generation {
        return None;
    }
    if ctx.safety_halted {
        return Some(Decision {
            action: Action::Stop,
            should_execute: true,
        });
    }
    if ctx.agent_busy {
        return None;
    }
    if ctx.user_speaking {
        if matches!(backchannel_mode, Mode::Passthrough) {
            return None;
        }
        if ctx.user_speech_ms >= 1800
            && ctx.since_last_backchannel_ms >= 4000
            && ctx.turn_backchannel_count < 3
        {
            return Some(Decision {
                action: Action::Backchannel,
                should_execute: matches!(backchannel_mode, Mode::Active),
            });
        }
        return None;
    }
    if !matches!(silence_mode, Mode::Passthrough) && ctx.silence_ms >= 6000 {
        return Some(Decision {
            action: Action::Prompt,
            should_execute: matches!(silence_mode, Mode::Active),
        });
    }
    None
}
