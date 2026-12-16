import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bot,
  Building2,
  History,
  MessageSquarePlus,
  Plus,
  Search,
  Trash2,
  User,
  X,
} from "lucide-react";
import { api } from "@/api/client";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Select, Textarea } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import type {
  Customer,
  Interaction,
  InteractionChannel,
  ReportStatus,
} from "@/types/sitescribe";

interface CustomerReportsViewProps {
  customers: Customer[];
  selectedReportId: number | null;
  onSelectReport: (reportId: number) => void;
}

const STATUS_BADGE: Record<ReportStatus, "default" | "warning" | "success"> = {
  Open: "default",
  "In Progress": "warning",
  Resolved: "success",
};

function formatDate(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? iso
    : d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function asStringArray(val: unknown): string[] {
  if (!val) return [];
  if (Array.isArray(val)) return val.map((v) => String(v).trim()).filter(Boolean);
  const s = String(val).trim();
  return s ? [s] : [];
}

function dedupeStrings(items: string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const item of items) {
    const clean = item.trim();
    if (!clean) continue;
    const key = clean.toLowerCase();
    if (!seen.has(key)) {
      seen.add(key);
      out.push(clean);
    }
  }
  return out;
}

function buildKeyInfoSections(sd: Record<string, unknown>): Array<{ label: string; items: string[] }> {
  const timelineRaw = [
    ...asStringArray(sd.deadlines),
    ...asStringArray(sd.buying_signals_timeline).filter((x) =>
      x.toLowerCase().startsWith("timeline:"),
    ),
  ].map((x) => x.replace(/^timeline:\s*/i, "").trim());

  const signalsRaw = [
    ...asStringArray(sd.buying_signals),
    ...asStringArray(sd.buying_signals_timeline).filter(
      (x) => !x.toLowerCase().startsWith("timeline:"),
    ),
  ];

  const sections: Array<{ label: string; items: string[] }> = [
    { label: "Business Requirements", items: dedupeStrings(asStringArray(sd.business_requirements)) },
    { label: "Current Problems", items: dedupeStrings(asStringArray(sd.current_problems)) },
    { label: "Product Interests", items: dedupeStrings(asStringArray(sd.product_interests)) },
    {
      label: "Integration Requirements",
      items: dedupeStrings(asStringArray(sd.integration_requirements)),
    },
    { label: "Budget & Pricing", items: dedupeStrings(asStringArray(sd.budget_pricing)) },
    { label: "Competitors", items: dedupeStrings(asStringArray(sd.competitors)) },
    { label: "Objections", items: dedupeStrings(asStringArray(sd.objections)) },
    { label: "Buying Signals", items: dedupeStrings(signalsRaw) },
    { label: "Decision Timeline", items: dedupeStrings(timelineRaw) },
    {
      label: "Commitments & Next Steps",
      items: dedupeStrings(asStringArray(sd.commitments_next_steps)),
    },
  ];
  return sections.filter((s) => s.items.length > 0);
}

function extractInteractionHighlights(inter: Interaction): {
  details: string[];
  commitments: string[];
} {
  const sd = inter.structured_data ?? {};
  const details = dedupeStrings([
    ...asStringArray(sd.customer_requirements),
    ...asStringArray(sd.buying_signals),
    ...asStringArray(sd.objections),
    ...asStringArray(sd.competitor_mentions),
    ...asStringArray(sd.deadlines).map((d) => `Timeline: ${d}`),
  ]);
  const commitments = dedupeStrings([
    ...asStringArray(sd.commitments),
    ...asStringArray(sd.follow_up_actions),
  ]);
  return { details, commitments };
}

export function CustomerReportsView({
  customers,
  selectedReportId,
  onSelectReport,
}: CustomerReportsViewProps) {
  const qc = useQueryClient();
  const [search, setSearch] = useState("");
  const [showNewReport, setShowNewReport] = useState(false);
  const [showAddInteraction, setShowAddInteraction] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [historyModal, setHistoryModal] = useState<{
    reportId: number;
    customerName: string;
    preferredSessionId?: string | null;
    highlightInteractionId?: number | null;
  } | null>(null);
  const [selectedSessionIdx, setSelectedSessionIdx] = useState(0);

  const [newCustomerId, setNewCustomerId] = useState<number | "">("");
  const [newSummary, setNewSummary] = useState("");

  const [interChannel, setInterChannel] = useState<InteractionChannel>("Voice Note");
  const [interTranscript, setInterTranscript] = useState("");
  const [interSummary, setInterSummary] = useState("");

  const reportsQuery = useQuery({
    queryKey: ["reports", search],
    queryFn: () =>
      api.listReports({
        q: search.trim() || undefined,
      }),
  });

  const reports = reportsQuery.data?.data ?? [];
  const resolvedId =
    selectedReportId && reports.some((r) => r.id === selectedReportId)
      ? selectedReportId
      : (reports[0]?.id ?? null);

  const detailQuery = useQuery({
    queryKey: ["report-detail", resolvedId],
    queryFn: () => api.getReport(resolvedId!),
    enabled: resolvedId !== null,
  });

  const conversationsQuery = useQuery({
    queryKey: ["report-conversations", historyModal?.reportId ?? null],
    queryFn: () => api.getReportConversations(historyModal!.reportId),
    enabled: historyModal !== null,
  });

  const createReportMut = useMutation({
    mutationFn: api.createReport,
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["reports"] });
      qc.invalidateQueries({ queryKey: ["reports-all"] });
      qc.invalidateQueries({ queryKey: ["daily-summary"] });
      onSelectReport(res.data.id);
      setNewSummary("");
      setShowNewReport(false);
    },
  });

  const updateStatusMut = useMutation({
    mutationFn: ({ id, status }: { id: number; status: ReportStatus }) =>
      api.updateReport(id, { status }),
    onSuccess: (_, vars) => {
      qc.invalidateQueries({ queryKey: ["reports"] });
      qc.invalidateQueries({ queryKey: ["report-detail", vars.id] });
      qc.invalidateQueries({ queryKey: ["daily-summary"] });
    },
  });

  const deleteReportMut = useMutation({
    mutationFn: (id: number) => api.deleteReport(id),
    onSuccess: () => {
      setConfirmDeleteId(null);
      qc.invalidateQueries({ queryKey: ["reports"] });
      qc.invalidateQueries({ queryKey: ["reports-all"] });
      qc.invalidateQueries({ queryKey: ["daily-summary"] });
      qc.invalidateQueries({ queryKey: ["tasks"] });
      qc.invalidateQueries({ queryKey: ["planned-activities"] });
    },
  });

  const addInteractionMut = useMutation({
    mutationFn: ({
      reportId,
      transcript,
      summary,
      channel,
    }: {
      reportId: number;
      transcript: string;
      summary: string;
      channel: InteractionChannel;
    }) =>
      api.addInteraction(reportId, {
        channel,
        summary: summary.trim() || transcript.trim().slice(0, 140),
        original_transcript: transcript.trim(),
      }),
    onSuccess: (_, vars) => {
      qc.invalidateQueries({ queryKey: ["reports"] });
      qc.invalidateQueries({ queryKey: ["report-detail", vars.reportId] });
      qc.invalidateQueries({ queryKey: ["report-conversations", vars.reportId] });
      qc.invalidateQueries({ queryKey: ["daily-summary"] });
      setInterTranscript("");
      setInterSummary("");
      setShowAddInteraction(false);
    },
  });

  const openHistoryModal = (
    reportId: number,
    customerName: string,
    preferredSessionId?: string | null,
    highlightInteractionId?: number | null,
  ) => {
    setSelectedSessionIdx(0);
    setHistoryModal({
      reportId,
      customerName,
      preferredSessionId,
      highlightInteractionId,
    });
  };

  const activeReport = detailQuery.data?.data ?? null;
  const activeDetails = activeReport?.structured_data ?? {};
  const companyInfoItems = dedupeStrings(asStringArray(activeDetails.company_information));
  const keyInfoSections = buildKeyInfoSections(activeDetails);

  const conversations = conversationsQuery.data?.data ?? [];
  const preferredIdx = historyModal?.preferredSessionId
    ? conversations.findIndex((c) => c.session_id === historyModal.preferredSessionId)
    : -1;
  const effectiveIdx =
    selectedSessionIdx === 0 && preferredIdx >= 0 ? preferredIdx : selectedSessionIdx;
  const activeConversation = conversations[effectiveIdx] ?? conversations[0] ?? null;

  return (
    <>
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left: Simple Searchable Customer List */}
        <Card className="lg:col-span-5">
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
            <CardTitle className="text-sm">Customers ({reports.length})</CardTitle>
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                if (!newCustomerId && customers[0]) setNewCustomerId(customers[0].id);
                setShowNewReport((v) => !v);
              }}
            >
              <Plus className="h-3.5 w-3.5" />
              New
            </Button>
          </CardHeader>

          <CardContent className="space-y-3">
            {showNewReport && (
              <form
                className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3"
                onSubmit={(e) => {
                  e.preventDefault();
                  const cid = Number(newCustomerId || customers[0]?.id);
                  const cust = customers.find((c) => c.id === cid);
                  if (!cid || !cust) return;
                  createReportMut.mutate({
                    customer_id: cid,
                    title: cust.name,
                    category: "Customer Report",
                    summary: newSummary.trim(),
                  });
                }}
              >
                <Select
                  value={newCustomerId}
                  onChange={(e) => setNewCustomerId(Number(e.target.value))}
                  className="w-full text-xs"
                >
                  {customers.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </Select>
                <Textarea
                  placeholder="Customer report summary..."
                  value={newSummary}
                  onChange={(e) => setNewSummary(e.target.value)}
                />
                <div className="flex justify-end gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() => setShowNewReport(false)}
                  >
                    Cancel
                  </Button>
                  <Button type="submit" size="sm" disabled={createReportMut.isPending}>
                    Save
                  </Button>
                </div>
              </form>
            )}

            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search customers..."
                className="pl-9"
              />
            </div>

            <div className="space-y-2 pt-1">
              {reportsQuery.isLoading ? (
                <p className="p-6 text-center text-xs text-slate-400">Loading customers...</p>
              ) : reports.length === 0 ? (
                <p className="py-8 text-center text-xs text-slate-400">
                  No customer reports recorded yet.
                </p>
              ) : (
                reports.map((rep) => {
                  const isSelected = resolvedId === rep.id;
                  return (
                    <div
                      key={rep.id}
                      role="button"
                      tabIndex={0}
                      onClick={() => {
                        setConfirmDeleteId(null);
                        onSelectReport(rep.id);
                      }}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          setConfirmDeleteId(null);
                          onSelectReport(rep.id);
                        }
                      }}
                      className={cn(
                        "w-full rounded-lg border p-3.5 text-left transition-colors cursor-pointer",
                        isSelected
                          ? "border-blue-300 bg-blue-50/70"
                          : "border-slate-200 bg-white hover:bg-slate-50",
                      )}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <h4 className="truncate text-sm font-semibold text-slate-900">
                          {rep.customer_name}
                        </h4>
                        <Badge variant={STATUS_BADGE[rep.status]}>{rep.status}</Badge>
                      </div>

                      <p className="mt-1.5 line-clamp-2 text-xs leading-relaxed text-slate-600">
                        {rep.summary || "No summary recorded yet."}
                      </p>

                      <div className="mt-2.5 flex items-center justify-between gap-2">
                        <span className="text-[11px] text-slate-400">
                          Updated {formatDate(rep.updated_at)}
                        </span>
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          className="h-7 px-2 text-xs text-blue-700 hover:bg-blue-100/70"
                          onClick={(e) => {
                            e.stopPropagation();
                            openHistoryModal(rep.id, rep.customer_name);
                          }}
                        >
                          <History className="h-3.5 w-3.5" />
                          History
                        </Button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </CardContent>
        </Card>

        {/* Right: Consolidated Customer Overview, Summary, Key Info & Timeline */}
        <div className="lg:col-span-7">
          {activeReport ? (
            <Card>
              {/* Customer Overview Header */}
              <CardHeader className="border-b border-slate-100 pb-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                      <Building2 className="h-3.5 w-3.5 text-blue-600" />
                      <span>
                        Last interaction:{" "}
                        {formatDate(activeReport.last_interaction_at ?? activeReport.updated_at)}
                      </span>
                      {activeReport.contact_name && (
                        <span>
                          · {activeReport.contact_name}
                          {activeReport.contact_role ? ` (${activeReport.contact_role})` : ""}
                        </span>
                      )}
                    </div>
                    <h2 className="mt-1 text-lg font-bold text-slate-900">
                      {activeReport.customer_name}
                    </h2>
                    {companyInfoItems.length > 0 && (
                      <p className="mt-1 text-xs text-slate-600">
                        {companyInfoItems.join(" · ")}
                      </p>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <Select
                      value={activeReport.status}
                      onChange={(e) =>
                        updateStatusMut.mutate({
                          id: activeReport.id,
                          status: e.target.value as ReportStatus,
                        })
                      }
                      className="h-8 text-xs"
                      aria-label="Report status"
                    >
                      <option value="Open">Open</option>
                      <option value="In Progress">In Progress</option>
                      <option value="Resolved">Resolved</option>
                    </Select>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => openHistoryModal(activeReport.id, activeReport.customer_name)}
                    >
                      <History className="h-3.5 w-3.5" />
                      History
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => setShowAddInteraction((v) => !v)}
                    >
                      <MessageSquarePlus className="h-3.5 w-3.5" />
                      Add Note
                    </Button>
                    {confirmDeleteId === activeReport.id ? (
                      <div className="flex items-center gap-1">
                        <Button
                          size="sm"
                          variant="destructive"
                          disabled={deleteReportMut.isPending}
                          onClick={() => deleteReportMut.mutate(activeReport.id)}
                        >
                          Confirm Delete
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => setConfirmDeleteId(null)}>
                          Cancel
                        </Button>
                      </div>
                    ) : (
                      <Button
                        size="icon"
                        variant="ghost"
                        className="h-8 w-8 text-slate-400 hover:text-rose-600"
                        title="Delete this report"
                        aria-label="Delete report"
                        onClick={() => setConfirmDeleteId(activeReport.id)}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    )}
                  </div>
                </div>
              </CardHeader>

              <CardContent className="space-y-6 pt-5">
                {showAddInteraction && (
                  <form
                    className="space-y-2.5 rounded-lg border border-slate-200 bg-slate-50 p-3.5"
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (!interTranscript.trim()) return;
                      addInteractionMut.mutate({
                        reportId: activeReport.id,
                        transcript: interTranscript,
                        summary: interSummary,
                        channel: interChannel,
                      });
                    }}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-slate-800">Log Interaction</span>
                      <Select
                        value={interChannel}
                        onChange={(e) => setInterChannel(e.target.value as InteractionChannel)}
                        className="h-7 text-xs"
                      >
                        <option value="Voice Note">Voice Note</option>
                        <option value="Call">Call</option>
                        <option value="Meeting">Meeting</option>
                        <option value="Email">Email</option>
                      </Select>
                    </div>
                    <Input
                      placeholder="Brief summary (optional)"
                      value={interSummary}
                      onChange={(e) => setInterSummary(e.target.value)}
                    />
                    <Textarea
                      placeholder="Interaction transcript or note..."
                      value={interTranscript}
                      onChange={(e) => setInterTranscript(e.target.value)}
                      required
                    />
                    <div className="flex justify-end gap-2">
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        onClick={() => setShowAddInteraction(false)}
                      >
                        Cancel
                      </Button>
                      <Button type="submit" size="sm" disabled={addInteractionMut.isPending}>
                        Save
                      </Button>
                    </div>
                  </form>
                )}

                {/* Overall Summary */}
                <div>
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Overall Summary
                  </h3>
                  <p className="mt-1.5 text-sm leading-relaxed text-slate-700">
                    {activeReport.summary || "No summary recorded yet."}
                  </p>
                </div>

                {/* Key Information (strictly sections with real data) */}
                {keyInfoSections.length > 0 && (
                  <div className="border-t border-slate-100 pt-5">
                    <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Key Information
                    </h3>
                    <div className="grid grid-cols-1 gap-x-6 gap-y-4 sm:grid-cols-2">
                      {keyInfoSections.map((section) => (
                        <div key={section.label}>
                          <p className="text-xs font-semibold text-slate-900">{section.label}</p>
                          <ul className="mt-1 space-y-1 text-xs text-slate-600">
                            {section.items.map((item, idx) => (
                              <li key={`${section.label}-${idx}`} className="flex gap-1.5">
                                <span className="text-blue-500">•</span>
                                <span>{item}</span>
                              </li>
                            ))}
                          </ul>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Chronological Interaction History */}
                <div className="border-t border-slate-100 pt-5">
                  <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Interaction History ({activeReport.interactions.length})
                  </h3>

                  {activeReport.interactions.length === 0 ? (
                    <p className="py-6 text-center text-xs text-slate-400">
                      No interactions logged yet.
                    </p>
                  ) : (
                    <div className="space-y-3 border-l-2 border-slate-200 pl-4">
                      {activeReport.interactions.map((inter) => {
                        const { details, commitments } = extractInteractionHighlights(inter);
                        return (
                          <div
                            key={inter.id}
                            className="relative rounded-lg border border-slate-200 bg-white p-3.5"
                          >
                            <span
                              className="absolute -left-[21px] top-4 h-2.5 w-2.5 rounded-full border-2 border-blue-600 bg-white"
                              aria-hidden="true"
                            />
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex items-center gap-2">
                                <span className="text-xs font-semibold text-slate-900">
                                  {formatDate(inter.occurred_at)}
                                </span>
                                <Badge variant="secondary">{inter.channel}</Badge>
                              </div>
                              <Button
                                type="button"
                                size="sm"
                                variant="ghost"
                                className="h-7 px-2 text-xs text-blue-700 hover:bg-blue-50"
                                onClick={() =>
                                  openHistoryModal(
                                    activeReport.id,
                                    activeReport.customer_name,
                                    inter.session_id,
                                    inter.id,
                                  )
                                }
                              >
                                <History className="h-3.5 w-3.5" />
                                History
                              </Button>
                            </div>

                            <p className="mt-1.5 text-xs leading-relaxed text-slate-800">
                              {inter.summary}
                            </p>

                            {details.length > 0 && (
                              <p className="mt-2 text-xs text-slate-600">
                                <span className="font-medium text-slate-700">Details: </span>
                                {details.join(" · ")}
                              </p>
                            )}

                            {commitments.length > 0 && (
                              <p className="mt-1 text-xs text-blue-700">
                                <span className="font-medium">Commitments / Next steps: </span>
                                {commitments.join(" · ")}
                              </p>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </CardContent>
            </Card>
          ) : (
            <Card className="p-12 text-center text-sm text-slate-400">
              Select a customer to view their consolidated report.
            </Card>
          )}
        </div>
      </div>

      {/* Conversation History Modal */}
      {historyModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div
            className="fixed inset-0 bg-slate-900/40 backdrop-blur-[1px]"
            onClick={() => setHistoryModal(null)}
            aria-hidden="true"
          />
          <div
            role="dialog"
            aria-modal="true"
            aria-label={`${historyModal.customerName} Conversation History`}
            className="relative z-10 flex max-h-[85vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl"
          >
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  {historyModal.customerName} — Conversation History
                </h3>
                <p className="text-xs text-slate-500">
                  Original salesperson updates and SiteScribe responses linked to this customer
                </p>
              </div>
              <button
                type="button"
                onClick={() => setHistoryModal(null)}
                className="rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 cursor-pointer"
                aria-label="Close conversation history"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {conversations.length > 1 && (
              <div className="flex flex-wrap gap-1.5 border-b border-slate-100 bg-slate-50 px-5 py-2.5">
                {conversations.map((conv, idx) => (
                  <button
                    key={conv.session_id}
                    type="button"
                    onClick={() => setSelectedSessionIdx(idx)}
                    className={cn(
                      "rounded-md px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer",
                      idx === effectiveIdx
                        ? "bg-blue-600 text-white"
                        : "border border-slate-200 bg-white text-slate-600 hover:text-slate-900",
                    )}
                  >
                    Conversation {idx + 1} · {formatDate(conv.started_at)}
                  </button>
                ))}
              </div>
            )}

            <div className="flex-1 space-y-3 overflow-y-auto p-5">
              {conversationsQuery.isLoading ? (
                <p className="py-10 text-center text-xs text-slate-400">
                  Loading conversation history...
                </p>
              ) : !activeConversation || activeConversation.messages.length === 0 ? (
                <p className="py-10 text-center text-xs text-slate-400">
                  No voice-agent conversation is linked to this customer report yet.
                </p>
              ) : (
                activeConversation.messages.map((msg) => {
                  const isUser = msg.role === "user";
                  const isHighlighted =
                    historyModal.highlightInteractionId != null &&
                    msg.interaction_id === historyModal.highlightInteractionId;
                  return (
                    <div
                      key={msg.id}
                      className={cn(
                        "flex gap-2.5 rounded-xl p-1",
                        isUser ? "justify-end" : "justify-start",
                        isHighlighted && "ring-2 ring-blue-300 bg-blue-50/40",
                      )}
                    >
                      {!isUser && (
                        <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-slate-200 bg-slate-50 text-slate-600">
                          <Bot className="h-3.5 w-3.5" />
                        </div>
                      )}
                      <div
                        className={cn(
                          "max-w-[85%] rounded-xl px-4 py-2.5 text-sm leading-relaxed",
                          isUser
                            ? "bg-blue-600 text-white"
                            : "border border-slate-200 bg-slate-50 text-slate-800",
                        )}
                      >
                        <p>{msg.text}</p>
                        <p
                          className={cn(
                            "mt-1 text-[11px]",
                            isUser ? "text-right text-blue-100" : "text-slate-400",
                          )}
                        >
                          {isUser ? "Spoorthy Vaddepally" : "SiteScribe"} · {msg.source} ·{" "}
                          {formatDate(msg.timestamp)}
                        </p>
                      </div>
                      {isUser && (
                        <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-blue-100 text-blue-700">
                          <User className="h-3.5 w-3.5" />
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
