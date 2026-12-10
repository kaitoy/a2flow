/** @module NewMcpServerPage — Admin form for registering a new MCP server. */
"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Server } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { useForm } from "react-hook-form";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { FormColumn } from "@/components/admin/form-column";
import {
  emptyMcpServerFormValues,
  McpServerFields,
  type McpServerFormValues,
  mcpServerFormSchema,
  toMcpServerBody,
} from "@/components/admin/mcp-server-fields";
import { TagPicker } from "@/components/admin/tag-picker";
import { AccessDeniedState } from "@/components/ui/access-denied-state";
import { Button } from "@/components/ui/button";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useT } from "@/i18n/provider";
import { createMcpServer, setMcpServerTags } from "@/lib/api";
import { parsePrefill } from "@/lib/mcp-registry-prefill";
import { Role, useCanWrite } from "@/lib/roles";
import { useAppDispatch } from "@/store/hooks";
import { showToast } from "@/store/toastSlice";

/** The create form itself; reads registry prefill from the URL search params. */
function NewMcpServerForm() {
  const t = useT();
  const router = useRouter();
  const dispatch = useAppDispatch();
  const searchParams = useSearchParams();
  const canEdit = useCanWrite(Role.DEVELOPER);

  // Seed the form from registry prefill query params (set by the registry search
  // dialog); falls back to empty values for a manual entry.
  const defaultValues = useMemo<McpServerFormValues>(() => {
    const prefill = parsePrefill(searchParams);
    return { ...emptyMcpServerFormValues(), ...prefill };
  }, [searchParams]);

  // Tags live outside the form state: the picker is a controlled
  // multi-select rather than a registered input.
  const [tagIds, setTagIds] = useState<string[]>([]);

  const save = useAsyncAction({ showDone: false });
  const {
    register,
    handleSubmit,
    control,
    watch,
    formState: { errors },
  } = useForm<McpServerFormValues>({
    resolver: zodResolver(mcpServerFormSchema),
    mode: "onTouched",
    defaultValues,
  });
  const transport = watch("transport");

  async function onSubmit(values: McpServerFormValues) {
    try {
      await save.run(async () => {
        const created = await createMcpServer(toMcpServerBody(values));
        // Tags are a sub-resource of the record, so they can only be
        // written once it exists.
        if (tagIds.length > 0) {
          await setMcpServerTags(created.id, tagIds);
        }
        dispatch(showToast({ message: t("mcpServers.mcpServerCreated") }));
        router.push("/mcp-servers");
      });
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  const breadcrumbItems = [
    { label: t("common.home"), href: "/" },
    { label: t("common.mcpServers"), href: "/mcp-servers" },
    { label: t("common.new") },
  ];

  // The list page hides Add and Browse registry for this viewer, so reaching the
  // form at all means a deep link (or a hand-built prefill URL); refuse it here
  // rather than let the submit 403.
  if (!canEdit) {
    return (
      <AdminPageContainer>
        <Breadcrumbs items={breadcrumbItems} />
        <AccessDeniedState fill="full" />
      </AdminPageContainer>
    );
  }

  return (
    <AdminPageContainer>
      <Breadcrumbs items={breadcrumbItems} />
      <AdminPageHeader title={t("mcpServers.newMcpServer")} icon={Server} />

      <FormColumn>
        <form
          onSubmit={handleSubmit(onSubmit)}
          className="flex flex-col gap-5 rounded-2xl glass-panel-strong p-6"
        >
          <McpServerFields
            register={register}
            control={control}
            errors={errors}
            transport={transport}
            showPlaceholders
          />

          <TagPicker value={tagIds} onChange={setTagIds} />

          <div className="flex gap-2">
            <Button
              type="submit"
              variant="primary"
              disabled={save.inFlight}
              status={save.status}
              pendingLabel={t("common.saving")}
            >
              {t("common.save")}
            </Button>
            <Button type="button" variant="ghost" onClick={() => router.push("/mcp-servers")}>
              {t("common.cancel")}
            </Button>
          </div>
        </form>
      </FormColumn>
    </AdminPageContainer>
  );
}

/**
 * Admin page for registering a new MCP server.
 *
 * Wraps the form in a Suspense boundary because it reads `useSearchParams` to
 * pick up registry prefill values.
 */
export default function NewMcpServerPage() {
  return (
    <Suspense>
      <NewMcpServerForm />
    </Suspense>
  );
}
