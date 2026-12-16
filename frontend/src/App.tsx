import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { Sidebar } from "@/components/layout/Sidebar";
import { Topbar } from "@/components/layout/Topbar";
import { CustomerReportsView } from "@/components/views/CustomerReportsView";
import { DashboardView } from "@/components/views/DashboardView";
import { TaskManagerView } from "@/components/views/TaskManagerView";
import { VoiceAssistantView } from "@/components/views/VoiceAssistantView";
import type { NavSection, NotificationItem, SalesTask, TaskPriority } from "@/types/sitescribe";

const SECTION_TITLES: Record<NavSection, string> = {
  voice: "Voice Assistant",
  dashboard: "Dashboard",
  reports: "Customers",
  tasks: "Tasks",
};

const SECTION_ROUTES: Record<NavSection, string> = {
  voice: "/voice",
  dashboard: "/dashboard",
  reports: "/customers",
  tasks: "/tasks",
};

function parseRouteFromLocation(): { section: NavSection; showFullSummary: boolean } {
  if (typeof window === "undefined") {
    return { section: "voice", showFullSummary: false };
  }
  const path = window.location.pathname.toLowerCase().replace(/\/+$/, "") || "/";
  if (path === "/dashboard/summary" || window.location.hash === "#summary") {
    return { section: "dashboard", showFullSummary: true };
  }
  if (path === "/dashboard") {
    return { section: "dashboard", showFullSummary: false };
  }
  if (path === "/customers" || path === "/reports") {
    return { section: "reports", showFullSummary: false };
  }
  if (path === "/tasks") {
    return { section: "tasks", showFullSummary: false };
  }
  return { section: "voice", showFullSummary: false };
}

function buildRoutePath(section: NavSection, fullSummary: boolean): string {
  if (section === "dashboard" && fullSummary) {
    return "/dashboard/summary";
  }
  return SECTION_ROUTES[section];
}

export function App() {
  const qc = useQueryClient();
  const initialRoute = useMemo(() => parseRouteFromLocation(), []);
  const [activeSection, setActiveSection] = useState<NavSection>(initialRoute.section);
  const [showFullSummary, setShowFullSummary] = useState(initialRoute.showFullSummary);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [selectedReportId, setSelectedReportId] = useState<number | null>(null);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [summaryDate, setSummaryDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [readNotifIds, setReadNotifIds] = useState<Set<string>>(new Set());

  useEffect(() => {
    const currentPath = window.location.pathname.toLowerCase().replace(/\/+$/, "") || "/";
    if (currentPath === "/" || currentPath === "/login") {
      window.history.replaceState(null, "", SECTION_ROUTES.voice);
    }

    const onPopState = () => {
      const parsed = parseRouteFromLocation();
      setActiveSection(parsed.section);
      setShowFullSummary(parsed.showFullSummary);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const syncRoute = (section: NavSection, fullSummary = false) => {
    const targetPath = buildRoutePath(section, fullSummary);
    if (window.location.pathname !== targetPath) {
      window.history.pushState(null, "", targetPath);
    }
  };

  const customersQuery = useQuery({
    queryKey: ["customers"],
    queryFn: () => api.listCustomers(),
  });

  const reportsQuery = useQuery({
    queryKey: ["reports-all"],
    queryFn: () => api.listReports(),
  });

  const tasksQuery = useQuery({
    queryKey: ["tasks"],
    queryFn: () => api.listTasks(),
  });

  const activitiesQuery = useQuery({
    queryKey: ["planned-activities"],
    queryFn: () => api.listPlannedActivities(),
  });

  const summaryQuery = useQuery({
    queryKey: ["daily-summary", summaryDate],
    queryFn: () => api.getDailySummary(summaryDate),
  });

  const sessionsQuery = useQuery({
    queryKey: ["sessions"],
    queryFn: () => api.listSessions(),
  });

  const invalidateAll = () => {
    qc.invalidateQueries({ queryKey: ["customers"] });
    qc.invalidateQueries({ queryKey: ["reports"] });
    qc.invalidateQueries({ queryKey: ["reports-all"] });
    qc.invalidateQueries({ queryKey: ["tasks"] });
    qc.invalidateQueries({ queryKey: ["planned-activities"] });
    qc.invalidateQueries({ queryKey: ["daily-summary"] });
  };

  const toggleTaskMut = useMutation({
    mutationFn: (task: SalesTask) =>
      api.updateTaskStatus(task.id, task.status === "completed" ? "pending" : "completed"),
    onSuccess: invalidateAll,
  });

  const updateTaskMut = useMutation({
    mutationFn: ({
      taskId,
      due_at,
      priority,
    }: {
      taskId: number;
      due_at?: string | null;
      priority?: TaskPriority;
    }) => api.updateTask(taskId, { due_at, priority }),
    onSuccess: invalidateAll,
  });

  const addTaskMut = useMutation({
    mutationFn: api.createTask,
    onSuccess: invalidateAll,
  });

  const deleteTaskMut = useMutation({
    mutationFn: api.deleteTask,
    onSuccess: invalidateAll,
  });

  const addActivityMut = useMutation({
    mutationFn: api.createPlannedActivity,
    onSuccess: invalidateAll,
  });

  const toggleActivityMut = useMutation({
    mutationFn: ({ id, currentCompleted }: { id: number; currentCompleted: boolean }) =>
      api.updatePlannedActivity(id, { is_completed: !currentCompleted }),
    onSuccess: invalidateAll,
  });

  const rescheduleActivityMut = useMutation({
    mutationFn: ({
      id,
      activity_date,
      activity_time,
    }: {
      id: number;
      activity_date: string;
      activity_time?: string | null;
    }) => api.updatePlannedActivity(id, { activity_date, activity_time }),
    onSuccess: invalidateAll,
  });

  const createSessionMut = useMutation({
    mutationFn: () =>
      api.createSession({
        title: `Voice Session (${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })})`,
      }),
    onSuccess: (res) => {
      setActiveSessionId(res.data.id);
      qc.invalidateQueries({ queryKey: ["sessions"] });
    },
  });

  const customers = customersQuery.data?.data ?? [];
  const reports = reportsQuery.data?.data ?? [];
  const tasks = tasksQuery.data?.data ?? [];
  const plannedActivities = activitiesQuery.data?.data ?? [];
  const summary = summaryQuery.data?.data;
  const sessions = sessionsQuery.data?.data ?? [];
  const activeSession =
    sessions.find((s) => s.id === activeSessionId) ?? sessions[0] ?? null;

  const pendingTaskCount = tasks.filter(
    (t) => t.status === "pending" || t.status === "in_progress",
  ).length;

  const notifications = useMemo<NotificationItem[]>(() => {
    const items: NotificationItem[] = [];
    const overdue = tasks.find((t) => t.is_overdue);
    if (overdue) {
      items.push({
        id: `ov-${overdue.id}`,
        title: `Overdue: ${overdue.customer_name ?? "Task"}`,
        detail: overdue.title,
        timeAgo: "Now",
        unread: !readNotifIds.has(`ov-${overdue.id}`),
        targetSection: "tasks",
      });
    }
    if (summary) {
      items.push({
        id: "sum-today",
        title: "Daily Summary synced",
        detail: `${summary.metrics.interactions_today} interaction(s) logged.`,
        timeAgo: "Today",
        unread: !readNotifIds.has("sum-today"),
        targetSection: "dashboard",
      });
    }
    return items;
  }, [tasks, summary, readNotifIds]);

  const handleNavigate = (section: NavSection) => {
    setActiveSection(section);
    const nextSummary = section === "dashboard" ? showFullSummary : false;
    if (section !== "dashboard") {
      setShowFullSummary(false);
    }
    syncRoute(section, nextSummary);
  };

  const handleToggleFullSummary = (open: boolean) => {
    setShowFullSummary(open);
    if (activeSection === "dashboard") {
      syncRoute("dashboard", open);
    }
  };

  const handleOpenCustomerReport = (customerId: number) => {
    const match = reports.find((r) => r.customer_id === customerId);
    if (match) {
      setSelectedReportId(match.id);
    }
    setActiveSection("reports");
    setShowFullSummary(false);
    syncRoute("reports", false);
  };

  return (
    <div className="flex min-h-screen bg-[#f8fafc] text-slate-900">
      <Sidebar
        activeSection={activeSection}
        onSelect={handleNavigate}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
        pendingTaskCount={pendingTaskCount}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar
          sectionTitle={
            activeSection === "dashboard" && showFullSummary
              ? "Daily Summary"
              : SECTION_TITLES[activeSection]
          }
          onOpenMobileMenu={() => setMobileMenuOpen(true)}
          notifications={notifications}
          onMarkAllRead={() => setReadNotifIds(new Set(notifications.map((n) => n.id)))}
          onNavigate={handleNavigate}
        />

        <main className="mx-auto w-full max-w-6xl flex-1 p-4 sm:p-6">
          {(customersQuery.isError || reportsQuery.isError) && (
            <div className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700">
              Unable to reach the FastAPI backend at <code>/api/v1</code>. Make sure Uvicorn is
              running on port 8000.
            </div>
          )}

          {activeSection === "dashboard" && (
            <DashboardView
              summary={summary}
              tasks={tasks}
              plannedActivities={plannedActivities}
              isLoading={summaryQuery.isLoading}
              showFullSummary={showFullSummary}
              selectedDate={summaryDate}
              onChangeDate={setSummaryDate}
              onToggleFullSummary={handleToggleFullSummary}
              onToggleTask={(task) => toggleTaskMut.mutate(task)}
              onToggleActivity={(id, currentCompleted) =>
                toggleActivityMut.mutate({ id, currentCompleted })
              }
              onNavigate={handleNavigate}
              onSelectReport={(reportId) => {
                setSelectedReportId(reportId);
                setActiveSection("reports");
                setShowFullSummary(false);
                syncRoute("reports", false);
              }}
            />
          )}

          {activeSection === "voice" && (
            <VoiceAssistantView
              session={activeSession}
              customers={customers}
              reports={reports}
              onCreateNewSession={() => createSessionMut.mutate()}
              onOpenCustomerReport={(customerId) => handleOpenCustomerReport(customerId)}
            />
          )}

          {activeSection === "reports" && (
            <CustomerReportsView
              customers={customers}
              selectedReportId={selectedReportId}
              onSelectReport={setSelectedReportId}
            />
          )}

          {activeSection === "tasks" && (
            <TaskManagerView
              customers={customers}
              tasks={tasks}
              plannedActivities={plannedActivities}
              onToggleTask={(task) => toggleTaskMut.mutate(task)}
              onRescheduleTask={(taskId, due_at) => updateTaskMut.mutate({ taskId, due_at })}
              onAddTask={(payload) => addTaskMut.mutate(payload)}
              onDeleteTask={(id) => deleteTaskMut.mutate(id)}
              onAddActivity={(payload) => addActivityMut.mutate(payload)}
              onToggleActivity={(id, currentCompleted) =>
                toggleActivityMut.mutate({ id, currentCompleted })
              }
              onRescheduleActivity={(id, activity_date, activity_time) =>
                rescheduleActivityMut.mutate({ id, activity_date, activity_time })
              }
              onOpenCustomer={handleOpenCustomerReport}
            />
          )}
        </main>
      </div>
    </div>
  );
}

export default App;
