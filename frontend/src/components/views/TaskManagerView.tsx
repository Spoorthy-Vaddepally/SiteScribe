import { useMemo, useState } from "react";
import { Calendar, CheckCircle2, Circle, Clock, Plus, Trash2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { TabsList, TabsTrigger } from "@/components/ui/tabs";
import type {
  ActivityType,
  Customer,
  PlannedActivity,
  SalesTask,
  TaskPriority,
  TaskType,
} from "@/types/sitescribe";

interface TaskManagerViewProps {
  customers: Customer[];
  tasks: SalesTask[];
  plannedActivities: PlannedActivity[];
  onToggleTask: (task: SalesTask) => void;
  onRescheduleTask: (taskId: number, dueAt: string | null) => void;
  onAddTask: (payload: {
    customer_id?: number | null;
    title: string;
    task_type: TaskType;
    priority: TaskPriority;
    due_at?: string | null;
  }) => void;
  onDeleteTask: (taskId: number) => void;
  onAddActivity: (payload: {
    customer_id?: number | null;
    title: string;
    activity_type: ActivityType;
    activity_date: string;
    activity_time?: string | null;
  }) => void;
  onToggleActivity: (activityId: number, currentCompleted: boolean) => void;
  onRescheduleActivity: (
    activityId: number,
    activityDate: string,
    activityTime?: string | null,
  ) => void;
  onOpenCustomer: (customerId: number) => void;
}

type TaskFilter = "open" | "completed" | "all";
type ComposerMode = "none" | "task" | "activity";

function formatDue(iso?: string | null): string {
  if (!iso) return "No due date";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      });
}

function toDatetimeLocalValue(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function getTaskStatusInfo(task: SalesTask): {
  label: "Pending" | "Completed" | "Overdue";
  variant: "default" | "success" | "danger";
} {
  if (task.status === "completed") return { label: "Completed", variant: "success" };
  if (task.is_overdue) return { label: "Overdue", variant: "danger" };
  return { label: "Pending", variant: "default" };
}

export function TaskManagerView({
  customers,
  tasks,
  plannedActivities,
  onToggleTask,
  onRescheduleTask,
  onAddTask,
  onDeleteTask,
  onAddActivity,
  onToggleActivity,
  onRescheduleActivity,
  onOpenCustomer,
}: TaskManagerViewProps) {
  const [filter, setFilter] = useState<TaskFilter>("open");
  const [composer, setComposer] = useState<ComposerMode>("none");

  const [title, setTitle] = useState("");
  const [customerId, setCustomerId] = useState<number | "">("");
  const [taskType, setTaskType] = useState<TaskType>("Follow-up");
  const [priority, setPriority] = useState<TaskPriority>("Medium");
  const [dueLocal, setDueLocal] = useState("");

  const [actTitle, setActTitle] = useState("");
  const [actCustomerId, setActCustomerId] = useState<number | "">("");
  const [actType, setActType] = useState<ActivityType>("Meeting");
  const [actDate, setActDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [actTime, setActTime] = useState("15:00");

  const [rescheduleTaskId, setRescheduleTaskId] = useState<number | null>(null);
  const [rescheduleDueValue, setRescheduleDueValue] = useState("");

  const [rescheduleActId, setRescheduleActId] = useState<number | null>(null);
  const [rescheduleActDate, setRescheduleActDate] = useState("");
  const [rescheduleActTime, setRescheduleActTime] = useState("");

  const counts = useMemo(
    () => ({
      open: tasks.filter((t) => t.status === "pending" || t.status === "in_progress").length,
      completed: tasks.filter((t) => t.status === "completed").length,
      all: tasks.length,
    }),
    [tasks],
  );

  const visibleTasks = useMemo(() => {
    switch (filter) {
      case "open":
        return tasks.filter((t) => t.status === "pending" || t.status === "in_progress");
      case "completed":
        return tasks.filter((t) => t.status === "completed");
      default:
        return tasks;
    }
  }, [tasks, filter]);

  const handleTaskSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;
    onAddTask({
      customer_id: customerId ? Number(customerId) : null,
      title: title.trim(),
      task_type: taskType,
      priority,
      due_at: dueLocal ? new Date(dueLocal).toISOString() : null,
    });
    setTitle("");
    setDueLocal("");
    setComposer("none");
  };

  const handleActivitySubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!actTitle.trim() || !actDate) return;
    onAddActivity({
      customer_id: actCustomerId ? Number(actCustomerId) : null,
      title: actTitle.trim(),
      activity_type: actType,
      activity_date: actDate,
      activity_time: actTime ? `${actTime}:00` : null,
    });
    setActTitle("");
    setComposer("none");
  };

  return (
    <div className="space-y-6">
      {/* Follow-up Tasks Section */}
      <Card>
        <CardHeader className="flex flex-col justify-between gap-3 border-b border-slate-100 pb-3 sm:flex-row sm:items-center">
          <div className="flex flex-wrap items-center gap-3">
            <CardTitle className="text-sm">Follow-up Tasks</CardTitle>
            <TabsList>
              <TabsTrigger active={filter === "open"} onClick={() => setFilter("open")}>
                Pending ({counts.open})
              </TabsTrigger>
              <TabsTrigger active={filter === "completed"} onClick={() => setFilter("completed")}>
                Completed ({counts.completed})
              </TabsTrigger>
              <TabsTrigger active={filter === "all"} onClick={() => setFilter("all")}>
                All ({counts.all})
              </TabsTrigger>
            </TabsList>
          </div>

          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant={composer === "task" ? "default" : "outline"}
              onClick={() => setComposer((m) => (m === "task" ? "none" : "task"))}
            >
              <Plus className="h-3.5 w-3.5" />
              Add Task
            </Button>
            <Button
              size="sm"
              variant={composer === "activity" ? "default" : "outline"}
              onClick={() => setComposer((m) => (m === "activity" ? "none" : "activity"))}
            >
              <Calendar className="h-3.5 w-3.5" />
              Schedule Appointment
            </Button>
          </div>
        </CardHeader>

        {composer === "task" && (
          <div className="border-b border-slate-100 bg-slate-50/70 p-4">
            <form onSubmit={handleTaskSubmit} className="grid grid-cols-1 gap-2.5 sm:grid-cols-12">
              <Input
                className="bg-white sm:col-span-4"
                placeholder="Task title (e.g. Send revised quotation)"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                required
              />
              <Select
                className="bg-white text-xs sm:col-span-2"
                value={customerId}
                onChange={(e) => setCustomerId(e.target.value ? Number(e.target.value) : "")}
              >
                <option value="">General</option>
                {customers.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
              <Select
                className="bg-white text-xs sm:col-span-2"
                value={taskType}
                onChange={(e) => setTaskType(e.target.value as TaskType)}
              >
                <option value="Follow-up">Follow-up</option>
                <option value="Call">Call</option>
                <option value="Demo">Demo</option>
                <option value="Deadline">Deadline</option>
              </Select>
              <Select
                className="bg-white text-xs sm:col-span-2"
                value={priority}
                onChange={(e) => setPriority(e.target.value as TaskPriority)}
              >
                <option value="Urgent">Urgent</option>
                <option value="High">High</option>
                <option value="Medium">Medium</option>
                <option value="Low">Low</option>
              </Select>
              <Input
                type="datetime-local"
                className="bg-white text-xs sm:col-span-2"
                value={dueLocal}
                onChange={(e) => setDueLocal(e.target.value)}
              />
              <div className="flex justify-end gap-2 sm:col-span-12">
                <Button type="button" size="sm" variant="ghost" onClick={() => setComposer("none")}>
                  Cancel
                </Button>
                <Button type="submit" size="sm">
                  Save Task
                </Button>
              </div>
            </form>
          </div>
        )}

        {composer === "activity" && (
          <div className="border-b border-slate-100 bg-slate-50/70 p-4">
            <form
              onSubmit={handleActivitySubmit}
              className="grid grid-cols-1 gap-2.5 sm:grid-cols-12"
            >
              <Input
                className="bg-white sm:col-span-4"
                placeholder="Appointment title (e.g. Technical sync)"
                value={actTitle}
                onChange={(e) => setActTitle(e.target.value)}
                required
              />
              <Select
                className="bg-white text-xs sm:col-span-2"
                value={actCustomerId}
                onChange={(e) => setActCustomerId(e.target.value ? Number(e.target.value) : "")}
              >
                <option value="">General</option>
                {customers.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </Select>
              <Select
                className="bg-white text-xs sm:col-span-2"
                value={actType}
                onChange={(e) => setActType(e.target.value as ActivityType)}
              >
                <option value="Meeting">Meeting</option>
                <option value="Call">Call</option>
                <option value="Demo">Demo</option>
                <option value="Site Visit">Site Visit</option>
                <option value="Review">Review</option>
              </Select>
              <Input
                type="date"
                className="bg-white text-xs sm:col-span-2"
                value={actDate}
                onChange={(e) => setActDate(e.target.value)}
                required
              />
              <Input
                type="time"
                className="bg-white text-xs sm:col-span-2"
                value={actTime}
                onChange={(e) => setActTime(e.target.value)}
              />
              <div className="flex justify-end gap-2 sm:col-span-12">
                <Button type="button" size="sm" variant="ghost" onClick={() => setComposer("none")}>
                  Cancel
                </Button>
                <Button type="submit" size="sm">
                  Save Appointment
                </Button>
              </div>
            </form>
          </div>
        )}

        <CardContent className="p-0">
          {visibleTasks.length === 0 ? (
            <div className="p-10 text-center text-xs text-slate-400">
              No tasks in this view.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-100 bg-slate-50/70 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  <tr>
                    <th className="px-5 py-2.5">Task</th>
                    <th className="px-4 py-2.5">Customer</th>
                    <th className="px-4 py-2.5">Due Date</th>
                    <th className="px-4 py-2.5">Status</th>
                    <th className="px-5 py-2.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {visibleTasks.map((task) => {
                    const isDone = task.status === "completed";
                    const statusInfo = getTaskStatusInfo(task);
                    const isRescheduling = rescheduleTaskId === task.id;

                    return (
                      <tr key={task.id} className="hover:bg-slate-50/60">
                        <td className="px-5 py-3">
                          <div className="flex items-center gap-3">
                            <button
                              type="button"
                              onClick={() => onToggleTask(task)}
                              className="shrink-0 text-slate-400 hover:text-blue-600 cursor-pointer"
                              aria-label={isDone ? `Reopen ${task.title}` : `Complete ${task.title}`}
                            >
                              {isDone ? (
                                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                              ) : (
                                <Circle className="h-4 w-4" />
                              )}
                            </button>
                            <span
                              className={`font-medium ${
                                isDone ? "text-slate-400 line-through" : "text-slate-900"
                              }`}
                            >
                              {task.title}
                            </span>
                          </div>
                        </td>

                        <td className="px-4 py-3 text-xs">
                          {task.customer_id && task.customer_name ? (
                            <button
                              type="button"
                              onClick={() => onOpenCustomer(task.customer_id!)}
                              className="font-medium text-blue-700 hover:underline cursor-pointer"
                            >
                              {task.customer_name}
                            </button>
                          ) : (
                            <span className="text-slate-400">—</span>
                          )}
                        </td>

                        <td className="px-4 py-3 text-xs text-slate-600">
                          {isRescheduling ? (
                            <div className="flex items-center gap-1.5">
                              <Input
                                type="datetime-local"
                                value={rescheduleDueValue}
                                onChange={(e) => setRescheduleDueValue(e.target.value)}
                                className="h-7 w-44 text-xs"
                                aria-label="New due date"
                              />
                              <Button
                                size="sm"
                                className="h-7 px-2 text-xs"
                                onClick={() => {
                                  onRescheduleTask(
                                    task.id,
                                    rescheduleDueValue
                                      ? new Date(rescheduleDueValue).toISOString()
                                      : null,
                                  );
                                  setRescheduleTaskId(null);
                                }}
                              >
                                Save
                              </Button>
                              <Button
                                size="sm"
                                variant="ghost"
                                className="h-7 px-2 text-xs"
                                onClick={() => setRescheduleTaskId(null)}
                              >
                                Cancel
                              </Button>
                            </div>
                          ) : (
                            <span className={task.is_overdue ? "font-medium text-rose-600" : ""}>
                              {formatDue(task.due_at)}
                            </span>
                          )}
                        </td>

                        <td className="px-4 py-3">
                          <Badge variant={statusInfo.variant}>{statusInfo.label}</Badge>
                        </td>

                        <td className="px-5 py-3 text-right">
                          <div className="inline-flex items-center gap-1">
                            {!isDone && !isRescheduling && (
                              <Button
                                size="sm"
                                variant="ghost"
                                className="h-7 px-2 text-xs text-slate-600 hover:text-blue-700"
                                onClick={() => {
                                  setRescheduleTaskId(task.id);
                                  setRescheduleDueValue(toDatetimeLocalValue(task.due_at));
                                }}
                              >
                                <Clock className="h-3.5 w-3.5" />
                                Reschedule
                              </Button>
                            )}
                            <Button
                              size="icon"
                              variant="ghost"
                              onClick={() => onDeleteTask(task.id)}
                              title="Delete task"
                              aria-label={`Delete ${task.title}`}
                              className="h-7 w-7 text-slate-400 hover:text-rose-600"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </Button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Scheduled Appointments & Planned Activities (kept clearly distinct from Tasks) */}
      <Card>
        <CardHeader className="border-b border-slate-100 pb-3">
          <CardTitle className="flex items-center gap-2 text-sm">
            <Calendar className="h-4 w-4 text-blue-600" />
            Scheduled Appointments ({plannedActivities.length})
          </CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          {plannedActivities.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-400">
              No scheduled appointments recorded.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-100 bg-slate-50/70 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  <tr>
                    <th className="px-5 py-2.5">Appointment</th>
                    <th className="px-4 py-2.5">Customer</th>
                    <th className="px-4 py-2.5">Date &amp; Time</th>
                    <th className="px-4 py-2.5">Status</th>
                    <th className="px-5 py-2.5 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {plannedActivities.map((act) => {
                    const isRescheduling = rescheduleActId === act.id;
                    return (
                      <tr key={act.id} className="hover:bg-slate-50/60">
                        <td className="px-5 py-3">
                          <div className="flex items-center gap-3">
                            <button
                              type="button"
                              onClick={() => onToggleActivity(act.id, act.is_completed)}
                              className="shrink-0 text-slate-400 hover:text-blue-600 cursor-pointer"
                              aria-label={`Toggle ${act.title}`}
                            >
                              {act.is_completed ? (
                                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                              ) : (
                                <Circle className="h-4 w-4" />
                              )}
                            </button>
                            <div>
                              <p
                                className={`font-medium ${
                                  act.is_completed
                                    ? "text-slate-400 line-through"
                                    : "text-slate-900"
                                }`}
                              >
                                {act.title}
                              </p>
                              <p className="text-[11px] text-slate-500">{act.activity_type}</p>
                            </div>
                          </div>
                        </td>

                        <td className="px-4 py-3 text-xs">
                          {act.customer_id && act.customer_name ? (
                            <button
                              type="button"
                              onClick={() => onOpenCustomer(act.customer_id!)}
                              className="font-medium text-blue-700 hover:underline cursor-pointer"
                            >
                              {act.customer_name}
                            </button>
                          ) : (
                            <span className="text-slate-400">—</span>
                          )}
                        </td>

                        <td className="px-4 py-3 text-xs text-slate-600 tabular-nums">
                          {isRescheduling ? (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <Input
                                type="date"
                                value={rescheduleActDate}
                                onChange={(e) => setRescheduleActDate(e.target.value)}
                                className="h-7 w-36 text-xs"
                              />
                              <Input
                                type="time"
                                value={rescheduleActTime}
                                onChange={(e) => setRescheduleActTime(e.target.value)}
                                className="h-7 w-24 text-xs"
                              />
                              <Button
                                size="sm"
                                className="h-7 px-2 text-xs"
                                onClick={() => {
                                  if (rescheduleActDate) {
                                    onRescheduleActivity(
                                      act.id,
                                      rescheduleActDate,
                                      rescheduleActTime ? `${rescheduleActTime}:00` : null,
                                    );
                                  }
                                  setRescheduleActId(null);
                                }}
                              >
                                Save
                              </Button>
                              <Button
                                size="sm"
                                variant="ghost"
                                className="h-7 px-2 text-xs"
                                onClick={() => setRescheduleActId(null)}
                              >
                                Cancel
                              </Button>
                            </div>
                          ) : (
                            <span>
                              {act.activity_date}
                              {act.activity_time ? ` · ${act.activity_time.slice(0, 5)}` : ""}
                            </span>
                          )}
                        </td>

                        <td className="px-4 py-3">
                          <Badge variant={act.is_completed ? "success" : "secondary"}>
                            {act.is_completed ? "Completed" : "Scheduled"}
                          </Badge>
                        </td>

                        <td className="px-5 py-3 text-right">
                          {!act.is_completed && !isRescheduling && (
                            <Button
                              size="sm"
                              variant="ghost"
                              className="h-7 px-2 text-xs text-slate-600 hover:text-blue-700"
                              onClick={() => {
                                setRescheduleActId(act.id);
                                setRescheduleActDate(act.activity_date);
                                setRescheduleActTime(
                                  act.activity_time ? act.activity_time.slice(0, 5) : "",
                                );
                              }}
                            >
                              <Clock className="h-3.5 w-3.5" />
                              Reschedule
                            </Button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
