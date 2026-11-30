"use server";

import { revalidatePath } from "next/cache";
import { createAnnotationInDb, type AnnotationRecord } from "../trace-session-data";

export async function submitAnnotation(input: {
  target_type: "session" | "trace" | "span" | "finding" | "metric_result" | "evaluation";
  target_id: string;
  label: string;
  state: string;
  manual_score: number | null;
  comment: string;
  actor?: string;
}): Promise<AnnotationRecord> {
  const created = await createAnnotationInDb({
    target_type: input.target_type,
    target_id: input.target_id.trim(),
    label: input.label.trim(),
    state: input.state.trim() || "reviewed",
    manual_score: input.manual_score,
    comment: input.comment.trim(),
    actor: input.actor?.trim() || "reviewer",
  });
  revalidatePath("/annotations");
  if (input.target_type === "trace") {
    revalidatePath(`/traces/${encodeURIComponent(input.target_id)}`);
  } else if (input.target_type === "session") {
    revalidatePath(`/sessions/${encodeURIComponent(input.target_id)}`);
  } else if (input.target_type === "evaluation") {
    revalidatePath(`/evaluations/${encodeURIComponent(input.target_id)}`);
  }
  return created;
}
