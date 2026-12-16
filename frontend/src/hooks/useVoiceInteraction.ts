import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "@/api/client";
import type { UtteranceResult } from "@/types/sitescribe";

export type VoiceInteractionState = "idle" | "listening" | "processing" | "speaking";
export type MicPermissionStatus = "prompt" | "granted" | "denied" | "unsupported";

const AUDIO_BAR_COUNT = 12;
const IDLE_AUDIO_LEVELS: number[] = Array.from({ length: AUDIO_BAR_COUNT }, () => 0);
export const DEFAULT_SILENCE_DELAY_MS = 1800;

interface SpeechRecognitionAlternativeLike {
  transcript: string;
  confidence?: number;
}

interface SpeechRecognitionResultLike {
  isFinal: boolean;
  length: number;
  0: SpeechRecognitionAlternativeLike;
}

interface SpeechRecognitionEventLike {
  resultIndex: number;
  results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionErrorEventLike {
  error: string;
  message?: string;
}

interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onstart: (() => void) | null;
  onspeechstart: (() => void) | null;
  onspeechend: (() => void) | null;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

function getSpeechRecognitionCtor(): (new () => SpeechRecognitionLike) | null {
  if (typeof window === "undefined") return null;
  const win = window as unknown as Record<string, unknown>;
  return (win.SpeechRecognition || win.webkitSpeechRecognition || null) as
    | (new () => SpeechRecognitionLike)
    | null;
}

function mapSpeechError(errorCode: string): { message: string; fatal: boolean } {
  switch (errorCode) {
    case "not-allowed":
    case "service-not-allowed":
      return {
        message:
          "Microphone permission was denied. Enable microphone access in your browser settings or use the text input below.",
        fatal: true,
      };
    case "audio-capture":
      return {
        message:
          "No working microphone was detected. Verify your audio input device or use text input below.",
        fatal: true,
      };
    case "network":
      return {
        message:
          "Browser speech recognition hit a network error. You can continue using text input below.",
        fatal: true,
      };
    case "no-speech":
      return {
        message: "No speech detected yet — keep speaking or tap Restart Mic.",
        fatal: false,
      };
    case "aborted":
      return { message: "", fatal: false };
    default:
      return {
        message: `Speech recognition error (${errorCode}). Use text input if the issue persists.`,
        fatal: true,
      };
  }
}

export function useVoiceInteraction(
  sessionId: string | null,
  onUtteranceSaved?: (result: UtteranceResult) => void,
) {
  const qc = useQueryClient();
  const [voiceState, setVoiceState] = useState<VoiceInteractionState>("idle");
  const [finalizedTranscript, setFinalizedTranscript] = useState("");
  const [interimTranscript, setInterimTranscript] = useState("");
  const [ttsEnabled, setTtsEnabled] = useState(true);
  const [autoSendOnSilence, setAutoSendOnSilence] = useState(true);
  const [silenceDelayMs, setSilenceDelayMs] = useState(DEFAULT_SILENCE_DELAY_MS);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [noticeMessage, setNoticeMessage] = useState<string | null>(null);
  const [permissionStatus, setPermissionStatus] = useState<MicPermissionStatus>("prompt");
  const [audioLevels, setAudioLevels] = useState<number[]>(IDLE_AUDIO_LEVELS);
  const [hasLiveAudioMeter, setHasLiveAudioMeter] = useState(false);

  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const finalizedRef = useRef("");
  const interimRef = useRef("");
  const pendingActionRef = useRef<"send" | "cancel" | "restart" | null>(null);
  const keepListeningRef = useRef(false);
  const isSubmittingRef = useRef(false);
  const silenceTimerRef = useRef<number | null>(null);
  const autoSendRef = useRef(true);
  autoSendRef.current = autoSendOnSilence;
  const silenceDelayRef = useRef(DEFAULT_SILENCE_DELAY_MS);
  silenceDelayRef.current = silenceDelayMs;
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const rafIdRef = useRef<number | null>(null);

  const speechSupported = getSpeechRecognitionCtor() !== null;
  const ttsSupported = typeof window !== "undefined" && "speechSynthesis" in window;

  useEffect(() => {
    if (!speechSupported) {
      setPermissionStatus("unsupported");
      return;
    }
    let mounted = true;
    if (navigator.permissions?.query) {
      navigator.permissions
        .query({ name: "microphone" as PermissionName })
        .then((status) => {
          if (!mounted) return;
          setPermissionStatus(status.state as MicPermissionStatus);
          status.onchange = () => {
            if (mounted) {
              setPermissionStatus(status.state as MicPermissionStatus);
            }
          };
        })
        .catch(() => {
          // Some browsers do not implement microphone permission query; ignore safely.
        });
    }
    return () => {
      mounted = false;
    };
  }, [speechSupported]);

  const clearSilenceTimer = useCallback(() => {
    if (silenceTimerRef.current !== null) {
      window.clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
    }
  }, []);

  const stopAudioMeter = useCallback(() => {
    if (rafIdRef.current !== null) {
      window.cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }
    if (mediaStreamRef.current) {
      for (const track of mediaStreamRef.current.getTracks()) {
        track.stop();
      }
      mediaStreamRef.current = null;
    }
    if (audioContextRef.current) {
      void audioContextRef.current.close().catch(() => {});
      audioContextRef.current = null;
    }
    setHasLiveAudioMeter(false);
    setAudioLevels(IDLE_AUDIO_LEVELS);
  }, []);

  const startAudioMeter = useCallback(async () => {
    if (
      typeof window === "undefined" ||
      typeof navigator === "undefined" ||
      !navigator.mediaDevices?.getUserMedia
    ) {
      return;
    }
    if (mediaStreamRef.current && audioContextRef.current) {
      return;
    }
    try {
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!AudioCtx) return;

      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!keepListeningRef.current) {
        for (const track of stream.getTracks()) {
          track.stop();
        }
        return;
      }

      const ctx = new AudioCtx();
      const source = ctx.createMediaStreamSource(stream);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 64;
      analyser.smoothingTimeConstant = 0.6;
      source.connect(analyser);

      mediaStreamRef.current = stream;
      audioContextRef.current = ctx;
      setHasLiveAudioMeter(true);

      const bins = new Uint8Array(analyser.frequencyBinCount);
      const tick = () => {
        if (!keepListeningRef.current || !audioContextRef.current) {
          return;
        }
        analyser.getByteFrequencyData(bins);
        // Sample voice-range bins 1..12 and apply a small noise floor threshold
        const nextLevels: number[] = [];
        for (let i = 0; i < AUDIO_BAR_COUNT; i++) {
          const raw = bins[Math.min(i + 1, bins.length - 1)] ?? 0;
          const gated = raw <= 14 ? 0 : (raw - 14) / 210;
          nextLevels.push(Math.min(1, Math.max(0, gated)));
        }
        setAudioLevels(nextLevels);
        rafIdRef.current = window.requestAnimationFrame(tick);
      };
      rafIdRef.current = window.requestAnimationFrame(tick);
    } catch {
      // SpeechRecognition works independently even if Web Audio stream access fails.
      setHasLiveAudioMeter(false);
    }
  }, []);

  const stopSpeaking = useCallback(() => {
    if (ttsSupported) {
      window.speechSynthesis.cancel();
    }
    setVoiceState((prev) => (prev === "speaking" ? "idle" : prev));
  }, [ttsSupported]);

  const speakText = useCallback(
    (text: string) => {
      if (!ttsEnabled || !ttsSupported || !text.trim()) {
        setVoiceState("idle");
        return;
      }

      // Stop active mic before speaking so TTS audio is never captured as user input
      if (recognitionRef.current) {
        keepListeningRef.current = false;
        pendingActionRef.current = "cancel";
        try {
          recognitionRef.current.abort();
        } catch {
          // ignore
        }
      }

      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.rate = 1.0;
      utterance.pitch = 1.0;
      utterance.onstart = () => setVoiceState("speaking");
      utterance.onend = () => setVoiceState("idle");
      utterance.onerror = () => setVoiceState("idle");
      window.speechSynthesis.speak(utterance);
    },
    [ttsEnabled, ttsSupported],
  );

  const sendCompleteUtterance = useCallback(
    async (
      rawText: string,
      source: "voice" | "text",
      selectedOptionId?: string,
    ) => {
      const completeText = rawText.trim();
      if (!completeText || isSubmittingRef.current) {
        if (!completeText) setVoiceState("idle");
        return;
      }

      isSubmittingRef.current = true;
      let activeSessionId = sessionId;
      setErrorMessage(null);
      setNoticeMessage(null);
      stopSpeaking();
      setVoiceState("processing");

      try {
        if (!activeSessionId) {
          const created = await api.createSession({ title: "Voice Assistant Session" });
          activeSessionId = created.data.id;
        }
        const payload = {
          transcript: completeText,
          source,
          occurred_at: new Date().toISOString(),
          idempotency_key: crypto.randomUUID(),
          selected_option_id: selectedOptionId,
        };
        let res;
        try {
          res = await api.submitUtterance(activeSessionId, payload);
        } catch (innerErr) {
          if (innerErr instanceof ApiError && innerErr.status === 404) {
            const recreated = await api.createSession({ title: "Voice Assistant Session" });
            activeSessionId = recreated.data.id;
            res = await api.submitUtterance(activeSessionId, payload);
          } else {
            throw innerErr;
          }
        }
        qc.invalidateQueries({ queryKey: ["sessions"] });
        qc.invalidateQueries({ queryKey: ["customers"] });
        qc.invalidateQueries({ queryKey: ["reports"] });
        qc.invalidateQueries({ queryKey: ["reports-all"] });
        qc.invalidateQueries({ queryKey: ["report-detail"] });
        qc.invalidateQueries({ queryKey: ["report-conversations"] });
        qc.invalidateQueries({ queryKey: ["tasks"] });
        qc.invalidateQueries({ queryKey: ["planned-activities"] });
        qc.invalidateQueries({ queryKey: ["daily-summary"] });
        onUtteranceSaved?.(res.data);

        const replyText = String(res.data.assistant_message?.text ?? "");
        speakText(replyText);
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : "Failed to send utterance to backend.");
        setVoiceState("idle");
      } finally {
        isSubmittingRef.current = false;
      }
    },
    [onUtteranceSaved, qc, sessionId, speakText, stopSpeaking],
  );

  const flushBufferedTranscriptAndSend = useCallback(() => {
    const fullText = `${finalizedRef.current} ${interimRef.current}`.trim();
    finalizedRef.current = "";
    interimRef.current = "";
    setFinalizedTranscript("");
    setInterimTranscript("");
    if (fullText) {
      void sendCompleteUtterance(fullText, "voice");
    } else {
      setNoticeMessage("No speech was captured before stopping.");
      setVoiceState("idle");
    }
  }, [sendCompleteUtterance]);

  const stopAndSend = useCallback(() => {
    clearSilenceTimer();
    if (isSubmittingRef.current || pendingActionRef.current === "send") {
      return;
    }
    keepListeningRef.current = false;
    stopAudioMeter();
    if (recognitionRef.current) {
      pendingActionRef.current = "send";
      try {
        recognitionRef.current.stop();
      } catch {
        pendingActionRef.current = null;
        recognitionRef.current = null;
        flushBufferedTranscriptAndSend();
      }
    } else {
      flushBufferedTranscriptAndSend();
    }
  }, [clearSilenceTimer, flushBufferedTranscriptAndSend, stopAudioMeter]);

  const launchRecognition = useCallback(
    (preserveExistingBuffer: boolean) => {
      if (isSubmittingRef.current) {
        return;
      }
      const Ctor = getSpeechRecognitionCtor();
      if (!Ctor) {
        setErrorMessage(
          "Web Speech API (SpeechRecognition) is not supported in this browser. Please use the text input below.",
        );
        return;
      }
      if (recognitionRef.current && !preserveExistingBuffer) {
        return;
      }

      stopSpeaking();
      setErrorMessage(null);
      setNoticeMessage(null);

      if (!preserveExistingBuffer) {
        finalizedRef.current = "";
        interimRef.current = "";
        setFinalizedTranscript("");
        setInterimTranscript("");
      }

      const rec = new Ctor();
      rec.lang = "en-US";
      rec.continuous = true;
      rec.interimResults = true;
      rec.maxAlternatives = 1;

      pendingActionRef.current = null;
      keepListeningRef.current = true;

      const armSilenceTimer = () => {
        clearSilenceTimer();
        const hasAnyText = Boolean(finalizedRef.current || interimRef.current);
        if (!autoSendRef.current || !hasAnyText) {
          return;
        }
        silenceTimerRef.current = window.setTimeout(() => {
          silenceTimerRef.current = null;
          stopAndSend();
        }, silenceDelayRef.current);
      };

      rec.onstart = () => {
        setPermissionStatus("granted");
        setVoiceState("listening");
        void startAudioMeter();
      };

      // User started speaking again before the pause timeout elapsed: avoid cutting off mid-sentence
      rec.onspeechstart = () => {
        clearSilenceTimer();
      };

      // Browser detected end of phrase: wait for the configured pause threshold before committing
      rec.onspeechend = () => {
        armSilenceTimer();
      };

      rec.onresult = (event) => {
        let newFinalChunk = "";
        let currentInterim = "";

        for (let i = event.resultIndex; i < event.results.length; i++) {
          const piece = event.results[i][0]?.transcript ?? "";
          if (event.results[i].isFinal) {
            newFinalChunk += `${piece} `;
          } else {
            currentInterim += piece;
          }
        }

        if (newFinalChunk.trim()) {
          finalizedRef.current = `${finalizedRef.current} ${newFinalChunk}`.trim();
          setFinalizedTranscript(finalizedRef.current);
        }
        interimRef.current = currentInterim.trim();
        setInterimTranscript(interimRef.current);

        // Reset silence auto-send timer whenever speech updates arrive
        armSilenceTimer();
      };

      rec.onerror = (event) => {
        const mapped = mapSpeechError(event.error);
        if (event.error === "not-allowed" || event.error === "service-not-allowed") {
          setPermissionStatus("denied");
        }
        if (mapped.fatal) {
          clearSilenceTimer();
          keepListeningRef.current = false;
          stopAudioMeter();
          setErrorMessage(mapped.message);
          setVoiceState("idle");
        } else if (mapped.message) {
          setNoticeMessage(mapped.message);
        }
      };

      rec.onend = () => {
        recognitionRef.current = null;
        const action = pendingActionRef.current;
        pendingActionRef.current = null;

        if (action === "send") {
          clearSilenceTimer();
          stopAudioMeter();
          flushBufferedTranscriptAndSend();
          return;
        }

        if (action === "cancel") {
          clearSilenceTimer();
          stopAudioMeter();
          finalizedRef.current = "";
          interimRef.current = "";
          setFinalizedTranscript("");
          setInterimTranscript("");
          setVoiceState("idle");
          return;
        }

        if (action === "restart") {
          launchRecognition(true);
          return;
        }

        // Browser stopped recognition naturally on pause: keep accumulated multi-sentence buffer
        // and continue listening automatically while waiting out any active pause threshold
        if (keepListeningRef.current) {
          try {
            launchRecognition(true);
          } catch {
            clearSilenceTimer();
            keepListeningRef.current = false;
            stopAudioMeter();
            setVoiceState("idle");
          }
        } else {
          clearSilenceTimer();
          stopAudioMeter();
          setVoiceState("idle");
        }
      };

      recognitionRef.current = rec;
      try {
        rec.start();
      } catch (err) {
        clearSilenceTimer();
        keepListeningRef.current = false;
        stopAudioMeter();
        recognitionRef.current = null;
        setErrorMessage(
          err instanceof Error ? err.message : "Could not start browser microphone input.",
        );
        setVoiceState("idle");
      }
    },
    [
      clearSilenceTimer,
      flushBufferedTranscriptAndSend,
      startAudioMeter,
      stopAndSend,
      stopAudioMeter,
      stopSpeaking,
    ],
  );

  const startListening = useCallback(() => {
    if (voiceState !== "idle") return;
    launchRecognition(false);
  }, [launchRecognition, voiceState]);

  const cancelListening = useCallback(() => {
    clearSilenceTimer();
    keepListeningRef.current = false;
    stopAudioMeter();
    if (recognitionRef.current) {
      pendingActionRef.current = "cancel";
      recognitionRef.current.abort();
    } else {
      finalizedRef.current = "";
      interimRef.current = "";
      setFinalizedTranscript("");
      setInterimTranscript("");
      setVoiceState("idle");
    }
  }, [clearSilenceTimer]);

  const restartMicrophone = useCallback(() => {
    clearSilenceTimer();
    if (recognitionRef.current) {
      pendingActionRef.current = "restart";
      recognitionRef.current.abort();
    } else {
      launchRecognition(true);
    }
  }, [clearSilenceTimer, launchRecognition]);

  const stopSpeakingAndRestartMic = useCallback(() => {
    clearSilenceTimer();
    stopSpeaking();
    launchRecognition(false);
  }, [clearSilenceTimer, launchRecognition, stopSpeaking]);

  useEffect(() => {
    return () => {
      clearSilenceTimer();
      keepListeningRef.current = false;
      stopAudioMeter();
      if (recognitionRef.current) {
        pendingActionRef.current = "cancel";
        try {
          recognitionRef.current.abort();
        } catch {
          // ignore
        }
      }
      if (ttsSupported) {
        window.speechSynthesis.cancel();
      }
    };
  }, [clearSilenceTimer, ttsSupported]);

  const liveTranscript = `${finalizedTranscript} ${interimTranscript}`.trim();

  return {
    voiceState,
    speechSupported,
    ttsSupported,
    ttsEnabled,
    setTtsEnabled,
    autoSendOnSilence,
    setAutoSendOnSilence,
    silenceDelayMs,
    setSilenceDelayMs,
    permissionStatus,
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
  };
}
