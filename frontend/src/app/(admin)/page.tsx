/** @module AdminPage — Welcome landing page: greeting plus quick-action cards for chat and admin sections. */
"use client";

import { type LucideIcon, MessageSquare } from "lucide-react";
import Link from "next/link";
import { useT } from "@/i18n/provider";
import { type AdminNavGroup, type AdminNavItem, useVisibleAdminNavGroups } from "@/lib/admin-nav";
import { Role, useHasRole } from "@/lib/roles";

/** The chat card, shown only to `super_admin`, always first in the untitled leading group. */
const CHAT_CARD: AdminNavItem = {
  href: "/sessions/new",
  label: "admin.startChat",
  icon: MessageSquare,
  description: "admin.openANewAgentConversation",
};

/**
 * Welcome page shown at `/`. Renders inside the admin shell (sidebar +
 * app bar) and greets the user with quick-action cards that link to the chat
 * and each admin section the user's roles allow, laid out in the same headed
 * groups as the sidebar. This is the landing page
 * reached from `/`, after login, and by clicking the A2Flow logo.
 */
export default function AdminPage() {
  const t = useT();
  const isSuperAdmin = useHasRole(Role.SUPER_ADMIN);
  const visible = useVisibleAdminNavGroups();
  const untitled = visible.find((g) => g.label === null)?.items ?? [];
  const groups: AdminNavGroup[] = isSuperAdmin
    ? [{ label: null, items: [CHAT_CARD, ...untitled] }, ...visible.filter((g) => g.label !== null)]
    : visible;

  return (
    <div className="mx-auto max-w-5xl px-6 py-10">
      <header className="mb-8">
        <h1 className="font-display text-3xl font-semibold tracking-tight text-on-surface">
          {t("admin.welcomeToA2flow")}
        </h1>
        <p className="mt-2 text-sm text-on-surface-variant">
          {t("admin.chatWithTheAgentOrJumpStraight")}
        </p>
      </header>

      <div className="flex flex-col gap-8">
        {groups.map((group) => (
          <section key={group.label ?? "top"}>
            {group.label && <h2 className="mb-3 text-label">{t.maybe(group.label)}</h2>}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {group.items.map((card) => (
                <WelcomeCard key={card.href} {...card} />
              ))}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}

/** A single quick-action card linking to a destination with an accent icon tile. */
function WelcomeCard({
  href,
  label,
  icon: Icon,
  description,
}: {
  href: string;
  label: string;
  icon: LucideIcon;
  description: string;
}) {
  const t = useT();
  return (
    <Link
      href={href}
      data-testid={`welcome-card-${href.slice(1)}`}
      className={[
        "group flex items-start gap-4 rounded-2xl glass-panel p-5",
        "transition-[border-color] duration-[var(--motion-duration-base)] ease-[var(--motion-ease-standard)]",
        "hover:border-accent/50",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/50",
      ].join(" ")}
    >
      <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl glass-panel-strong text-accent">
        <Icon size={22} strokeWidth={1.8} aria-hidden="true" />
      </span>
      <span className="flex min-w-0 flex-col">
        <span className="text-base font-medium tracking-tight text-on-surface group-hover:text-accent">
          {t.maybe(label)}
        </span>
        <span className="mt-0.5 text-sm text-on-surface-variant">{t.maybe(description)}</span>
      </span>
    </Link>
  );
}
