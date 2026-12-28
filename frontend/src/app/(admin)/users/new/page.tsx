/**
 * @module NewUserPage — Admin form for creating a new application user.
 *
 * The tenant a new user belongs to is not picked in this form — it's derived
 * from the app bar's tenant picker (`auth.selectedTenantId`), the same tenant
 * every other request already acts as. See `tenantId` below.
 *
 * Checking "Service account" creates a user that can never sign in and acts
 * only through personal access tokens, so the password field is dropped.
 */
"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { User as UsersIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { FormColumn } from "@/components/admin/form-column";
import { FormField } from "@/components/admin/form-field";
import { GroupPicker } from "@/components/admin/group-picker";
import { RolesField } from "@/components/admin/roles-field";
import { AccessDeniedState } from "@/components/ui/access-denied-state";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { zUserCreate } from "@/generated/api/zod.gen";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useT } from "@/i18n/provider";
import { createUser, setUserGroups } from "@/lib/api";
import { Role, useCanWrite, useHasRole } from "@/lib/roles";
import { useAppDispatch, useAppSelector } from "@/store/hooks";
import { showToast } from "@/store/toastSlice";

// The generated schema makes the password optional, since a service account
// has none. The field checks the 12–72 range as it is typed; the whole form
// then requires a password unless the account is a service account.
const schema = zUserCreate
  .omit({ password: true })
  .extend({
    password: z
      .string()
      .refine(
        (v) => v === "" || (v.length >= 12 && v.length <= 72),
        "users.passwordMustBe1272Characters"
      ),
  })
  .refine((v) => v.serviceAccount || v.password !== "", {
    path: ["password"],
    message: "users.passwordMustBe1272Characters",
  });

type FormValues = z.infer<typeof schema>;

/** Form creating a user — an ordinary account or a service account — with roles and groups. */
export default function NewUserPage() {
  const t = useT();
  const router = useRouter();
  const dispatch = useAppDispatch();
  // Roles live outside the form state: the picker is a controlled multi-select
  // rather than a registered input.
  const [roles, setRoles] = useState<Role[]>([]);
  // Group membership, applied right after the account is created. A super admin
  // is platform-scoped and can never be a member, so the picker is hidden then.
  const [groupIds, setGroupIds] = useState<string[]>([]);
  const isSuperAdminViewer = useHasRole(Role.SUPER_ADMIN);
  const canEdit = useCanWrite(Role.ADMIN);
  const selectedTenantId = useAppSelector((s) => s.auth.selectedTenantId);
  const targetIsSuperAdmin = roles.includes(Role.SUPER_ADMIN);
  // A plain admin's own tenant is applied server-side regardless of what's
  // sent, so only a super admin's app-bar selection is ever meaningful here.
  // A super admin is always platform-scoped, so granting that role forces
  // null no matter what tenant is currently selected in the app bar.
  const tenantId = isSuperAdminViewer && !targetIsSuperAdmin ? selectedTenantId : null;
  // Only a super admin creating a non-super-admin user needs a tenant; block
  // submission instead of round-tripping to the backend's 422 for this case.
  const tenantMissing = isSuperAdminViewer && !targetIsSuperAdmin && selectedTenantId === null;

  const save = useAsyncAction({ showDone: false });
  const {
    register,
    handleSubmit,
    watch,
    setValue,
    clearErrors,
    formState: { errors },
  } = useForm({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: {
      username: "",
      firstName: "",
      lastName: "",
      password: "",
      email: "",
      enabled: true,
      emailVerified: false,
      serviceAccount: false,
    },
  });
  // A service account cannot sign in, so it gets no password field. Whatever
  // was typed there before is dropped, so a hidden value cannot fail the form.
  const serviceAccount = watch("serviceAccount");
  useEffect(() => {
    if (!serviceAccount) return;
    setValue("password", "");
    clearErrors("password");
  }, [serviceAccount, setValue, clearErrors]);

  async function onSubmit(values: FormValues) {
    try {
      await save.run(async () => {
        const created = await createUser({
          username: values.username,
          firstName: values.firstName,
          lastName: values.lastName,
          password: values.serviceAccount ? null : values.password,
          serviceAccount: values.serviceAccount,
          email: values.email,
          enabled: values.enabled,
          emailVerified: values.emailVerified,
          roles,
          tenantId,
        });
        // Membership is a sub-resource of the created user, so it can only be
        // written once the account exists.
        if (groupIds.length > 0) {
          await setUserGroups(created.id, groupIds);
        }
        dispatch(
          showToast({
            message: t(
              created.verificationEmailQueued
                ? "users.userCreatedVerificationSent"
                : "users.userCreated"
            ),
          })
        );
        router.push("/users");
      });
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  const breadcrumbItems = [
    { label: t("common.home"), href: "/" },
    { label: t("common.users"), href: "/users" },
    { label: t("common.new") },
  ];

  // The list page hides the Add button for this viewer, so reaching the form at
  // all means a deep link; refuse it here rather than let the submit 403.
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
      <AdminPageHeader title={t("users.newUser")} icon={UsersIcon} />

      <FormColumn>
        <form
          onSubmit={handleSubmit(onSubmit)}
          className="flex flex-col gap-5 rounded-2xl glass-panel-strong p-6"
        >
          <FormField
            htmlFor="username"
            label={t("common.username")}
            required
            error={errors.username?.message}
          >
            <Input id="username" placeholder={t("users.eGAlice")} {...register("username")} />
          </FormField>

          <FormField
            htmlFor="firstName"
            label={t("common.firstName")}
            required
            error={errors.firstName?.message}
          >
            <Input
              id="firstName"
              placeholder={t("common.exampleValue", { value: "Alice" })}
              {...register("firstName")}
            />
          </FormField>

          <FormField
            htmlFor="lastName"
            label={t("common.lastName")}
            required
            error={errors.lastName?.message}
          >
            <Input
              id="lastName"
              placeholder={t("common.exampleValue", { value: "Smith" })}
              {...register("lastName")}
            />
          </FormField>

          <FormField
            htmlFor="email"
            label={t("common.email")}
            required
            error={errors.email?.message}
          >
            <Input
              id="email"
              type="email"
              placeholder={t("common.exampleValue", { value: "alice@example.com" })}
              {...register("email")}
            />
          </FormField>

          <div>
            <Checkbox
              label={t("users.serviceAccount")}
              data-testid="user-service-account"
              {...register("serviceAccount")}
            />
            <p className="px-3 text-xs text-on-surface-variant">{t("users.serviceAccountHint")}</p>
          </div>

          {!serviceAccount && (
            <FormField
              htmlFor="password"
              label={t("common.password")}
              required
              error={errors.password?.message}
            >
              <PasswordInput
                id="password"
                placeholder={t("users.atLeast12Characters")}
                {...register("password")}
              />
              <p className="mt-1 text-xs text-on-surface-variant">
                {t("users.passwordChangedAtFirstSignIn")}
              </p>
            </FormField>
          )}

          <RolesField value={roles} onChange={setRoles} />

          {!targetIsSuperAdmin && <GroupPicker value={groupIds} onChange={setGroupIds} />}

          <Checkbox label={t("common.enabled")} {...register("enabled")} />
          <Checkbox label={t("users.emailVerified")} {...register("emailVerified")} />

          {tenantMissing && (
            <p className="text-xs text-error">{t("users.selectATenantInTheHeaderBefore")}</p>
          )}

          <div className="flex gap-2">
            <Button
              type="submit"
              variant="primary"
              disabled={save.inFlight || tenantMissing}
              status={save.status}
              pendingLabel={t("common.saving")}
            >
              {t("common.save")}
            </Button>
            <Button type="button" variant="ghost" onClick={() => router.push("/users")}>
              {t("common.cancel")}
            </Button>
          </div>
        </form>
      </FormColumn>
    </AdminPageContainer>
  );
}
