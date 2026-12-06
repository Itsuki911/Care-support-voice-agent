import { Collapsible } from '@astryxdesign/core/Collapsible';
import { HStack, VStack } from '@astryxdesign/core/Stack';
import { StatusDot } from '@astryxdesign/core/StatusDot';
import { Text } from '@astryxdesign/core/Text';
import {
  BrainIcon,
  DatabaseIcon,
  FileSearchIcon,
  GlobeIcon,
  Loader2Icon,
  MessageSquareTextIcon,
  WrenchIcon,
} from 'lucide-react';
import {
  formatStatusLabel,
  isActiveStatus,
  type AgentStatusEvent,
} from '../../livekit/protocol';

function KindIcon({ kind }: { kind: string }) {
  switch (kind) {
    case 'web_search':
      return <GlobeIcon size={14} aria-hidden="true" />;
    case 'rag':
      return <FileSearchIcon size={14} aria-hidden="true" />;
    case 'memory':
      return <DatabaseIcon size={14} aria-hidden="true" />;
    case 'thinking':
      return <BrainIcon size={14} aria-hidden="true" />;
    case 'speaking':
      return <MessageSquareTextIcon size={14} aria-hidden="true" />;
    default:
      return <WrenchIcon size={14} aria-hidden="true" />;
  }
}

export function StreamingStatusPanel({
  events,
  isLiveOnly = false,
}: {
  events: AgentStatusEvent[];
  isLiveOnly?: boolean;
}) {
  if (events.length === 0) return null;

  const activeSteps = events.filter((ev) => isActiveStatus(ev.status));
  const latestActive = activeSteps[activeSteps.length - 1];

  // During streaming: show ONLY the single current active step (replaces previous step).
  if (latestActive) {
    return (
      <HStack
        as="section"
        gap={2}
        align="center"
        className="streaming-live"
        aria-label="処理中ステータス"
        aria-live="polite"
      >
        <Loader2Icon className="ai-cot-spin" size={14} aria-hidden="true" />
        <StatusDot variant="accent" label={formatStatusLabel(latestActive)} isPulsing />
        <Text type="supporting" size="sm" color="secondary">
          {formatStatusLabel(latestActive)}
        </Text>
      </HStack>
    );
  }

  if (isLiveOnly) return null;

  // After output completes: show collapsed "streaming ↓" toggle revealing all steps (no completion status / count).
  return (
    <VStack as="section" className="streaming-history" aria-label="streaming 履歴">
      <Collapsible
        defaultIsOpen={false}
        chevronPosition="end"
        trigger={
          <Text type="supporting" size="sm" color="secondary" weight="medium">
            streaming
          </Text>
        }
      >
        <VStack gap={0} className="ai-cot-steps">
          {events.map((ev) => (
            <HStack key={ev.execution_id} gap={2} align="center" className="ai-cot-step">
              <KindIcon kind={ev.kind} />
              <VStack gap={0.5}>
                <Text type="supporting" size="sm">
                  {formatStatusLabel(ev)}
                </Text>
                {ev.detail && (
                  <Text type="supporting" size="2xs" color="secondary">
                    {ev.detail}
                  </Text>
                )}
              </VStack>
            </HStack>
          ))}
        </VStack>
      </Collapsible>
    </VStack>
  );
}
