import { useState } from "react";
import { Bell, CheckCheck, Menu } from "lucide-react";
import { Avatar } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import type { NavSection, NotificationItem } from "@/types/sitescribe";

const SALESPERSON_PROFILE = {
  name: "Spoorthy Vaddepally",
  initials: "SV",
};

interface TopbarProps {
  sectionTitle: string;
  onOpenMobileMenu: () => void;
  notifications: NotificationItem[];
  onMarkAllRead: () => void;
  onNavigate: (section: NavSection) => void;
}

export function Topbar({
  sectionTitle,
  onOpenMobileMenu,
  notifications,
  onMarkAllRead,
  onNavigate,
}: TopbarProps) {
  const [notifOpen, setNotifOpen] = useState(false);
  const unreadCount = notifications.filter((n) => n.unread).length;

  const formattedDate = new Date().toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
  });

  return (
    <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-slate-200 bg-white/95 px-4 backdrop-blur sm:px-6">
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={onOpenMobileMenu}
          className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900 lg:hidden cursor-pointer"
          aria-label="Open navigation menu"
        >
          <Menu className="h-5 w-5" />
        </button>
        <h1 className="text-base font-semibold tracking-tight text-slate-900">{sectionTitle}</h1>
      </div>

      <div className="flex items-center gap-3">
        <span className="hidden text-xs font-medium text-slate-500 md:inline">{formattedDate}</span>

        <div className="relative">
          <button
            type="button"
            onClick={() => setNotifOpen((v) => !v)}
            className="relative flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900 cursor-pointer"
            aria-label="Notifications"
          >
            <Bell className="h-4 w-4" />
            {unreadCount > 0 && (
              <span className="absolute right-1 top-1 h-2 w-2 rounded-full bg-blue-600" />
            )}
          </button>

          {notifOpen && (
            <>
              <div
                className="fixed inset-0 z-10"
                onClick={() => setNotifOpen(false)}
                aria-hidden="true"
              />
              <div className="absolute right-0 z-20 mt-2 w-72 rounded-xl border border-slate-200 bg-white p-2.5 shadow-lg">
                <div className="flex items-center justify-between border-b border-slate-100 px-1 pb-2">
                  <span className="text-xs font-semibold text-slate-900">Notifications</span>
                  {unreadCount > 0 && (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-6 px-2 text-[11px] text-blue-600"
                      onClick={onMarkAllRead}
                    >
                      <CheckCheck className="h-3 w-3" />
                      Clear
                    </Button>
                  )}
                </div>
                <div className="mt-1.5 space-y-1">
                  {notifications.map((n) => (
                    <button
                      key={n.id}
                      type="button"
                      onClick={() => {
                        onNavigate(n.targetSection);
                        setNotifOpen(false);
                      }}
                      className={`w-full rounded-lg p-2 text-left transition-colors cursor-pointer ${
                        n.unread ? "bg-blue-50/70 hover:bg-blue-50" : "hover:bg-slate-50"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-medium text-slate-900">{n.title}</span>
                        <span className="text-[10px] text-slate-400">{n.timeAgo}</span>
                      </div>
                      <p className="mt-0.5 text-xs text-slate-600">{n.detail}</p>
                    </button>
                  ))}
                </div>
              </div>
            </>
          )}
        </div>

        <div className="flex items-center gap-2 border-l border-slate-200 pl-3">
          <Avatar initials={SALESPERSON_PROFILE.initials} />
          <span className="hidden text-xs font-medium text-slate-700 sm:inline">
            {SALESPERSON_PROFILE.name}
          </span>
        </div>
      </div>
    </header>
  );
}
