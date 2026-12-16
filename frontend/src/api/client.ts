import type {
  ActivityType,
  ConversationSession,
  Customer,
  CustomerReport,
  CustomerReportDetail,
  DailySummaryData,
  Interaction,
  InteractionChannel,
  PlannedActivity,
  ReportCategory,
  ReportConversation,
  ReportStatus,
  SalesTask,
  TaskPriority,
  TaskStatus,
  TaskType,
  TranscriptMessage,
  UtteranceResult,
} from "@/types/sitescribe";

const API_BASE = "/api/v1";

export interface ApiResponse<T> {
  data: T;
  meta?: { total?: number };
}

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<ApiResponse<T>> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });

  const payload = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = payload?.error;
    throw new ApiError(res.status, err?.code ?? "HTTP_ERROR", err?.message ?? res.statusText);
  }
  return payload as ApiResponse<T>;
}

export const api = {
  health: () => request<{ status: string; app_name: string; database: string }>("/health"),

  // Customers
  listCustomers: (q?: string) => {
    const qs = q ? `?q=${encodeURIComponent(q)}` : "";
    return request<Customer[]>(`/customers${qs}`);
  },
  createCustomer: (body: {
    name: string;
    company?: string;
    contact_name?: string;
    contact_role?: string;
    email?: string;
    segment?: string;
    status?: "Active" | "Prospect" | "Churned";
  }) => request<Customer>("/customers", { method: "POST", body: JSON.stringify(body) }),

  // Reports & Interactions
  listReports: (filters?: { q?: string; customer_id?: number; category?: string; status?: string }) => {
    const params = new URLSearchParams();
    if (filters?.q) params.set("q", filters.q);
    if (filters?.customer_id) params.set("customer_id", String(filters.customer_id));
    if (filters?.category && filters.category !== "All") params.set("category", filters.category);
    if (filters?.status && filters.status !== "All") params.set("status", filters.status);
    const qs = params.toString();
    return request<CustomerReport[]>(`/reports${qs ? `?${qs}` : ""}`);
  },
  getReport: (reportId: number) => request<CustomerReportDetail>(`/reports/${reportId}`),
  getReportConversations: (reportId: number) =>
    request<ReportConversation[]>(`/reports/${reportId}/conversations`),
  createReport: (body: {
    customer_id: number;
    title: string;
    category: ReportCategory;
    status?: ReportStatus;
    summary?: string;
  }) => request<CustomerReportDetail>("/reports", { method: "POST", body: JSON.stringify(body) }),
  updateReport: (reportId: number, body: { status?: ReportStatus; summary?: string; title?: string }) =>
    request<CustomerReportDetail>(`/reports/${reportId}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteReport: (reportId: number) =>
    request<{ deleted: boolean; id: number }>(`/reports/${reportId}`, { method: "DELETE" }),
  addInteraction: (
    reportId: number,
    body: {
      session_id?: string | null;
      channel: InteractionChannel;
      summary: string;
      original_transcript: string;
      structured_data?: Record<string, unknown>;
      report_change?: string;
    },
  ) =>
    request<Interaction>(`/reports/${reportId}/interactions`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // Tasks
  listTasks: (filters?: { status?: TaskStatus; overdue_only?: boolean }) => {
    const params = new URLSearchParams();
    if (filters?.status) params.set("status", filters.status);
    if (filters?.overdue_only) params.set("overdue_only", "true");
    const qs = params.toString();
    return request<SalesTask[]>(`/tasks${qs ? `?${qs}` : ""}`);
  },
  createTask: (body: {
    customer_id?: number | null;
    report_id?: number | null;
    title: string;
    description?: string;
    task_type: TaskType;
    priority: TaskPriority;
    due_at?: string | null;
  }) => request<SalesTask>("/tasks", { method: "POST", body: JSON.stringify(body) }),
  updateTaskStatus: (taskId: number, status: TaskStatus) =>
    request<SalesTask>(`/tasks/${taskId}/status`, { method: "PATCH", body: JSON.stringify({ status }) }),
  updateTask: (
    taskId: number,
    body: {
      due_at?: string | null;
      priority?: TaskPriority;
      title?: string;
      status?: TaskStatus;
    },
  ) =>
    request<SalesTask>(`/tasks/${taskId}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteTask: (taskId: number) => request<{ deleted: boolean; id: number }>(`/tasks/${taskId}`, { method: "DELETE" }),

  // Planned Activities
  listPlannedActivities: (filters?: { activity_date?: string; is_completed?: boolean }) => {
    const params = new URLSearchParams();
    if (filters?.activity_date) params.set("activity_date", filters.activity_date);
    if (filters?.is_completed !== undefined) params.set("is_completed", String(filters.is_completed));
    const qs = params.toString();
    return request<PlannedActivity[]>(`/planned-activities${qs ? `?${qs}` : ""}`);
  },
  createPlannedActivity: (body: {
    customer_id?: number | null;
    title: string;
    activity_type: ActivityType;
    activity_date: string;
    activity_time?: string | null;
    notes?: string;
  }) => request<PlannedActivity>("/planned-activities", { method: "POST", body: JSON.stringify(body) }),
  updatePlannedActivity: (
    activityId: number,
    body: { is_completed?: boolean; activity_date?: string; activity_time?: string | null },
  ) =>
    request<PlannedActivity>(`/planned-activities/${activityId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deletePlannedActivity: (activityId: number) =>
    request<{ deleted: boolean; id: number }>(`/planned-activities/${activityId}`, { method: "DELETE" }),

  // Conversation Sessions
  listSessions: () => request<ConversationSession[]>("/sessions"),
  createSession: (body: { title?: string; transcript_history?: TranscriptMessage[] }) =>
    request<ConversationSession>("/sessions", { method: "POST", body: JSON.stringify(body) }),
  updateSession: (sessionId: string, body: { transcript_history: TranscriptMessage[] }) =>
    request<ConversationSession>(`/sessions/${sessionId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  submitUtterance: (
    sessionId: string,
    body: {
      transcript: string;
      source: "voice" | "text";
      occurred_at?: string;
      idempotency_key?: string;
      selected_option_id?: string;
    },
  ) =>
    request<UtteranceResult>(`/sessions/${sessionId}/utterances`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // Daily Summary
  getDailySummary: (targetDate?: string) => {
    const qs = targetDate ? `?target_date=${encodeURIComponent(targetDate)}` : "";
    return request<DailySummaryData>(`/daily-summary${qs}`);
  },
};
