import {
  ArrowLeft,
  CalendarClock,
  CheckCircle2,
  Circle,
  FileCheck2,
  MessageSquareText,
  Sparkles,
  TrendingUp,
  Volume2,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type {
  DailyFactSignal,
  DailySummaryData,
  PlannedActivity,
} from "@/types/sitescribe";

interface DailySummaryViewProps {
  summary: DailySummaryData | undefined;
  plannedActivities: PlannedActivity[];
  selectedDate: string;
  onChangeDate: (date: string) => void;
  onCompletePendingTask: (taskId: number) => void;
  onSelectReport: (reportId: number) => void;
  onBackToDashboard: () => void;
}

function formatTime(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

export function DailySummaryView({
  summary,
  plannedActivities,
  selectedDate,
  onChangeDate,
  onCompletePendingTask,
  onSelectReport,
  onBackToDashboard,
}: DailySummaryViewProps) {
  const facts = summary?.confirmed_facts;
  const recs = summary?.recommendations;

  const todayIso = new Date().toISOString().slice(0, 10);
  const yesterdayDate = new Date();
  yesterdayDate.setDate(yesterdayDate.getDate() - 1);
  const yesterdayIso = yesterdayDate.toISOString().slice(0, 10);

  const speakSummary = () => {
    if (!recs?.spoken_summary || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(recs.spoken_summary));
  };

  const reportChanges = [...(facts?.reports_created ?? []), ...(facts?.reports_updated ?? [])];
  const upcomingActivities = plannedActivities
    .filter((a) => !a.is_completed && a.activity_date >= selectedDate)
    .slice(0, 6);

  const signalGroups: Array<{ label: string; items: DailyFactSignal[] }> = [
    { label: "Requirements", items: facts?.customer_requirements ?? [] },
    { label: "Objections & Concerns", items: facts?.objections ?? [] },
    { label: "Competitors Mentioned", items: facts?.competitor_mentions ?? [] },
    { label: "Buying Signals", items: facts?.buying_signals ?? [] },
    { label: "Commitments Made", items: facts?.commitments ?? [] },
  ].filter((g) => g.items.length > 0);

  const metrics = [
    { label: "Verified Interactions", value: facts?.total_customer_interactions ?? 0 },
    { label: "Customers Interacted With", value: facts?.customers_visited.length ?? 0 },
    { label: "Reports Created", value: facts?.reports_created.length ?? 0 },
    { label: "Reports Updated", value: facts?.reports_updated.length ?? 0 },
    { label: "Tasks Completed", value: facts?.tasks_completed.length ?? 0 },
  ];

  return (
    <div className="space-y-6">
      {/* Header & Date Controls */}
      <div className="flex flex-col justify-between gap-3 border-b border-slate-200 pb-4 sm:flex-row sm:items-center">
        <div className="flex items-start gap-3">
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={onBackToDashboard}
            className="mt-0.5 shrink-0"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Dashboard
          </Button>
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              End-of-Day Summary ({selectedDate})
            </h2>
            <p className="mt-0.5 text-xs text-slate-600">
              {recs?.summary_text ?? `Grounded database summary for ${selectedDate}.`}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant={selectedDate === todayIso ? "default" : "outline"}
            onClick={() => onChangeDate(todayIso)}
          >
            Today
          </Button>
          <Button
            size="sm"
            variant={selectedDate === yesterdayIso ? "default" : "outline"}
            onClick={() => onChangeDate(yesterdayIso)}
          >
            Yesterday
          </Button>
          <input
            type="date"
            value={selectedDate}
            onChange={(e) => onChangeDate(e.target.value)}
            aria-label="Select summary date"
            className="h-8 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-700"
          />
          <Button size="sm" variant="outline" onClick={speakSummary} disabled={!recs}>
            <Volume2 className="h-3.5 w-3.5" />
            Listen
          </Button>
        </div>
      </div>

      {/* Confirmed Facts Bar */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        {metrics.map((m) => (
          <div key={m.label} className="rounded-xl border border-slate-200 bg-white px-4 py-3">
            <p className="text-[11px] font-medium text-slate-500">{m.label}</p>
            <p className="mt-1 text-xl font-bold text-slate-900 tabular-nums">{m.value}</p>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left Column: Confirmed Customer Interactions, Reports & Insights */}
        <div className="space-y-6 lg:col-span-7">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-sm">
                <MessageSquareText className="h-4 w-4 text-blue-600" />
                Verified Interactions &amp; Customers
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {facts && facts.customers_visited.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {facts.customers_visited.map((cust) => (
                    <span
                      key={cust.customer_id}
                      className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs text-slate-700"
                    >
                      <span className="font-semibold text-slate-900">{cust.customer_name}</span>
                      <span className="text-slate-400">
                        · {cust.interaction_count} interaction(s)
                      </span>
                    </span>
                  ))}
                </div>
              )}

              {!facts || facts.interactions.length === 0 ? (
                <p className="py-4 text-center text-xs text-slate-400">
                  No completed customer interactions recorded on {selectedDate}.
                </p>
              ) : (
                <div className="divide-y divide-slate-100">
                  {facts.interactions.map((inter) => (
                    <button
                      key={inter.id}
                      type="button"
                      onClick={() => onSelectReport(inter.report_id)}
                      className="w-full py-3 text-left transition-colors first:pt-0 last:pb-0 hover:text-blue-700 cursor-pointer"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-slate-900">
                          {inter.customer_name}{" "}
                          <span className="font-normal text-slate-400">· {inter.channel}</span>
                        </span>
                        <span className="text-[11px] text-slate-400">
                          {formatTime(inter.occurred_at)}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-slate-600">{inter.summary}</p>
                    </button>
                  ))}
                </div>
              )}

              {reportChanges.length > 0 && (
                <div className="border-t border-slate-100 pt-3">
                  <p className="mb-2 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    <FileCheck2 className="h-3.5 w-3.5" />
                    Reports Created &amp; Updated
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {reportChanges.map((rep) => (
                      <button
                        key={`${rep.change_type}-${rep.id}`}
                        type="button"
                        onClick={() => onSelectReport(rep.id)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs hover:border-blue-200 cursor-pointer"
                      >
                        <Badge variant={rep.change_type === "Created" ? "success" : "default"}>
                          {rep.change_type}
                        </Badge>
                        <span className="font-medium text-slate-800">{rep.customer_name}</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-sm">
                <TrendingUp className="h-4 w-4 text-blue-600" />
                Customer Developments, Requirements &amp; Commitments
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {(!facts || facts.opportunities_identified.length === 0) &&
              signalGroups.length === 0 ? (
                <p className="py-4 text-center text-xs text-slate-400">
                  No customer developments, objections, competitors, or commitments recorded on{" "}
                  {selectedDate}.
                </p>
              ) : (
                <>
                  {facts && facts.opportunities_identified.length > 0 && (
                    <div className="space-y-2">
                      <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                        Customer Developments
                      </p>
                      {facts.opportunities_identified.map((opp) => (
                        <button
                          key={opp.report_id}
                          type="button"
                          onClick={() => onSelectReport(opp.report_id)}
                          className="w-full rounded-lg border border-slate-200 bg-slate-50/60 p-3 text-left hover:border-blue-200 cursor-pointer"
                        >
                          <p className="text-xs font-semibold text-blue-700">{opp.customer_name}</p>
                          <p className="mt-0.5 line-clamp-2 text-xs text-slate-600">{opp.summary}</p>
                        </button>
                      ))}
                    </div>
                  )}

                  {signalGroups.map((group) => (
                    <div key={group.label} className="space-y-1">
                      <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                        {group.label}
                      </p>
                      {group.items.map((sig, idx) => (
                        <p key={`${group.label}-${idx}`} className="text-xs text-slate-700">
                          <span className="font-semibold text-slate-900">{sig.customer_name}:</span>{" "}
                          {sig.text}
                        </p>
                      ))}
                    </div>
                  ))}
                </>
              )}
            </CardContent>
          </Card>
        </div>

        {/* Right Column: Tasks, Upcoming Activities & Priorities */}
        <div className="space-y-6 lg:col-span-5">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-sm">Tasks Summary</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2.5">
              {(!facts ||
                (facts.overdue_tasks.length === 0 &&
                  facts.tasks_pending.length === 0 &&
                  facts.tasks_completed.length === 0)) && (
                <p className="py-4 text-center text-xs text-slate-400">No tasks recorded.</p>
              )}

              {facts?.overdue_tasks.map((t) => (
                <div
                  key={`ov-${t.id}`}
                  className="flex items-center justify-between gap-2 rounded-lg border border-rose-200 bg-rose-50/50 px-3 py-2 text-xs"
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <button
                      type="button"
                      onClick={() => onCompletePendingTask(t.id)}
                      className="shrink-0 text-rose-500 hover:text-emerald-600 cursor-pointer"
                      aria-label={`Complete ${t.title}`}
                    >
                      <Circle className="h-4 w-4" />
                    </button>
                    <span className="truncate font-medium text-rose-900">{t.title}</span>
                  </div>
                  <Badge variant="danger">Overdue</Badge>
                </div>
              ))}

              {facts?.tasks_pending.map((t) => (
                <div
                  key={`pend-${t.id}`}
                  className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs"
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <button
                      type="button"
                      onClick={() => onCompletePendingTask(t.id)}
                      className="shrink-0 text-slate-400 hover:text-emerald-600 cursor-pointer"
                      aria-label={`Complete ${t.title}`}
                    >
                      <Circle className="h-4 w-4" />
                    </button>
                    <span className="truncate font-medium text-slate-800">{t.title}</span>
                  </div>
                  <span className="shrink-0 text-[11px] text-slate-500">Pending</span>
                </div>
              ))}

              {facts?.tasks_completed.map((t) => (
                <div
                  key={`done-${t.id}`}
                  className="flex items-center gap-2 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-500"
                >
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                  <span className="truncate line-through">{t.title}</span>
                </div>
              ))}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="flex items-center gap-2 text-sm">
                <CalendarClock className="h-4 w-4 text-blue-600" />
                Upcoming Scheduled Activities
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {upcomingActivities.length === 0 ? (
                <p className="py-3 text-center text-xs text-slate-400">
                  No upcoming scheduled activities.
                </p>
              ) : (
                upcomingActivities.map((act) => (
                  <div
                    key={act.id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50/60 px-3 py-2 text-xs"
                  >
                    <div className="min-w-0">
                      <p className="truncate font-medium text-slate-900">{act.title}</p>
                      {act.customer_name && (
                        <p className="text-[11px] text-slate-500">{act.customer_name}</p>
                      )}
                    </div>
                    <span className="shrink-0 text-[11px] text-slate-500 tabular-nums">
                      {act.activity_date}
                      {act.activity_time ? ` · ${act.activity_time.slice(0, 5)}` : ""}
                    </span>
                  </div>
                ))
              )}
            </CardContent>
          </Card>

          <Card className="border-blue-200 bg-blue-50/30">
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
              <CardTitle className="flex items-center gap-2 text-sm text-slate-900">
                <Sparkles className="h-4 w-4 text-blue-600" />
                Recommended Priorities
              </CardTitle>
              <Badge variant="default">AI Suggested</Badge>
            </CardHeader>
            <CardContent className="space-y-2">
              {!recs || recs.tomorrows_priorities.length === 0 ? (
                <p className="py-3 text-center text-xs text-slate-400">
                  No follow-up priorities queued.
                </p>
              ) : (
                recs.tomorrows_priorities.map((item) => (
                  <div
                    key={`${item.source_type}-${item.source_id}`}
                    className="flex items-start gap-2.5 rounded-lg border border-blue-100 bg-white p-3"
                  >
                    <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-blue-600 text-[11px] font-bold text-white">
                      {item.rank}
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="text-xs font-semibold text-slate-900">{item.title}</p>
                      <p className="mt-0.5 text-[11px] text-slate-500">
                        {item.customer_name ?? "General"} · {item.due_label}
                      </p>
                    </div>
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
