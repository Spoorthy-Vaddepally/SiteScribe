import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  Building2,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Loader2,
  Mic,
  MicOff,
  Plus,
  RotateCcw,
  Send,
  SlidersHorizontal,
  Square,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useVoiceInteraction } from "@/hooks/useVoiceInteraction";
import { cn } from "@/lib/utils";
import type {
  ConversationSession,
  Customer,
  CustomerReport,
  UtteranceResult,
} from "@/types/sitescribe";

function isTypingOrInteractiveElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  const tag = target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  return Boolean(
    target.closest(
      'button, a, summary, label, [role="button"], [role="switch"], [role="checkbox"], [role="menuitem"], [role="textbox"]',
    ),
  );
}

interface VoiceAssistantViewProps {
  session: ConversationSession | null;
  customers: Customer[];
  reports: CustomerReport[];
  onCreateNewSession: () => void;
  onOpenCustomerReport: (customerId: number) => void;
}

const VOICE_EXAMPLES = [
  "I just met a new customer.",
  "Add this to GreenLeaf's existing report.",
  "What do I have planned today?",
  "What should I do next?",
  "Remind me to send the quotation tomorrow.",
  "Give me my end-of-day summary.",
];

const FALLBACK_BAR_COUNT = 12;

function formatMsgTime(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

export function VoiceAssistantView({
  session,
  customers,
  onCreateNewSession,
  onOpenCustomerReport,
}: VoiceAssistantViewProps) {
  const [textInput, setTextInput] = useState("");
  const [lastResult, setLastResult] = useState<UtteranceResult | null>(null);
  const [historyExpanded, setHistoryExpanded] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [speechActivityBoost, setSpeechActivityBoost] = useState(0);
  const settingsRef = useRef<HTMLDivElement | null>(null);

  const {
    voiceState,
    speechSupported,
    ttsSupported,
    ttsEnabled,
    setTtsEnabled,
    autoSendOnSilence,
    setAutoSendOnSilence,
    silenceDelayMs,
    setSilenceDelayMs,
    finalizedTranscript,
    interimTranscript,
    liveTranscript,
    audioLevels,
    hasLiveAudioMeter,
    errorMessage,
    noticeMessage,
    startListening,
    stopAndSend,
    cancelListening,
    restartMicrophone,
    stopSpeaking,
    stopSpeakingAndRestartMic,
    speakText,
    sendCompleteUtterance,
  } = useVoiceInteraction(session?.id ?? null, (result) => {
    setLastResult(result);
  });

  // When Web Audio meter isn't available (e.g. hardware lock), react only to real interim transcript bursts
  useEffect(() => {
    if (voiceState !== "listening" || !liveTranscript) {
      setSpeechActivityBoost(0);
      return;
    }
    if (hasLiveAudioMeter) return;
    setSpeechActivityBoost(0.75);
    const timer = window.setTimeout(() => setSpeechActivityBoost(0.15), 260);
    return () => window.clearTimeout(timer);
  }, [voiceState, liveTranscript, hasLiveAudioMeter]);

  useEffect(() => {
    if (!settingsOpen) return;
    const handleOutside = (e: MouseEvent) => {
      if (settingsRef.current && !settingsRef.current.contains(e.target as Node)) {
        setSettingsOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, [settingsOpen]);

  // Single Spacebar press starts hands-free recording when idle; never stops on second press
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.code !== "Space" && e.key !== " ") return;
      if (e.repeat || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
      if (settingsOpen || document.querySelector('[role="dialog"]')) return;
      if (isTypingOrInteractiveElement(e.target)) return;
      if (!speechSupported || voiceState !== "idle") return;

      e.preventDefault();
      startListening();
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [settingsOpen, speechSupported, startListening, voiceState]);

  const messages = session?.transcript_history ?? [];
  const latestAssistantMsg = [...messages].reverse().find((m) => m.role === "assistant") ?? null;
  const latestUserMsg = [...messages].reverse().find((m) => m.role === "user") ?? null;

  const activeClarification =
    lastResult?.status === "needs_clarification"
      ? lastResult.clarification
      : (session?.pending_clarification?.clarification ?? null);

  // Show associated customer only when session explicitly has an active verified customer
  const activeCustomerId =
    lastResult?.action_result?.customer_id ?? session?.active_customer_id ?? null;
  const activeCustomer = activeCustomerId
    ? (customers.find((c) => c.id === activeCustomerId) ?? null)
    : null;

  const handleTextSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!textInput.trim() || voiceState === "processing") return;
    const val = textInput;
    setTextInput("");
    void sendCompleteUtterance(val, "text");
  };

  const hasSpeechError = Boolean(errorMessage);
  const priorTurns = messages.slice(0, Math.max(0, messages.length - (latestAssistantMsg ? 2 : 0)));

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      {/* Minimal Top Bar: Active Customer (when identified) + Accessible Voice & Compact Preferences */}
      <div className="flex min-h-8 flex-wrap items-center justify-between gap-2">
        <div>
          {activeCustomer && (
            <button
              type="button"
              onClick={() => onOpenCustomerReport(activeCustomer.id)}
              className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50/70 px-3 py-1 text-xs font-medium text-blue-700 hover:bg-blue-100/70 cursor-pointer"
            >
              <Building2 className="h-3.5 w-3.5" />
              <span>{activeCustomer.name}</span>
              <ArrowUpRight className="h-3 w-3" />
            </button>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          {ttsSupported && (
            <button
              type="button"
              onClick={() => {
                if (ttsEnabled) stopSpeaking();
                setTtsEnabled((v) => !v);
              }}
              aria-label={ttsEnabled ? "Turn voice output off" : "Turn voice output on"}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors cursor-pointer",
                ttsEnabled
                  ? "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                  : "border-slate-200 bg-slate-50 text-slate-500 hover:text-slate-700",
              )}
            >
              {ttsEnabled ? (
                <>
                  <Volume2 className="h-3.5 w-3.5 text-blue-600" />
                  <span>Voice On</span>
                </>
              ) : (
                <>
                  <VolumeX className="h-3.5 w-3.5 text-slate-400" />
                  <span>Voice Off</span>
                </>
              )}
            </button>
          )}

          <div className="relative" ref={settingsRef}>
            <button
              type="button"
              onClick={() => setSettingsOpen((v) => !v)}
              aria-label="Voice preferences"
              aria-expanded={settingsOpen}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-500 hover:bg-slate-50 hover:text-slate-800 cursor-pointer"
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
            </button>

            {settingsOpen && (
              <div className="absolute right-0 z-20 mt-1.5 w-64 rounded-xl border border-slate-200 bg-white p-3.5 shadow-lg">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Voice Preferences
                </p>
                <label className="mt-2.5 flex items-center justify-between gap-2 text-xs text-slate-700 cursor-pointer">
                  <span>Auto-send on silence</span>
                  <input
                    type="checkbox"
                    checked={autoSendOnSilence}
                    onChange={(e) => setAutoSendOnSilence(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                  />
                </label>

                <div className="mt-3 flex items-center justify-between gap-2">
                  <label htmlFor="silence-delay-select" className="text-xs text-slate-700">
                    Silence pause
                  </label>
                  <select
                    id="silence-delay-select"
                    value={silenceDelayMs}
                    disabled={!autoSendOnSilence}
                    onChange={(e) => setSilenceDelayMs(Number(e.target.value))}
                    className="rounded-md border border-slate-200 bg-white px-2 py-1 text-xs text-slate-700 disabled:opacity-50"
                  >
                    <option value={1500}>1.5s</option>
                    <option value={1800}>1.8s (Default)</option>
                    <option value={2000}>2.0s</option>
                    <option value={2500}>2.5s</option>
                  </select>
                </div>

                <p className="mt-2 text-[11px] leading-snug text-slate-400">
                  Press Spacebar once to start talking; recording finishes automatically after you
                  pause.
                </p>
              </div>
            )}
          </div>

          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={onCreateNewSession}
            className="h-8 px-2.5 text-xs text-slate-500 hover:text-slate-900"
          >
            <Plus className="h-3.5 w-3.5" />
            New conversation
          </Button>
        </div>
      </div>

      {/* Central Voice Stage */}
      <section className="rounded-2xl border border-slate-200 bg-white px-6 py-8 shadow-2xs sm:px-10 sm:py-10">
        <div className="flex flex-col items-center text-center">
          {/* State Label */}
          <div className="mb-5">
            {hasSpeechError ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-200 bg-rose-50 px-3 py-1 text-xs font-medium text-rose-700">
                <MicOff className="h-3.5 w-3.5" />
                Voice Error
              </span>
            ) : voiceState === "listening" ? (
              <span className="inline-flex items-center gap-2 rounded-full border border-rose-200 bg-rose-50 px-3 py-1 text-xs font-medium text-rose-700">
                <span className="h-2 w-2 rounded-full bg-rose-600 animate-pulse" />
                Recording · Listening...
              </span>
            ) : voiceState === "processing" ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
                <Loader2 className="h-3.5 w-3.5 animate-spin text-blue-600" />
                Understanding your update...
              </span>
            ) : voiceState === "speaking" ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50 px-3 py-1 text-xs font-medium text-blue-700">
                <Volume2 className="h-3.5 w-3.5" />
                SiteScribe is responding...
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-600">
                Ready
              </span>
            )}
          </div>

          {/* Dominant Central Microphone Button */}
          <div className="relative flex items-center justify-center">
            <button
              type="button"
              onClick={
                voiceState === "listening"
                  ? stopAndSend
                  : voiceState === "speaking"
                    ? stopSpeakingAndRestartMic
                    : startListening
              }
              onKeyDown={(e) => {
                // Prevent a focused mic button from turning a second Spacebar press into stop/restart
                if ((e.code === "Space" || e.key === " ") && voiceState !== "idle") {
                  e.preventDefault();
                }
              }}
              onKeyUp={(e) => {
                if ((e.code === "Space" || e.key === " ") && voiceState !== "idle") {
                  e.preventDefault();
                }
              }}
              disabled={!speechSupported || voiceState === "processing"}
              aria-label={
                voiceState === "listening"
                  ? "Stop listening"
                  : voiceState === "speaking"
                    ? "Stop speaking and talk"
                    : "Tap to talk to SiteScribe."
              }
              className={cn(
                "relative z-10 flex h-24 w-24 items-center justify-center rounded-full shadow-sm transition-all cursor-pointer focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-blue-500/30 disabled:cursor-not-allowed disabled:opacity-45 sm:h-28 sm:w-28",
                voiceState === "listening"
                  ? "bg-blue-600 text-white ring-8 ring-blue-100 hover:bg-blue-700"
                  : voiceState === "processing"
                    ? "bg-slate-100 text-blue-600 border border-slate-200"
                    : voiceState === "speaking"
                      ? "bg-slate-900 text-white ring-8 ring-slate-100 hover:bg-slate-800"
                      : "bg-blue-600 text-white ring-8 ring-blue-50 hover:bg-blue-700",
              )}
            >
              {voiceState === "listening" ? (
                <Square className="h-7 w-7 fill-current" />
              ) : voiceState === "processing" ? (
                <Loader2 className="h-9 w-9 animate-spin" />
              ) : (
                <Mic className="h-10 w-10" />
              )}
            </button>
          </div>

          {/* Real Audio-Input Waveform (driven by Web Audio AnalyserNode or actual speech bursts) */}
          {voiceState === "listening" && (
            <div
              className="mt-5 flex h-8 items-center justify-center gap-1.5"
              aria-label="Live microphone waveform"
            >
              {Array.from({ length: FALLBACK_BAR_COUNT }).map((_, idx) => {
                const level = hasLiveAudioMeter
                  ? (audioLevels[idx] ?? 0)
                  : speechActivityBoost * (1 - Math.abs(idx - 5.5) / 8);
                const heightPx = Math.round(4 + Math.min(1, Math.max(0, level)) * 26);
                return (
                  <span
                    key={idx}
                    className={cn(
                      "w-1 rounded-full transition-[height,background-color] duration-75",
                      level > 0.08 ? "bg-blue-600" : "bg-blue-200",
                    )}
                    style={{ height: `${heightPx}px` }}
                  />
                );
              })}
            </div>
          )}

          {/* Primary State Headline & Instruction */}
          <h2 className="mt-5 text-base font-semibold text-slate-900 sm:text-lg">
            {!speechSupported && "Voice capture is unavailable in this browser"}
            {speechSupported &&
              voiceState === "idle" &&
              !hasSpeechError &&
              "Tap to talk to SiteScribe."}
            {voiceState === "listening" && "Listening..."}
            {voiceState === "processing" && "Understanding your update..."}
            {voiceState === "speaking" && "SiteScribe is responding..."}
            {hasSpeechError && voiceState === "idle" && "Microphone could not start"}
          </h2>

          <p className="mt-1 max-w-md text-xs leading-relaxed text-slate-500">
            {voiceState === "listening"
              ? autoSendOnSilence
                ? `Speak naturally — sends automatically after ${(silenceDelayMs / 1000).toFixed(1)}s of silence.`
                : "Speak naturally — tap Stop listening when you finish."
              : "Press Spacebar once or tap the microphone to speak naturally about customer visits, tasks, or schedules."}
          </p>

          {/* Active Voice Action Controls */}
          {voiceState === "listening" && (
            <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
              <Button type="button" size="sm" onClick={stopAndSend}>
                <Square className="h-3 w-3 fill-current" />
                Stop listening
              </Button>
              <Button type="button" size="sm" variant="outline" onClick={restartMicrophone}>
                <RotateCcw className="h-3.5 w-3.5" />
                Restart
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={cancelListening}>
                <X className="h-3.5 w-3.5" />
                Cancel
              </Button>
            </div>
          )}

          {voiceState === "speaking" && (
            <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
              <Button type="button" size="sm" variant="outline" onClick={stopSpeaking}>
                <Square className="h-3 w-3 fill-current" />
                Stop speaking
              </Button>
              {speechSupported && (
                <Button type="button" size="sm" onClick={stopSpeakingAndRestartMic}>
                  <Mic className="h-3.5 w-3.5" />
                  Speak next update
                </Button>
              )}
            </div>
          )}

          {/* Browser Support / Error / Notice Banners */}
          {!speechSupported && (
            <div className="mt-5 flex max-w-md items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-left text-xs text-amber-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <span>
                Web Speech recognition requires Chrome or Edge. You can still use the text box below
                to talk to SiteScribe.
              </span>
            </div>
          )}

          {errorMessage && (
            <div className="mt-5 flex max-w-md items-start justify-between gap-3 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-left text-xs text-rose-800">
              <div className="flex items-start gap-2">
                <MicOff className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                <span>{errorMessage}</span>
              </div>
              {speechSupported && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="h-7 shrink-0 bg-white text-xs"
                  onClick={startListening}
                >
                  Retry
                </Button>
              )}
            </div>
          )}

          {noticeMessage && !errorMessage && (
            <div className="mt-4 rounded-lg border border-blue-200 bg-blue-50 px-3.5 py-2 text-xs text-blue-800">
              {noticeMessage}
            </div>
          )}
        </div>

        {/* Live Transcription Surface */}
        {(voiceState === "listening" || liveTranscript) && (
          <div className="mt-6 rounded-xl border border-blue-200 bg-blue-50/40 p-4">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-blue-700">
              Live Transcription
            </p>
            <p className="mt-1.5 text-sm leading-relaxed text-slate-900">
              {liveTranscript ? (
                <>
                  <span>{finalizedTranscript}</span>
                  {interimTranscript && (
                    <span className="italic text-slate-500">
                      {finalizedTranscript ? " " : ""}
                      {interimTranscript}
                    </span>
                  )}
                </>
              ) : (
                <span className="text-slate-400">Listening for your voice...</span>
              )}
            </p>
          </div>
        )}

        {/* Latest Spoken Exchange & Assistant Spotlight (non-chatbot layout) */}
        {(latestUserMsg || latestAssistantMsg) && (
          <div className="mt-6 space-y-3 border-t border-slate-100 pt-5">
            {latestUserMsg && (
              <div className="text-xs text-slate-500">
                <span className="font-medium text-slate-700">You said: </span>
                <span>&ldquo;{latestUserMsg.text}&rdquo;</span>
              </div>
            )}

            {latestAssistantMsg && (
              <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    SiteScribe Response
                  </span>
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] text-slate-400">
                      {formatMsgTime(latestAssistantMsg.timestamp)}
                    </span>
                    {ttsSupported && (
                      <button
                        type="button"
                        onClick={() => speakText(latestAssistantMsg.text)}
                        className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium text-blue-700 hover:bg-blue-50 cursor-pointer"
                      >
                        <Volume2 className="h-3.5 w-3.5" />
                        Replay
                      </button>
                    )}
                  </div>
                </div>

                <p className="mt-2 text-sm leading-relaxed text-slate-900">
                  {latestAssistantMsg.text}
                </p>

                {lastResult?.action_result &&
                  lastResult.action_result.action !== "none" &&
                  lastResult.action_result.customer_name && (
                    <div className="mt-3 flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700">
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Saved to {lastResult.action_result.customer_name}
                      </span>
                      {lastResult.action_result.customer_id && (
                        <button
                          type="button"
                          onClick={() =>
                            onOpenCustomerReport(lastResult.action_result.customer_id!)
                          }
                          className="text-xs font-medium text-blue-700 hover:underline cursor-pointer"
                        >
                          View report
                        </button>
                      )}
                    </div>
                  )}

                {activeClarification && (
                  <div className="mt-3 flex flex-wrap gap-2 border-t border-slate-200 pt-3">
                    {activeClarification.options.map((opt) => (
                      <Button
                        key={opt.option_id}
                        type="button"
                        size="sm"
                        variant="outline"
                        className="bg-white text-xs"
                        onClick={() =>
                          void sendCompleteUtterance(opt.label, "text", opt.option_id)
                        }
                      >
                        <Check className="h-3 w-3 text-blue-600" />
                        {opt.label}
                      </Button>
                    ))}
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="text-xs"
                      onClick={() => void sendCompleteUtterance("cancel", "text")}
                    >
                      <X className="h-3 w-3" />
                      Cancel
                    </Button>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* Helpful Prompt Guide when session is empty */}
        {messages.length === 0 && (
          <div className="mt-6 border-t border-slate-100 pt-5">
            <p className="text-center text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Try saying
            </p>
            <div className="mt-2.5 flex flex-wrap justify-center gap-1.5">
              {VOICE_EXAMPLES.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => void sendCompleteUtterance(prompt, "text")}
                  disabled={voiceState === "processing"}
                  className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs text-slate-600 transition-colors hover:border-blue-200 hover:bg-blue-50 hover:text-blue-700 cursor-pointer disabled:opacity-50"
                >
                  &ldquo;{prompt}&rdquo;
                </button>
              ))}
            </div>
          </div>
        )}
      </section>

      {/* Compact Session History */}
      {priorTurns.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white">
          <button
            type="button"
            onClick={() => setHistoryExpanded((v) => !v)}
            className="flex w-full items-center justify-between px-4 py-3 text-left text-xs font-medium text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <span>Earlier in this conversation ({priorTurns.length} entries)</span>
            {historyExpanded ? (
              <ChevronUp className="h-4 w-4 text-slate-400" />
            ) : (
              <ChevronDown className="h-4 w-4 text-slate-400" />
            )}
          </button>

          {historyExpanded && (
            <div className="max-h-60 divide-y divide-slate-100 overflow-y-auto border-t border-slate-100 px-4">
              {priorTurns.map((msg) => (
                <div key={msg.id} className="py-2.5 text-xs">
                  <div className="flex items-center justify-between text-[11px] text-slate-400">
                    <span className="font-semibold text-slate-700">
                      {msg.role === "user" ? "You" : "SiteScribe"}
                    </span>
                    <span>{formatMsgTime(msg.timestamp)}</span>
                  </div>
                  <p className="mt-1 leading-relaxed text-slate-600">{msg.text}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Small Secondary Text Input Fallback */}
      <form onSubmit={handleTextSubmit} className="flex items-center gap-2">
        <Input
          value={textInput}
          onChange={(e) => setTextInput(e.target.value)}
          placeholder="Text fallback — type an update or question..."
          disabled={voiceState === "processing"}
          className="h-9 bg-white text-xs"
          aria-label="Text fallback input"
        />
        <Button
          type="submit"
          size="sm"
          variant="outline"
          disabled={!textInput.trim() || voiceState === "processing"}
          className="h-9 px-3"
        >
          <Send className="h-3.5 w-3.5" />
          <span className="hidden sm:inline">Send</span>
        </Button>
      </form>
    </div>
  );
}
