//! Deterministic Execution Guard for step limits and identical repeat loop detection.

use std::collections::VecDeque;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum StopReason {
    StepLimit,
    BudgetExhausted,
    IdenticalLoop,
}

pub struct Guard {
    max_steps: u32,
    max_repeat: usize,
    window: usize,
    steps: u32,
    recent: VecDeque<String>,
}

impl Guard {
    pub fn new(max_steps: u32, max_repeat: usize, window: usize) -> Self {
        Self {
            max_steps,
            max_repeat,
            window,
            steps: 0,
            recent: VecDeque::with_capacity(window),
        }
    }

    pub fn check(&mut self, fingerprint: String, budget_exhausted: bool) -> Result<(), StopReason> {
        if budget_exhausted {
            return Err(StopReason::BudgetExhausted);
        }
        if self.steps >= self.max_steps {
            return Err(StopReason::StepLimit);
        }
        let repeats = self.recent.iter().filter(|x| *x == &fingerprint).count();
        if repeats >= self.max_repeat {
            return Err(StopReason::IdenticalLoop);
        }
        if self.recent.len() >= self.window {
            self.recent.pop_front();
        }
        self.recent.push_back(fingerprint);
        self.steps += 1;
        Ok(())
    }
}
