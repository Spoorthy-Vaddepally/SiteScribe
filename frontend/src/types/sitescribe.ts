export type NavSection = "dashboard" | "voice" | "reports" | "tasks";

export type ReportStatus = "Open" | "In Progress" | "Resolved";

export type ReportCategory =
  | "Customer Report"
  | "Pricing Discussion"
  | "Opportunity Update"
  | "Objection Log"
  | "Visit Summary"
  | "Competitor Intel"
  | "Support Escalation";

export type InteractionChannel = "Voice Note" | "Call" | "Meeting" | "Email";

export interface Customer {
  id: number;
  name: string;
  company: string | null;
  contact_name: string | null;
  contact_role: string | null;
  email: string | null;
  phone: string | null;
  segment: string | null;
  status: string;
  reports_count: number;
  open_tasks_count: number;
  created_at: string;
  updated_at: string;
}

export interface Interaction {
  id: number;
  report_id: number;
  session_id: string | null;
  channel: InteractionChannel;
  summary: string;
  original_transcript: string;
  structured_data: Record<string, unknown>;
  report_change: string;
  occurred_at: string;
  created_at: string;
}

export interface CustomerReport {
  id: number;
  customer_id: number;
  customer_name: string;
  contact_name: string | null;
  contact_role: string | null;
  title: string;
  category: ReportCategory;
  status: ReportStatus;
  summary: string;
  structured_data: Record<string, unknown>;
  last_interaction_at: string | null;
  interactions_count: number;
  created_at: string;
  updated_at: string;
}

export interface CustomerReportDetail extends CustomerReport {
  interactions: Interaction[];
}

export type TaskPriority = "Urgent" | "High" | "Medium" | "Low";
export type TaskType = "Follow-up" | "Call" | "Demo" | "Appointment" | "Deadline";
export type TaskStatus = "pending" | "in_progress" | "completed" | "cancelled";

export interface SalesTask {
  id: number;
  customer_id: number | null;
  customer_name: string | null;
  report_id: number | null;
  report_title: string | null;
  title: string;
  description: string;
  task_type: TaskType;
  priority: TaskPriority;
  status: TaskStatus;
  due_at: string | null;
  completed_at: string | null;
  is_overdue: boolean;
  created_at: string;
  updated_at: string;
}

export type ActivityType = "Meeting" | "Call" | "Demo" | "Site Visit" | "Prep" | "Review";

export interface PlannedActivity {
  id: number;
  customer_id: number | null;
  customer_name: string | null;
  report_id: number | null;
  report_title: string | null;
  title: string;
  activity_type: ActivityType;
  activity_date: string;
  activity_time: string | null;
  notes: string;
  is_completed: boolean;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface TranscriptMessage {
  id: string;
  role: "user" | "assistant";
  source: "Voice" | "Text";
  text: string;
  timestamp: string;
  customer_id?: number | null;
  report_id?: number | null;
  interaction_id?: number | null;
}

export interface ReportConversation {
  session_id: string;
  title: string;
  started_at: string;
  updated_at: string;
  message_count: number;
  messages: TranscriptMessage[];
}

export interface ConversationSession {
  id: string;
  title: string;
  active_customer_id: number | null;
  active_report_id: number | null;
  transcript_history: TranscriptMessage[];
  pending_clarification?: { clarification: ClarificationPrompt } | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface UtteranceExtraction {
  intent: string;
  customer_name: string | null;
  company_name: string | null;
  report_category: string | null;
  interaction_summary: string;
  customer_requirements: string[];
  objections: string[];
  competitor_mentions: string[];
  buying_signals: string[];
  commitments: string[];
  follow_up_actions: string[];
  deadlines: string[];
  missing_information: string[];
  confidence: number;
}

export interface ClarificationOption {
  option_id: string;
  label: string;
  subtitle: string;
  kind: string;
  payload: Record<string, unknown>;
}

export interface ClarificationPrompt {
  clarification_id: string;
  reason: string;
  question: string;
  missing_fields: string[];
  options: ClarificationOption[];
}

export interface ReportActionResult {
  action: string;
  report_id: number | null;
  report_title: string | null;
  interaction_id: number | null;
  customer_id: number | null;
  customer_name: string | null;
  task_id: number | null;
  activity_id: number | null;
  details: Record<string, unknown>;
}

export interface UtteranceResult {
  status: "completed" | "needs_clarification" | "cancelled";
  session: ConversationSession;
  user_message: TranscriptMessage;
  assistant_message: TranscriptMessage;
  extraction: UtteranceExtraction;
  clarification: ClarificationPrompt | null;
  action_result: ReportActionResult;
}

export interface DailyFactSignal {
  customer_name: string;
  report_title: string;
  text: string;
  source: string;
}

export interface DailySummaryTaskItem {
  id: number;
  title: string;
  customer_id: number | null;
  customer_name: string | null;
  report_id: number | null;
  priority: TaskPriority;
  task_type: string;
  status: TaskStatus;
  due_at: string | null;
  completed_at: string | null;
  is_overdue: boolean;
}

export interface DailySummaryData {
  date: string;
  metrics: {
    interactions_today: number;
    customers_visited: number;
    reports_created: number;
    reports_updated: number;
    tasks_completed: number;
    pending_followups: number;
    overdue_tasks: number;
    planned_activities_today: number;
  };
  planned_activities_today: Array<{
    id: number;
    title: string;
    activity_type: string;
    customer_name: string | null;
    activity_date: string;
    activity_time: string | null;
    is_completed: boolean;
  }>;
  confirmed_facts: {
    total_customer_interactions: number;
    interactions: Array<{
      id: number;
      report_id: number;
      report_title: string;
      customer_id: number;
      customer_name: string;
      channel: string;
      summary: string;
      original_transcript: string;
      occurred_at: string;
    }>;
    customers_visited: Array<{
      customer_id: number;
      customer_name: string;
      touchpoint_channels: string[];
      interaction_count: number;
    }>;
    reports_created: Array<{
      id: number;
      customer_id: number;
      customer_name: string;
      title: string;
      category: string;
      status: string;
      change_type: string;
      updated_at: string;
    }>;
    reports_updated: Array<{
      id: number;
      customer_id: number;
      customer_name: string;
      title: string;
      category: string;
      status: string;
      change_type: string;
      updated_at: string;
    }>;
    customer_requirements: DailyFactSignal[];
    objections: DailyFactSignal[];
    competitor_mentions: DailyFactSignal[];
    buying_signals: DailyFactSignal[];
    opportunities_identified: Array<{
      report_id: number;
      customer_name: string;
      title: string;
      category: string;
      status: string;
      summary: string;
      structured_data: Record<string, unknown>;
    }>;
    commitments: DailyFactSignal[];
    tasks_completed: DailySummaryTaskItem[];
    tasks_pending: DailySummaryTaskItem[];
    overdue_tasks: DailySummaryTaskItem[];
  };
  recommendations: {
    tomorrows_priorities: Array<{
      rank: number;
      source_type: string;
      source_id: number;
      title: string;
      customer_name: string | null;
      priority: string;
      due_label: string;
      reason: string;
    }>;
    summary_text: string;
    spoken_summary: string;
    disclaimer: string;
  };
}

export interface NotificationItem {
  id: string;
  title: string;
  detail: string;
  timeAgo: string;
  unread: boolean;
  targetSection: NavSection;
}
