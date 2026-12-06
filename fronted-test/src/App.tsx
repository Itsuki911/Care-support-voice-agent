import { AlertDialog } from '@astryxdesign/core/AlertDialog';
import { Banner } from '@astryxdesign/core/Banner';
import { Button } from '@astryxdesign/core/Button';
import { Divider } from '@astryxdesign/core/Divider';
import { Heading } from '@astryxdesign/core/Heading';
import { SegmentedControl, SegmentedControlItem } from '@astryxdesign/core/SegmentedControl';
import { HStack, StackItem, VStack } from '@astryxdesign/core/Stack';
import { StatusDot } from '@astryxdesign/core/StatusDot';
import { Text } from '@astryxdesign/core/Text';
import { TextInput } from '@astryxdesign/core/TextInput';
import { useChat } from '@ai-sdk/react';
import {
  AssistantRuntimeProvider,
  MessagePrimitive,
  ThreadPrimitive,
  useAuiState,
} from '@assistant-ui/react';
import { useAISDKRuntime } from '@assistant-ui/react-ai-sdk';
import { Room, RoomEvent, Track } from 'livekit-client';
import { createContext, useContext, useEffect, useMemo, useRef, useState } from 'react';

import {
  ChainOfThought,
  ChainOfThoughtContent,
  ChainOfThoughtHeader,
  ChainOfThoughtStep,
  type StepStatus,
} from './components/ai-elements/chain-of-thought';
import { LiveKitChatTransport } from './livekit/chatTransport';
import {
  applyStatusEvent,
  applyTranscriptEvent,
  finalizeActiveStatusEvents,
  formatStatusLabel,
  getStatusBadgeText,
  isActiveStatus,
  type AgentStatusEvent,
  type ApprovalRequestPayload,
  type TranscriptEvent,
  type VoiceMessageMetadata,
  type VoiceUIMessage,
} from './livekit/protocol';

const decoder = new TextDecoder();
const encoder = new TextEncoder();

function getVoiceMeta(message: unknown): VoiceMessageMetadata | undefined {
  const meta = (message as { metadata?: { custom?: VoiceMessageMetadata } | VoiceMessageMetadata } | undefined)
    ?.metadata;
  if (!meta) return undefined;
  return 'custom' in meta && meta.custom ? meta.custom : (meta as VoiceMessageMetadata);
}

function toStepStatus(status: string): StepStatus {
  if (status === 'running' || status === 'approved') return 'active';
  if (status === 'pending' || status === 'selected') return 'pending';
  if (
    status === 'failed' ||
    status === 'denied' ||
    status === 'expired' ||
    status === 'cancelled' ||
    status === 'result_unknown'
  ) {
    return 'error';
  }
  return 'complete';
}

interface TurnUIContextValue {
  statusEvents: AgentStatusEvent[];
  approval: ApprovalRequestPayload | null;
  onApprovalDecision: (approved: boolean) => void;
  latestUserMessageId?: string;
}

const TurnUIContext = createContext<TurnUIContextValue>({
  statusEvents: [],
  approval: null,
  onApprovalDecision: () => {},
});

function TurnProgressPanel({ events }: { events: AgentStatusEvent[] }) {
  const [open, setOpen] = useState(true);
  if (events.length === 0) return null;
  const activeSteps = events.filter((ev) => isActiveStatus(ev.status));
  const latestActive = activeSteps[activeSteps.length - 1];
  const headerLabel = latestActive
    ? formatStatusLabel(latestActive)
    : `処理ステップ（${events.length}件）`;

  return (
    <VStack as="section" className="status-events" aria-label="処理ステータス">
      <ChainOfThought
        open={open}
        onOpenChange={setOpen}
        header={
          <ChainOfThoughtHeader isActive={activeSteps.length > 0}>
            {headerLabel}
          </ChainOfThoughtHeader>
        }
      >
        <ChainOfThoughtContent>
          {events.slice(-12).map((ev) => (
            <ChainOfThoughtStep
              key={ev.execution_id}
              kind={ev.kind}
              status={toStepStatus(ev.status)}
              label={formatStatusLabel(ev)}
              badgeText={getStatusBadgeText(ev.status)}
              detail={ev.detail}
            />
          ))}
        </ChainOfThoughtContent>
      </ChainOfThought>
    </VStack>
  );
}

function ApprovalPanel({
  approval,
  onDecision,
}: {
  approval: ApprovalRequestPayload;
  onDecision: (approved: boolean) => void;
}) {
  const warningText = approval.reversible
    ? '読み取り・検索操作です。'
    : '送信後は取り消せません。内容をよく確認してください。';
  const description = [
    `操作: ${approval.tool_name}`,
    `対象: ${approval.target}`,
    approval.summary ? `内容: ${approval.summary}` : '',
    warningText,
  ]
    .filter(Boolean)
    .join('\n');

  return (
    <AlertDialog
      isOpen
      onOpenChange={(isOpen) => {
        if (!isOpen) onDecision(false);
      }}
      title="外部操作の許可確認"
      description={description}
      actionLabel="許可する"
      cancelLabel="拒否する"
      actionVariant={approval.reversible ? 'primary' : 'destructive'}
      onAction={() => onDecision(true)}
    />
  );
}

function UtteranceBadge() {
  const message = useAuiState((s) => s.message);
  const voiceMeta = getVoiceMeta(message);
  if (!voiceMeta?.status || voiceMeta.status === 'final') return null;
  if (voiceMeta.status === 'interim') {
    return (
      <HStack gap={1.5} align="center">
        <StatusDot variant="accent" label="認識中" isPulsing />
        <Text type="supporting" size="2xs" color="secondary">
          認識中…
        </Text>
      </HStack>
    );
  }
  if (voiceMeta.status === 'interrupted') {
    return (
      <HStack gap={1.5} align="center">
        <StatusDot variant="warning" label="中断" />
        <Text type="supporting" size="2xs" color="secondary">
          中断（未発話分は除外）
        </Text>
      </HStack>
    );
  }
  return null;
}

function UserMessage() {
  const message = useAuiState((s) => s.message);
  const voiceMeta = getVoiceMeta(message);
  const { statusEvents, approval, onApprovalDecision, latestUserMessageId } =
    useContext(TurnUIContext);

  const isLatestUser = Boolean(latestUserMessageId && message?.id === latestUserMessageId);
  const turnEvents = statusEvents.filter((ev) =>
    voiceMeta?.turnId ? ev.turn_id === voiceMeta.turnId : isLatestUser && ev.turn_id !== 'turn-0',
  );
  const showApproval = Boolean(approval && isLatestUser);

  return (
    <VStack gap={2} className="chat-user-group">
      <MessagePrimitive.Root className="chat-message chat-user">
        <HStack gap={2} align="center" className="chat-meta">
          <Text type="label" weight="semibold">
            ユーザー
          </Text>
          <UtteranceBadge />
        </HStack>
        <VStack className="chat-body">
          <MessagePrimitive.Content />
        </VStack>
      </MessagePrimitive.Root>
      {(turnEvents.length > 0 || showApproval) && (
        <VStack gap={2} className="chat-turn-attachments">
          <TurnProgressPanel events={turnEvents} />
          {showApproval && approval && (
            <ApprovalPanel approval={approval} onDecision={onApprovalDecision} />
          )}
        </VStack>
      )}
    </VStack>
  );
}

function AssistantMessage() {
  return (
    <MessagePrimitive.Root className="chat-message chat-assistant">
      <HStack gap={2} align="center" className="chat-meta">
        <Text type="label" weight="semibold">
          AI アシスタント
        </Text>
        <UtteranceBadge />
      </HStack>
      <VStack className="chat-body">
        <MessagePrimitive.Content />
      </VStack>
    </MessagePrimitive.Root>
  );
}

export type SessionMode = 'voice' | 'text' | 'secretary';

interface VerifiedEmployee {
  employee_id: string;
  employee_name: string;
  department: string;
}

const DEFAULT_SESSION_MODE: SessionMode =
  import.meta.env.VITE_DEFAULT_SESSION_MODE === 'secretary'
    ? 'secretary'
    : import.meta.env.VITE_DEFAULT_SESSION_MODE === 'text'
      ? 'text'
      : 'voice';

const USER_ID_STORAGE_KEY = 'care-support-user-id';
const DEFAULT_USER_ID = 'default-user';

function loadSavedUserId(): string {
  try {
    const saved = window.localStorage.getItem(USER_ID_STORAGE_KEY);
    if (saved && saved.trim()) {
      return saved.trim();
    }
  } catch {
    // Ignore storage access errors in restricted environments.
  }
  return DEFAULT_USER_ID;
}

export function App() {
  const [sessionMode, setSessionMode] = useState<SessionMode>(DEFAULT_SESSION_MODE);
  const [userId, setUserId] = useState<string>(() => loadSavedUserId());
  const [employeeName, setEmployeeName] = useState('');
  const [employeeId, setEmployeeId] = useState('');
  const [verifiedEmployee, setVerifiedEmployee] = useState<VerifiedEmployee | null>(null);
  const [verifyError, setVerifyError] = useState<string | null>(null);
  const [verifying, setVerifying] = useState(false);
  const [textDraft, setTextDraft] = useState('');
  const [statusText, setStatusText] = useState('停止中');
  const [connected, setConnected] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [endingSession, setEndingSession] = useState(false);
  const [approval, setApproval] = useState<ApprovalRequestPayload | null>(null);
  const [statusEvents, setStatusEvents] = useState<AgentStatusEvent[]>([]);

  const audioContainerRef = useRef<HTMLDivElement | null>(null);
  const activeRoomRef = useRef<Room | undefined>(undefined);
  const activeSessionIdRef = useRef<string | undefined>(undefined);
  const activeModeRef = useRef<SessionMode>('voice');
  const abortControllerRef = useRef<AbortController | undefined>(undefined);
  const memorySaveResolverRef = useRef<((payload: Record<string, unknown>) => void) | undefined>(
    undefined,
  );
  const generationRef = useRef(0);
  const streamSeqRef = useRef(0);

  const transport = useMemo(() => new LiveKitChatTransport(), []);
  const chat = useChat<VoiceUIMessage>({
    id: 'livekit-voice-session',
    transport,
  });
  const runtime = useAISDKRuntime(chat);
  const setMessagesRef = useRef(chat.setMessages);
  setMessagesRef.current = chat.setMessages;

  function resetSessionUI(message: string): void {
    activeSessionIdRef.current = undefined;
    memorySaveResolverRef.current = undefined;
    transport.setRoom(undefined);
    setApproval(null);
    setConnected(false);
    setConnecting(false);
    setEndingSession(false);
    setVerifiedEmployee(null);
    setTextDraft('');
    setStatusText(message);
    setStatusEvents((prev) => finalizeActiveStatusEvents(prev));
    audioContainerRef.current?.replaceChildren();
  }

  function handleUserIdChange(nextValue: string): void {
    setUserId(nextValue);
    try {
      const trimmed = nextValue.trim();
      if (trimmed) {
        window.localStorage.setItem(USER_ID_STORAGE_KEY, trimmed);
      } else {
        window.localStorage.removeItem(USER_ID_STORAGE_KEY);
      }
    } catch {
      // Ignore storage write errors.
    }
  }

  async function handleStop(): Promise<void> {
    if (endingSession) return;
    generationRef.current += 1;
    abortControllerRef.current?.abort();
    const room = activeRoomRef.current;
    const sessionId = activeSessionIdRef.current;
    const mode = activeModeRef.current;
    activeRoomRef.current = undefined;

    let finalMessage = '会話を終了しました。';
    if (room) {
      setEndingSession(true);
      setConnected(false);
      setApproval(null);
      audioContainerRef.current?.replaceChildren();
      try {
        await room.localParticipant.setMicrophoneEnabled(false);
      } catch {
        // Ignore if microphone was never enabled.
      }
      if (mode !== 'secretary') {
        setStatusText('会話を終了しました。記憶を保存しています…');
      } else {
        setStatusText('会話を終了しています…');
      }

      try {
        const waitForMemorySaved = new Promise<Record<string, unknown> | null>((resolve) => {
          const timer = window.setTimeout(() => {
            if (memorySaveResolverRef.current) {
              memorySaveResolverRef.current = undefined;
              resolve(null);
            }
          }, mode === 'secretary' ? 1500 : 25000);

          memorySaveResolverRef.current = (payload) => {
            window.clearTimeout(timer);
            memorySaveResolverRef.current = undefined;
            resolve(payload);
          };
        });

        const payload = JSON.stringify({
          type: 'end_session',
          session_id: sessionId,
        });
        await room.localParticipant.publishData(encoder.encode(payload), { reliable: true });

        const result = await waitForMemorySaved;
        if (result && result.status === 'saved') {
          const added = typeof result.added_count === 'number' ? result.added_count : 0;
          const updated = typeof result.updated_count === 'number' ? result.updated_count : 0;
          const deleted = typeof result.deleted_count === 'number' ? result.deleted_count : 0;
          const parts: string[] = [];
          if (added > 0) parts.push(`新規 ${added} 件`);
          if (updated > 0) parts.push(`更新 ${updated} 件`);
          if (deleted > 0) parts.push(`削除 ${deleted} 件`);
          finalMessage =
            parts.length > 0
              ? `会話終了：記憶の保存が完了しました（${parts.join('・')}）。`
              : '会話終了：記憶の保存が完了しました（新規の記憶変更なし）。';
        } else if (result && result.status === 'skipped') {
          finalMessage = '会話を終了しました。';
        } else if (result && result.status === 'error') {
          finalMessage = '会話を終了しました（記憶の保存中に一部エラーが発生しました）。';
        } else if (mode !== 'secretary') {
          finalMessage = '会話を終了しました（記憶の保存はバックグラウンドで継続中です）。';
        }
      } catch {
        // Proceed with disconnect even if the data channel is already closed.
      }
      await room.disconnect();
    }
    resetSessionUI(finalMessage);
  }

  async function handleSecretaryVerifyAndStart(): Promise<void> {
    const trimmedName = employeeName.trim();
    const trimmedId = employeeId.trim();
    if (!trimmedName || !trimmedId) {
      setVerifyError('氏名と社員IDの両方を入力してください。');
      return;
    }
    setVerifying(true);
    setVerifyError(null);
    try {
      const verifyRes = await fetch('/api/secretary/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ employee_name: trimmedName, employee_id: trimmedId }),
      });
      if (!verifyRes.ok) {
        let message = '氏名または社員IDが一致しません。';
        try {
          const errBody = (await verifyRes.json()) as { detail?: string };
          if (errBody.detail) message = errBody.detail;
        } catch {
          // Keep default message.
        }
        setVerifyError(message);
        setVerifiedEmployee(null);
        return;
      }
      const verified = (await verifyRes.json()) as VerifiedEmployee;
      setVerifiedEmployee(verified);
      await handleStart({ employee_name: trimmedName, employee_id: trimmedId });
    } catch {
      setVerifyError('社員照合サーバーに接続できません。');
    } finally {
      setVerifying(false);
    }
  }

  async function handleStart(secretaryCreds?: {
    employee_name: string;
    employee_id: string;
  }): Promise<void> {
    const attempt = ++generationRef.current;
    const mode = sessionMode;
    activeModeRef.current = mode;
    setConnecting(true);
    setStatusText(
      mode === 'secretary'
        ? 'TEST-秘書モードに接続中…'
        : mode === 'voice'
          ? '音声セッションに接続中…'
          : 'テキスト専用セッションに接続中…',
    );
    setStatusEvents([]);
    setMessagesRef.current([]);
    setTextDraft('');
    streamSeqRef.current = 0;

    const room = new Room();
    activeRoomRef.current = room;
    transport.setMode(mode === 'text' ? 'text' : 'voice');
    transport.setRoom(room);
    const controller = new AbortController();
    abortControllerRef.current = controller;

    if (mode === 'voice' || mode === 'secretary') {
      room.on(RoomEvent.TrackSubscribed, (track) => {
        if (track.kind === Track.Kind.Audio && audioContainerRef.current) {
          audioContainerRef.current.append(track.attach());
        }
      });

      room.on(RoomEvent.TrackUnsubscribed, (track) => {
        track.detach().forEach((el) => el.remove());
      });
    }

    room.on(RoomEvent.Disconnected, () => {
      if (activeRoomRef.current === room) {
        activeRoomRef.current = undefined;
        generationRef.current += 1;
        resetSessionUI('切断されました。再度起動できます。');
      }
    });

    room.registerTextStreamHandler('lk.transcription', async (reader, participantInfo) => {
      const sessionId = activeSessionIdRef.current;
      if (!sessionId || room.name !== sessionId) return;

      const isAgent = participantInfo.identity !== room.localParticipant.identity;
      // User transcripts are delivered authoritatively via agent.py's TranscriptEventTracker
      // over the room data channel (which merges intra-turn clauses under a single utterance_id).
      if (!isAgent) return;

      const attrs = reader.info.attributes ?? {};
      const utteranceId = attrs['lk.segment_id'] || reader.info.id;
      let accumulated = '';

      for await (const chunk of reader) {
        if (activeSessionIdRef.current !== sessionId) return;
        accumulated += chunk;
        const isFinal = attrs['lk.transcription_final'] === 'true';
        const seq = ++streamSeqRef.current;
        const event: TranscriptEvent = {
          type: 'transcript_event',
          session_id: sessionId,
          turn_id: 'stream',
          utterance_id: `lk-${utteranceId}`,
          seq,
          speaker: 'assistant',
          timestamp: Date.now() / 1000,
          status: isFinal ? 'final' : 'interim',
          text: accumulated,
          spoken_text: accumulated,
        };
        setMessagesRef.current((prev) => applyTranscriptEvent(prev, event, sessionId));
      }
    });

    room.on(RoomEvent.DataReceived, (payload) => {
      try {
        const parsed = JSON.parse(decoder.decode(payload)) as Record<string, unknown>;
        const sessionId = activeSessionIdRef.current;
        if (parsed.type === 'transcript_event') {
          setMessagesRef.current((prev) =>
            applyTranscriptEvent(prev, parsed as unknown as TranscriptEvent, sessionId),
          );
        } else if (parsed.type === 'agent_status_event') {
          setStatusEvents((prev) =>
            applyStatusEvent(prev, parsed as unknown as AgentStatusEvent, sessionId),
          );
        } else if (parsed.type === 'approval_request' && typeof parsed.execution_id === 'string') {
          if (!parsed.session_id || parsed.session_id === sessionId) {
            setApproval(parsed as unknown as ApprovalRequestPayload);
          }
        } else if (parsed.type === 'memory_saved') {
          if (!parsed.session_id || parsed.session_id === sessionId) {
            memorySaveResolverRef.current?.(parsed);
          }
        }
      } catch {
        // Ignore non-JSON payloads.
      }
    });

    try {
      if (mode === 'voice') {
        await room.startAudio();
      }
      const effectiveUserId = userId.trim() || DEFAULT_USER_ID;
      const tokenBody =
        mode === 'secretary'
          ? {
              mode,
              employee_name: secretaryCreds?.employee_name ?? employeeName.trim(),
              employee_id: secretaryCreds?.employee_id ?? employeeId.trim(),
            }
          : { mode, user_id: effectiveUserId };
      const response = await fetch('/api/token', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(tokenBody),
        signal: controller.signal,
      });
      if (!response.ok) {
        throw new Error('接続情報を取得できません。Pythonサーバーの設定を確認してください。');
      }
      const { server_url, participant_token } = (await response.json()) as {
        server_url: string;
        participant_token: string;
      };
      if (attempt !== generationRef.current) return;

      await room.connect(server_url, participant_token);
      if (attempt !== generationRef.current) {
        await room.disconnect();
        return;
      }
      activeSessionIdRef.current = room.name;

      if (mode === 'voice' || mode === 'secretary') {
        await room.localParticipant.setMicrophoneEnabled(true);
        if (attempt !== generationRef.current) {
          await room.disconnect();
          return;
        }
      }
      setConnected(true);
      setConnecting(false);
      setStatusText(
        mode === 'secretary'
          ? `接続済み（TEST-秘書モード / セッション: ${room.name}）。マイクに向かって予定・タスクを質問してください。`
          : mode === 'voice'
            ? '接続済み（音声専用セッション）。マイクに向かって話してください。'
            : '接続済み（テキスト専用セッション）。下の入力欄からメッセージを送信してください。',
      );
    } catch (error) {
      if (attempt !== generationRef.current) return;
      activeRoomRef.current = undefined;
      await room.disconnect();
      resetSessionUI(error instanceof Error ? error.message : '接続に失敗しました。');
    }
  }

  async function handleSendText(): Promise<void> {
    if (!connected || activeModeRef.current !== 'text') return;
    const room = activeRoomRef.current;
    const text = textDraft.trim();
    if (!room || !text) return;
    setTextDraft('');
    await chat.sendMessage({ text });
  }

  async function sendApprovalDecision(approved: boolean): Promise<void> {
    const room = activeRoomRef.current;
    const current = approval;
    if (!room || !current) return;
    setApproval(null);
    const payload = JSON.stringify({
      type: 'approval_response',
      execution_id: current.execution_id,
      approved,
    });
    await room.localParticipant.publishData(encoder.encode(payload), { reliable: true });
  }

  useEffect(() => {
    const onPageHide = () => {
      abortControllerRef.current?.abort();
      void activeRoomRef.current?.disconnect();
    };
    window.addEventListener('pagehide', onPageHide);
    return () => {
      window.removeEventListener('pagehide', onPageHide);
    };
  }, []);

  const statusDotVariant = connected
    ? 'success'
    : connecting || verifying || endingSession
      ? 'accent'
      : statusText.includes('失敗') || statusText.includes('エラー')
        ? 'error'
        : 'neutral';

  const startLabel =
    sessionMode === 'secretary'
      ? verifying
        ? '社員情報を照合中…'
        : '社員照合して音声セッションを起動'
      : sessionMode === 'voice'
        ? '音声セッションを起動'
        : 'テキストセッションを起動';

  return (
    <VStack as="main" gap={4} padding={4} className="app-shell">
      <VStack as="header" gap={3}>
        <HStack justify="between" align="center" wrap="wrap" gap={2}>
          <Heading level={1}>会話テスト（音声 / テキスト別セッション）</Heading>
          <HStack gap={2} align="center" id="status" role="status" aria-live="polite">
            <StatusDot
              variant={statusDotVariant}
              label={statusText}
              isPulsing={connecting || verifying || endingSession}
            />
            <Text type="supporting" color="secondary">
              {statusText}
            </Text>
          </HStack>
        </HStack>

        <SegmentedControl
          label="セッション種別（起動中は変更不可）"
          value={sessionMode}
          isDisabled={connected || connecting || endingSession}
          layout="fill"
          onChange={(val) => {
            const next = val as SessionMode;
            setSessionMode(next);
            if (next === 'secretary') setVerifyError(null);
          }}
        >
          <SegmentedControlItem value="voice" label="音声専用セッション" />
          <SegmentedControlItem value="text" label="テキスト専用セッション" />
          <SegmentedControlItem value="secretary" label="TEST-秘書モード" />
        </SegmentedControl>

        {sessionMode !== 'secretary' ? (
          <TextInput
            label="ユーザー ID（記憶の紐付け先）"
            value={userId}
            isDisabled={connected || connecting || endingSession}
            placeholder={DEFAULT_USER_ID}
            onChange={(val) => handleUserIdChange(val)}
            width="100%"
          />
        ) : (
          <VStack
            as="form"
            id="secretary-verify-form"
            gap={3}
            onSubmit={(e: React.FormEvent) => {
              e.preventDefault();
              void handleSecretaryVerifyAndStart();
            }}
          >
            <HStack gap={3} wrap="wrap">
              <StackItem size="fill">
                <TextInput
                  label="氏名"
                  value={employeeName}
                  isDisabled={connected || connecting || verifying || endingSession}
                  placeholder="例: 佐藤 花子"
                  onChange={(val) => setEmployeeName(val)}
                  width="100%"
                />
              </StackItem>
              <StackItem size="fill">
                <TextInput
                  label="社員 ID"
                  value={employeeId}
                  isDisabled={connected || connecting || verifying || endingSession}
                  placeholder="例: EMP-1001"
                  onChange={(val) => setEmployeeId(val)}
                  width="100%"
                />
              </StackItem>
            </HStack>
            {verifiedEmployee && connected && (
              <Banner
                status="success"
                container="section"
                collapsible={false}
                title={`本人確認済み: ${verifiedEmployee.employee_name}（${verifiedEmployee.employee_id} / ${verifiedEmployee.department}）`}
              />
            )}
            {verifyError && (
              <Banner
                status="error"
                container="section"
                collapsible={false}
                title={verifyError}
              />
            )}
          </VStack>
        )}

        <HStack gap={2} wrap="wrap">
          <Button
            label={startLabel}
            variant="primary"
            isLoading={connecting || verifying}
            isDisabled={connected || connecting || verifying || endingSession}
            onClick={() => {
              if (sessionMode === 'secretary') {
                void handleSecretaryVerifyAndStart();
              } else {
                void handleStart();
              }
            }}
          />
          <Button
            label="会話終了"
            variant="secondary"
            isLoading={endingSession}
            isDisabled={!connected && !connecting}
            onClick={() => void handleStop()}
          />
        </HStack>
      </VStack>

      <Divider />

      {(() => {
        const latestUser = [...chat.messages].reverse().find((msg) => msg.role === 'user');
        const hasUserMessage = Boolean(latestUser);
        const preUserEvents = hasUserMessage
          ? statusEvents.filter((ev) => ev.turn_id === 'turn-0')
          : statusEvents;

        return (
          <TurnUIContext.Provider
            value={{
              statusEvents,
              approval,
              onApprovalDecision: (approved) => {
                void sendApprovalDecision(approved);
              },
              latestUserMessageId: latestUser?.id,
            }}
          >
            {preUserEvents.length > 0 && <TurnProgressPanel events={preUserEvents} />}
            {!hasUserMessage && approval && (
              <ApprovalPanel
                approval={approval}
                onDecision={(approved) => {
                  void sendApprovalDecision(approved);
                }}
              />
            )}
            <AssistantRuntimeProvider runtime={runtime}>
              <ThreadPrimitive.Root className="chat-thread">
                <ThreadPrimitive.Viewport className="chat-viewport">
                  <ThreadPrimitive.Empty>
                    <Text as="p" color="secondary" className="chat-empty">
                      {sessionMode === 'voice'
                        ? '音声セッションを開始すると、会話の文字起こしがここに表示されます。'
                        : 'テキストセッションを開始すると、ここでテキストによる会話ができます。'}
                    </Text>
                  </ThreadPrimitive.Empty>
                  <ThreadPrimitive.Messages
                    components={{
                      UserMessage,
                      AssistantMessage,
                    }}
                  />
                </ThreadPrimitive.Viewport>
              </ThreadPrimitive.Root>
            </AssistantRuntimeProvider>
          </TurnUIContext.Provider>
        );
      })()}

      {sessionMode === 'text' && (
        <HStack
          as="form"
          gap={2}
          align="end"
          onSubmit={(e: React.FormEvent) => {
            e.preventDefault();
            void handleSendText();
          }}
        >
          <StackItem size="fill">
            <TextInput
              label="メッセージ入力"
              isLabelHidden
              placeholder={
                connected
                  ? 'メッセージを入力してEnterまたは送信…'
                  : '「テキストセッションを起動」を押すと入力できます'
              }
              value={textDraft}
              isDisabled={!connected}
              onChange={(val) => setTextDraft(val)}
              onEnter={() => {
                if (connected && textDraft.trim()) void handleSendText();
              }}
              width="100%"
            />
          </StackItem>
          <Button
            type="submit"
            label="送信"
            variant="primary"
            isDisabled={!connected || !textDraft.trim()}
          />
        </HStack>
      )}

      <VStack ref={audioContainerRef as React.Ref<HTMLDivElement>} id="audio" />
    </VStack>
  );
}
