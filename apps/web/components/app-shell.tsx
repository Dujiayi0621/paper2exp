"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Cpu,
  FlaskConical,
  FolderKanban,
  LogOut,
  Menu,
  PlusCircle,
  Settings,
  X,
} from "lucide-react";

import { api, errorMessage } from "@/lib/api";
import { initials } from "@/lib/format";
import type { User } from "@/lib/types";

import { Button, Spinner, cn, useToast } from "./ui";

interface NavItem {
  href: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  active: (pathname: string) => boolean;
}

const NAV_SECTIONS: { label: string; items: NavItem[] }[] = [
  {
    label: "工作台",
    items: [
      {
        href: "/",
        label: "项目空间",
        icon: FolderKanban,
        active: (pathname) => pathname === "/" || pathname.startsWith("/p/"),
      },
      {
        href: "/new",
        label: "新建项目",
        icon: PlusCircle,
        active: (pathname) => pathname === "/new",
      },
    ],
  },
  {
    label: "算力",
    items: [
      {
        href: "/devices",
        label: "设备",
        icon: Cpu,
        active: (pathname) => pathname.startsWith("/devices"),
      },
    ],
  },
  {
    label: "系统",
    items: [
      {
        href: "/settings",
        label: "设置",
        icon: Settings,
        active: (pathname) => pathname.startsWith("/settings"),
      },
    ],
  },
];

function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <Link href="/" className="group flex items-center gap-3">
      <span className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-teal-400/15 text-teal-200 ring-1 ring-inset ring-teal-300/30 transition group-hover:bg-teal-400/25">
        <FlaskConical className="h-[19px] w-[19px]" />
        <span className="absolute -right-1 -top-1 h-2 w-2 rounded-full bg-teal-300 ring-2 ring-[#0a2f2c]" />
      </span>
      {!compact ? (
        <span className="min-w-0">
          <span className="block text-[17px] font-semibold leading-5 tracking-tight text-white">Paper2Exp</span>
          <span className="mt-0.5 block text-[10px] font-medium uppercase tracking-[0.18em] text-teal-200/55">
            Research Workbench
          </span>
        </span>
      ) : null}
    </Link>
  );
}

function Splash() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-[#0a2f2c]">
      <div className="flex flex-col items-center gap-4 text-teal-100">
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-teal-400/15 ring-1 ring-teal-300/30">
          <FlaskConical className="h-5 w-5 text-teal-200" />
        </div>
        <div className="flex items-center gap-2 text-xs text-teal-100/70">
          <Spinner /> 正在载入工作台…
        </div>
      </div>
    </div>
  );
}

function SidebarContent({
  pathname,
  user,
  onNavigate,
  onLogout,
  loggingOut,
}: {
  pathname: string;
  user: User;
  onNavigate?: () => void;
  onLogout: () => void;
  loggingOut: boolean;
}) {
  return (
    <div className="flex h-full flex-col">
      <div className="px-5 pt-6">
        <Brand />
      </div>
      <div className="mt-7 flex-1 space-y-6 overflow-y-auto px-3.5 pb-4">
        {NAV_SECTIONS.map((section) => (
          <div key={section.label}>
            <p className="px-3 pb-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-teal-200/35">
              {section.label}
            </p>
            <nav className="space-y-1">
              {section.items.map((item) => {
                const Icon = item.icon;
                const active = item.active(pathname);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={onNavigate}
                    className={cn(
                      "group relative flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] font-medium transition",
                      active
                        ? "bg-white/[0.11] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]"
                        : "text-teal-50/65 hover:bg-white/[0.06] hover:text-white",
                    )}
                  >
                    <span
                      className={cn(
                        "absolute inset-y-2 left-0 w-[2px] rounded-r-full bg-teal-300 transition",
                        active ? "opacity-100" : "opacity-0",
                      )}
                    />
                    <Icon className={cn("h-4 w-4", active ? "text-teal-200" : "text-teal-200/55 group-hover:text-teal-200/90")} />
                    {item.label}
                  </Link>
                );
              })}
            </nav>
          </div>
        ))}
      </div>
      <div className="mx-3.5 mb-4 rounded-2xl border border-white/[0.08] bg-white/[0.045] p-3.5">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-teal-300/15 text-sm font-semibold text-teal-100 ring-1 ring-teal-200/20">
            {initials(user.name)}
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-semibold text-white">{user.name}</p>
            <p className="truncate text-[10px] text-teal-100/50">{user.email}</p>
          </div>
          <button
            type="button"
            onClick={onLogout}
            disabled={loggingOut}
            title="退出登录"
            className="rounded-lg p-2 text-teal-100/50 transition hover:bg-white/10 hover:text-white disabled:opacity-50"
          >
            {loggingOut ? <Spinner className="h-3.5 w-3.5" /> : <LogOut className="h-3.5 w-3.5" />}
          </button>
        </div>
        <div className="mt-3 flex items-center justify-between border-t border-white/[0.07] pt-3 text-[10px] text-teal-100/40">
          <span>MCP Hub · Local Runner</span>
          <span className="font-mono">v0.3.0</span>
        </div>
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [mobileOpen, setMobileOpen] = React.useState(false);

  const meQuery = useQuery({
    queryKey: ["me"],
    queryFn: () => api.get<User>("/api/v1/auth/me"),
    retry: false,
    staleTime: 60_000,
  });

  React.useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  React.useEffect(() => {
    if (meQuery.isError) {
      router.replace("/login");
    }
  }, [meQuery.isError, router]);

  const logoutMutation = useMutation({
    mutationFn: () => api.post<{ ok: boolean }>("/api/v1/auth/logout"),
    onSuccess: () => {
      queryClient.clear();
      router.replace("/login");
    },
    onError: (error) => toast.push(errorMessage(error), "error"),
  });

  if (meQuery.isLoading || !meQuery.data) {
    if (meQuery.isError) return <Splash />;
    return <Splash />;
  }

  const user = meQuery.data;
  const onLogout = () => logoutMutation.mutate();

  return (
    <div className="min-h-screen">
      <aside className="fixed inset-y-0 left-0 z-40 hidden w-[260px] flex-col overflow-hidden bg-[#0a2f2c] bg-grid-dark lg:flex">
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_15%_0%,rgba(45,212,191,0.2),transparent_38%)]" />
        <div className="relative z-10 flex h-full flex-col">
          <SidebarContent
            pathname={pathname}
            user={user}
            onLogout={onLogout}
            loggingOut={logoutMutation.isPending}
          />
        </div>
      </aside>

      <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-slate-200/80 bg-white/90 px-4 backdrop-blur lg:hidden">
        <button
          type="button"
          onClick={() => setMobileOpen(true)}
          className="rounded-lg p-2 text-slate-600 hover:bg-slate-100"
          aria-label="打开导航"
        >
          <Menu className="h-5 w-5" />
        </button>
        <span className="flex items-center gap-2 text-sm font-semibold tracking-tight text-slate-900">
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-teal-700 text-white">
            <FlaskConical className="h-3.5 w-3.5" />
          </span>
          Paper2Exp
        </span>
        <div className="flex h-8 w-8 items-center justify-center rounded-full bg-teal-50 text-xs font-semibold text-teal-800">
          {initials(user.name)}
        </div>
      </header>

      {mobileOpen ? (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div
            className="absolute inset-0 bg-slate-950/50 backdrop-blur-[2px]"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="absolute inset-y-0 left-0 flex w-[280px] max-w-[86vw] flex-col overflow-hidden bg-[#0a2f2c] shadow-raised">
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              className="absolute right-3 top-4 z-20 rounded-lg p-2 text-teal-100/60 hover:bg-white/10 hover:text-white"
              aria-label="关闭导航"
            >
              <X className="h-4 w-4" />
            </button>
            <div className="relative z-10 h-full">
              <SidebarContent
                pathname={pathname}
                user={user}
                onNavigate={() => setMobileOpen(false)}
                onLogout={onLogout}
                loggingOut={logoutMutation.isPending}
              />
            </div>
          </aside>
        </div>
      ) : null}

      <main className="lg:pl-[260px]">
        <div className="mx-auto w-full max-w-[1460px] px-4 py-6 sm:px-6 lg:px-8 lg:py-8">{children}</div>
      </main>
    </div>
  );
}
