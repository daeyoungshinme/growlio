import { ChevronRight } from "lucide-react";
import { Link } from "react-router-dom";
import { TOUCH_TARGET_ROW } from "@/constants/uiSizes";

export function SectionCard({
  title,
  badge,
  children,
}: {
  title: string;
  badge?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="bg-white dark:bg-gray-900 rounded-2xl border border-gray-200 dark:border-gray-700 p-5 space-y-4">
      <div className="flex items-center gap-3">
        <h2 className="text-base font-semibold text-gray-800 dark:text-gray-200">{title}</h2>
        {badge}
      </div>
      {children}
    </div>
  );
}

export function DeleteIcon() {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      className="w-4 h-4"
      fill="none"
      viewBox="0 0 24 24"
      stroke="currentColor"
    >
      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
    </svg>
  );
}

export function ConnectedBadge() {
  return (
    <span className="text-xs bg-green-100 dark:bg-green-950 text-green-700 dark:text-green-400 px-2 py-0.5 rounded-full font-medium">
      연결됨
    </span>
  );
}

/** 다른 화면으로 가는 설정 행 — 오른쪽에 상태 한 줄(선택), 제목 아래 설명 한 줄(선택) */
export function SettingsLinkRow({
  to,
  icon,
  label,
  description,
  status,
  statusClassName,
}: {
  to: string;
  icon: React.ReactNode;
  label: string;
  description?: string;
  status?: string;
  statusClassName?: string;
}) {
  return (
    <Link
      to={to}
      className={`w-full gap-3 px-3 py-2 rounded-lg text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors ${TOUCH_TARGET_ROW}`}
    >
      {icon}
      <span className="flex-1 min-w-0 leading-snug break-keep">
        {label}
        {description && (
          <span className="block mt-0.5 text-xs text-gray-500 dark:text-gray-400">
            {description}
          </span>
        )}
      </span>
      {status !== undefined && (
        <span
          className={`text-xs shrink-0 text-right ${statusClassName ?? "text-gray-500 dark:text-gray-400"}`}
        >
          {status}
        </span>
      )}
      <ChevronRight size={16} className="text-gray-300 dark:text-gray-600 shrink-0" />
    </Link>
  );
}
