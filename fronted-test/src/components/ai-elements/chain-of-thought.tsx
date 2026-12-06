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
import type { ReactNode } from 'react';

export type StepStatus = 'active' | 'pending' | 'complete' | 'error';

export function ChainOfThought({
  open,
  defaultOpen = true,
  onOpenChange,
  header,
  children,
}: {
  open?: boolean;
  defaultOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  header: ReactNode;
  children: ReactNode;
}) {
  return (
    <Collapsible
      trigger={header}
      isOpen={open}
      defaultIsOpen={defaultOpen}
      onOpenChange={onOpenChange}
    >
      {children}
    </Collapsible>
  );
}

export function ChainOfThoughtHeader({
  isActive,
  children,
}: {
  isActive?: boolean;
  children: ReactNode;
}) {
  return (
    <HStack gap={2} align="center">
      {isActive ? (
        <Loader2Icon className="ai-cot-spin" size={15} aria-hidden="true" />
      ) : (
        <BrainIcon size={15} aria-hidden="true" />
      )}
      <Text type="label" weight="semibold">
        {children}
      </Text>
    </HStack>
  );
}

export function ChainOfThoughtContent({ children }: { children: ReactNode }) {
  return (
    <VStack gap={0} className="ai-cot-steps">
      {children}
    </VStack>
  );
}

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

function dotVariant(status: StepStatus): 'accent' | 'neutral' | 'success' | 'error' {
  if (status === 'active') return 'accent';
  if (status === 'pending') return 'neutral';
  if (status === 'error') return 'error';
  return 'success';
}

export function ChainOfThoughtStep({
  kind,
  status,
  label,
  badgeText,
  detail,
}: {
  kind: string;
  status: StepStatus;
  label: string;
  badgeText: string;
  detail?: string;
}) {
  return (
    <HStack gap={2} align="center" justify="between" className="ai-cot-step">
      <HStack gap={2} align="center">
        <KindIcon kind={kind} />
        <VStack gap={0.5}>
          <Text type="body" size="sm">
            {label}
          </Text>
          {detail && (
            <Text type="supporting" size="2xs" color="secondary">
              {detail}
            </Text>
          )}
        </VStack>
      </HStack>
      <HStack gap={1.5} align="center">
        <StatusDot
          variant={dotVariant(status)}
          label={badgeText}
          isPulsing={status === 'active'}
        />
        <Text type="supporting" size="2xs" color="secondary">
          {badgeText}
        </Text>
      </HStack>
    </HStack>
  );
}
