import {
  ArrowRight,
  CalendarClock,
  CheckCircle2,
  Circle,
  Mic,
  Sparkles,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { DailySummaryView } from "@/components/views/DailySummaryView";
import type {
  DailySummaryData,
  NavSection,
  PlannedActivity,
  SalesTask,
} from "@/types/sitescribe";

interface DashboardViewProps {
  summary: DailySummaryData | undefined;
  tasks: SalesTask[];
  plannedActivities: PlannedActivity[];
  isLoading: boolean;
  showFullSummary: boolean;
  selectedDate: string;
  onChangeDate: (date: string) => void;
  onToggleFullSummary: (open: boolean) => void;
  onToggleTask: (task: SalesTask) => void;
  onToggleActivity: (activityId: number, currentCompleted: boolean) => void;
  onNavigate: (section: NavSection) => void;
  onSelectReport: (reportId: number) => void;
}

function getGreeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

function formatDue(iso?: string | null): string {
  if (!iso) return "No due date";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

export function DashboardView({
  summary,
  tasks,
  plannedActivities,
  isLoading,
  showFullSummary,
  selectedDate,
  onChangeDate,
  onToggleFullSummary,
  onToggleTask,
  onToggleActivity,
  onNavigate,
  onSelectReport,
}: DashboardViewProps) {
  if (showFullSummary) {
    return (
      <DailySummaryView
        summary={summary}
        plannedActivities={plannedActivities}
        selectedDate={selectedDate}
        onChangeDate={onChangeDate}
        onCompletePendingTask={(taskId) =>
          onToggleTask({ id: taskId, status: "pending" } as SalesTask)
        }
        onSelectReport={onSelectReport}
        onBackToDashboard={() => onToggleFullSummary(false)}
      />
    );
  }

  const metrics = summary?.metrics ?? {
    interactions_today: 0,
    customers_visited: 0,
    reports_created: 0,
    reports_updated: 0,
    pending_followups: 0,
    overdue_tasks: 0,
    planned_activities_today: 0,
  };

  const todayFormatted = new Date().toLocaleDateString("en-US", {
    weekday: "long",
    month: "long",
    day: "numeric",
  });

  const plannedToday = summary?.planned_activities_today ?? [];
  const pendingFollowUps = tasks
    .filter((t) => t.status !== "completed" && t.status !== "cancelled")
    .slice(0, 6);
  const recentInteractions = summary?.confirmed_facts.interactions ?? [];

  return (
    <div className="space-y-4">
      {/* Compact Greeting Bar + Prominent Voice-First CTA */}
      <section className="flex flex-col justify-between gap-3 rounded-xl border border-slate-200 bg-white px-5 py-3.5 sm:flex-row sm:items-center">
        <div>
          <div className="flex flex-wrap items-baseline gap-x-2">
            <h2 className="text-base font-semibold tracking-tight text-slate-900">
              {getGreeting()}, Spoorthy
            </h2>
            <span className="text-xs text-slate-400">{todayFormatted}</span>
          </div>
          <p className="mt-0.5 text-xs text-slate-600">
            {isLoading
              ? "Loading your day..."
              : `${metrics.planned_activities_today} planned today · ${metrics.pending_followups} pending follow-up${metrics.pending_followups === 1 ? "" : "s"}${metrics.overdue_tasks > 0 ? ` (${metrics.overdue_tasks} overdue)` : ""}`}
          </p>
        </div>

        <Button onClick={() => onNavigate("voice")} className="shrink-0 self-start sm:self-center">
          <Mic className="h-4 w-4" />
          Talk to SiteScribe
        </Button>
      </section>

      {/* Today's Schedule & Pending Follow-ups */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <Card className="lg:col-span-5">
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2.5">
            <CardTitle className="flex items-center gap-2 text-sm">
              <CalendarClock className="h-4 w-4 text-blue-600" />
              Today&apos;s Schedule
            </CardTitle>
            <Button size="sm" variant="ghost" onClick={() => onNavigate("tasks")}>
              Manage
              <ArrowRight className="h-3.5 w-3.5" />
            </Button>
          </CardHeader>
          <CardContent>
            {plannedToday.length === 0 ? (
              <p className="py-1 text-xs text-slate-400">
                No appointments scheduled for today yet.
              </p>
            ) : (
              <div className="divide-y divide-slate-100">
                {plannedToday.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center justify-between gap-3 py-2 first:pt-0 last:pb-0"
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <button
                        type="button"
                        onClick={() => onToggleActivity(item.id, item.is_completed)}
                        className="shrink-0 text-slate-400 hover:text-blue-600 cursor-pointer"
                        aria-label={`Toggle ${item.title}`}
                      >
                        {item.is_completed ? (
                          <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                        ) : (
                          <Circle className="h-4 w-4" />
                        )}
                      </button>
                      <span
                        className={`truncate text-xs font-medium ${
                          item.is_completed ? "text-slate-400 line-through" : "text-slate-900"
                        }`}
                      >
                        {item.title}
                      </span>
                    </div>
                    <span className="shrink-0 text-[11px] text-slate-500">
                      {item.activity_time ? item.activity_time.slice(0, 5) : "Anytime"}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-7">
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2.5">
            <CardTitle className="text-sm">Pending Follow-ups</CardTitle>
            <Button size="sm" variant="ghost" onClick={() => onNavigate("tasks")}>
              All tasks
              <ArrowRight className="h-3.5 w-3.5" />
            </Button>
          </CardHeader>
          <CardContent>
            {pendingFollowUps.length === 0 ? (
              <p className="py-1 text-xs text-slate-400">No pending follow-ups right now.</p>
            ) : (
              <div className="divide-y divide-slate-100">
                {pendingFollowUps.map((task) => (
                  <div
                    key={task.id}
                    className="flex items-center justify-between gap-3 py-2 first:pt-0 last:pb-0"
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <button
                        type="button"
                        onClick={() => onToggleTask(task)}
                        className="shrink-0 text-slate-400 hover:text-blue-600 cursor-pointer"
                        aria-label={`Mark ${task.title} complete`}
                      >
                        <Circle className="h-4 w-4" />
                      </button>
                      <div className="min-w-0">
                        <p className="truncate text-xs font-medium text-slate-900">{task.title}</p>
                        {task.customer_name && (
                          <p className="truncate text-[11px] text-slate-500">
                            {task.customer_name}
                          </p>
                        )}
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-2">
                      {task.is_overdue && <Badge variant="danger">Overdue</Badge>}
                      <span
                        className={`text-[11px] ${
                          task.is_overdue ? "font-medium text-rose-600" : "text-slate-500"
                        }`}
                      >
                        {formatDue(task.due_at)}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Recent Customer Activity & Concise Daily Summary */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <Card className="lg:col-span-7">
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2.5">
            <CardTitle className="text-sm">Recent Customer Activity</CardTitle>
            <Button size="sm" variant="ghost" onClick={() => onNavigate("reports")}>
              Customers
              <ArrowRight className="h-3.5 w-3.5" />
            </Button>
          </CardHeader>
          <CardContent className="space-y-2">
            {recentInteractions.length === 0 ? (
              <p className="py-1 text-xs text-slate-400">
                No customer interactions logged today yet.
              </p>
            ) : (
              recentInteractions.map((inter) => (
                <button
                  key={inter.id}
                  type="button"
                  onClick={() => onSelectReport(inter.report_id)}
                  className="w-full rounded-lg border border-slate-100 px-3.5 py-2.5 text-left transition-colors hover:border-blue-200 hover:bg-blue-50/30 cursor-pointer"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-900">
                      {inter.customer_name}
                    </span>
                    <span className="shrink-0 text-[11px] text-slate-400">
                      {formatDue(inter.occurred_at)}
                    </span>
                  </div>
                  <p className="mt-1 line-clamp-2 text-xs text-slate-600">{inter.summary}</p>
                </button>
              ))
            )}
          </CardContent>
        </Card>

        <Card className="lg:col-span-5">
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2.5">
            <CardTitle className="flex items-center gap-2 text-sm">
              <Sparkles className="h-4 w-4 text-blue-600" />
              Daily Summary
            </CardTitle>
            <Button size="sm" variant="outline" onClick={() => onToggleFullSummary(true)}>
              View full summary
            </Button>
          </CardHeader>
          <CardContent>
            <p className="text-xs leading-relaxed text-slate-600">
              {summary?.recommendations.summary_text ??
                "Your verified interactions, report changes, and priorities will appear here."}
            </p>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
