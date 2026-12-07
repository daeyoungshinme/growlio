import { useState, lazy, Suspense } from "react";
import { useQuery } from "@tanstack/react-query";
import { Archive, Plus } from "lucide-react";
import type { Challenge, ChallengeCreatePayload } from "@/api/challenges";
import type { SettingsData } from "@/api/settings";
import { useChallenges } from "@/hooks/useChallenges";
import { useChallengeMutations } from "@/hooks/useChallengeMutations";
import ChallengeCard from "@/components/invest/ChallengeCard";
import EmptyState from "@/components/common/EmptyState";
import SkeletonCard from "@/components/common/SkeletonCard";
import ConfirmModal from "@/components/common/ConfirmModal";
import CollapsibleCard from "@/components/common/CollapsibleCard";
import { useCollapsible } from "@/hooks/useCollapsible";
import { TOUCH_TARGET_MIN_MOBILE_ONLY } from "@/constants/uiSizes";
import { accountsQuery } from "@/api/queryOptions";

// 폼 모달(zod 스키마)은 열 때만 받는다 — 챌린지 탭 첫 진입에 zod 청크를 끌어오지 않게(plans/184 C3)
const ChallengeFormModal = lazy(() => import("@/components/invest/ChallengeFormModal"));

interface Props {
  settings?: SettingsData;
}

export default function ChallengeSection({ settings }: Props) {
  const { data: challenges, isLoading, isError, refetch } = useChallenges();
  const { data: accounts } = useQuery(accountsQuery);
  const { create, update, remove } = useChallengeMutations();

  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<Challenge | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Challenge | null>(null);
  const [archiveTarget, setArchiveTarget] = useState<Challenge | null>(null);
  const [archiveOpen, toggleArchiveOpen] = useCollapsible(false);

  const openCreate = () => {
    setEditing(null);
    setFormOpen(true);
  };
  const openEdit = (c: Challenge) => {
    setEditing(c);
    setFormOpen(true);
  };
  const closeForm = () => {
    setFormOpen(false);
    setEditing(null);
  };

  const handleSubmit = (payload: ChallengeCreatePayload) => {
    if (editing) {
      update.mutate(
        {
          id: editing.id,
          payload: {
            title: payload.title,
            target_amount: payload.target_amount ?? null,
            target_pct: payload.target_pct ?? null,
            target_months: payload.target_months ?? null,
            deadline_month: payload.deadline_month ?? null,
            reminder_enabled: payload.reminder_enabled,
          },
        },
        { onSuccess: closeForm },
      );
    } else {
      create.mutate(payload, { onSuccess: closeForm });
    }
  };

  if (isLoading) return <SkeletonCard rows={4} height="h-5" />;
  if (isError)
    return (
      <div className="card">
        <EmptyState
          title="챌린지를 불러오지 못했어요."
          action={{ label: "다시 시도", onClick: () => void refetch() }}
          compact
        />
      </div>
    );

  const list = challenges ?? [];
  // 보관한 챌린지는 진행 중 목록에서 빼고 접힌 보관함으로 — 예전엔 "보관됨" 배지만 달고 섞여 있었다
  const activeList = list.filter((c) => c.status !== "ARCHIVED");
  const archivedList = list.filter((c) => c.status === "ARCHIVED");
  const handleArchiveToggle = (c: Challenge) => {
    if (c.status === "ARCHIVED") update.mutate({ id: c.id, payload: { status: "ACTIVE" } });
    else setArchiveTarget(c);
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold text-gray-700 dark:text-gray-200">적립 챌린지</h2>
        <button
          type="button"
          onClick={openCreate}
          className={`${TOUCH_TARGET_MIN_MOBILE_ONLY} inline-flex items-center gap-1 px-3 py-1.5 text-sm font-medium bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors`}
        >
          <Plus size={15} aria-hidden="true" />새 챌린지
        </button>
      </div>

      {activeList.length === 0 ? (
        <div className="card">
          <EmptyState
            title="아직 만든 챌린지가 없어요"
            description="매달 입금·수익률·평가금액 목표를 챌린지로 만들어 꾸준히 적립하는 습관을 만들어보세요. 진행률은 기록된 입출금 내역을 기준으로 계산돼요."
            action={{ label: "첫 챌린지 만들기", onClick: openCreate }}
          />
        </div>
      ) : (
        <div className="space-y-4">
          {activeList.map((c) => (
            <ChallengeCard
              key={c.id}
              challenge={c}
              onEdit={() => openEdit(c)}
              onArchive={() => handleArchiveToggle(c)}
              onDelete={() => setDeleteTarget(c)}
            />
          ))}
        </div>
      )}

      {archivedList.length > 0 && (
        <CollapsibleCard
          icon={Archive}
          title={`보관함 (${archivedList.length})`}
          isOpen={archiveOpen}
          onToggle={toggleArchiveOpen}
          collapsedHint="보관한 챌린지는 메뉴에서 보관 해제할 수 있어요"
        >
          <div className="space-y-4">
            {archivedList.map((c) => (
              <ChallengeCard
                key={c.id}
                challenge={c}
                onEdit={() => openEdit(c)}
                onArchive={() => handleArchiveToggle(c)}
                onDelete={() => setDeleteTarget(c)}
              />
            ))}
          </div>
        </CollapsibleCard>
      )}

      {formOpen && (
        <Suspense fallback={null}>
          <ChallengeFormModal
            challenge={editing ?? undefined}
            accounts={accounts ?? []}
            settings={settings}
            submitting={create.isPending || update.isPending}
            onClose={closeForm}
            onSubmit={handleSubmit}
          />
        </Suspense>
      )}

      {archiveTarget && (
        <ConfirmModal
          message={`"${archiveTarget.title}" 챌린지를 보관할까요? 보관함으로 옮겨지고 홈 카드·독려 알림에서 빠져요. 언제든 보관 해제할 수 있어요.`}
          confirmLabel="보관"
          danger={false}
          onConfirm={() => {
            update.mutate({ id: archiveTarget.id, payload: { status: "ARCHIVED" } });
            setArchiveTarget(null);
          }}
          onCancel={() => setArchiveTarget(null)}
        />
      )}

      {deleteTarget && (
        <ConfirmModal
          message={`"${deleteTarget.title}" 챌린지를 삭제할까요?`}
          confirmLabel="삭제"
          danger
          onConfirm={() => {
            remove.mutate(deleteTarget.id);
            setDeleteTarget(null);
          }}
          onCancel={() => setDeleteTarget(null)}
        />
      )}
    </div>
  );
}
