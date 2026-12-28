/**
 * @module UserDetailPage — Admin detail page for an existing user.
 *
 * A tenant already assigned to the target is immutable (see `tenantId`
 * below), so this form never lets it be picked. For a still-tenant-less
 * target (a super admin being demoted, most commonly), the tenant to assign
 * is derived from the app bar's tenant picker (`auth.selectedTenantId`)
 * instead, the same as the create form.
 */
"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { UserCog, User as UsersIcon } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import type React from "react";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { AdminPageContainer } from "@/components/admin/admin-page-container";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { AuditMeta, type AuditMetaProps } from "@/components/admin/audit-meta";
import { Breadcrumbs } from "@/components/admin/breadcrumbs";
import { FormField } from "@/components/admin/form-field";
import { FormLayout } from "@/components/admin/form-layout";
import { FormSkeleton } from "@/components/admin/form-skeleton";
import { GroupPicker } from "@/components/admin/group-picker";
import { HeaderIconButton } from "@/components/admin/header-icon-button";
import { InheritedRolesField } from "@/components/admin/inherited-roles";
import { InheritedTagsField } from "@/components/admin/inherited-tags";
import { PersonalAccessTokensSection } from "@/components/admin/personal-access-tokens-section";
import { ReadOnlyField } from "@/components/admin/read-only-field";
import type { PickerOption } from "@/components/admin/record-picker-dialog";
import { RolesField } from "@/components/admin/roles-field";
import { AccessDeniedState } from "@/components/ui/access-denied-state";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { zUserCreate } from "@/generated/api/zod.gen";
import { useAsyncAction } from "@/hooks/useAsyncAction";
import { useIsAllTenantsView } from "@/hooks/useIsAllTenantsView";
import { useTags } from "@/hooks/useTags";
import { useT } from "@/i18n/provider";
import {
  type AvatarConfig,
  deleteUser,
  getUser,
  getUserGroupsForUser,
  isForbiddenError,
  SUPPRESS_FORBIDDEN_TOAST,
  sendVerificationEmail,
  setUserGroups,
  startImpersonation,
  type UserUpdate,
  updateUser,
} from "@/lib/api";
import { sameIds } from "@/lib/ids";
import { canImpersonate, persistImpersonatedUserId } from "@/lib/impersonation";
import { EMPTY_VALUE, formatFlag } from "@/lib/read-only-display";
import { Role, useCanWrite, useHasRole } from "@/lib/roles";
import { setMe } from "@/store/authSlice";
import { useAppDispatch, useAppSelector } from "@/store/hooks";
import { showToast } from "@/store/toastSlice";

// Reuse the generated create-schema field constraints, but drop the immutable
// username and relax the password: on edit a blank value leaves the stored
// password unchanged, so empty string is allowed alongside the 12–72 range.
const schema = zUserCreate.omit({ username: true, password: true }).extend({
  password: z
    .string()
    .refine(
      (v) => v === "" || (v.length >= 12 && v.length <= 72),
      "users.passwordMustBe1272Characters"
    ),
});

type FormValues = z.infer<typeof schema>;

/**
 * Detail page of a user account: avatar, profile fields, roles, and flags. The
 * page is titled with the user's username — the identifier its row carries in
 * the list, and the one attribute that cannot change.
 *
 * The flags include two-factor sign-in: turning it off also forgets the
 * user's registered authenticator app, which is how an admin resets a lost
 * phone (turn it off, save, and on again if the user must keep it). A
 * service account has neither a password nor two-factor sign-in, so both
 * fields are left out for one.
 *
 * Editing the address clears **Email verified**, since nobody has shown that the
 * user reads mail there; an admin may tick it again to vouch for it. While the
 * saved address is unverified, a button mails the user a verification link.
 *
 * Below the form an admin sees the user's personal access tokens, and may
 * issue or revoke them.
 *
 * A viewer without the admin role gets a read-only rendering — reads are open
 * to every authenticated user within the tenant, but updating anyone else (or
 * any field beyond the avatar this form does not touch) is admin-only. The
 * profile fields, roles, and flags then show as plain values, Password is
 * omitted entirely (there is no stored value to show, and setting one is
 * exactly what this viewer may not do), and Save/Delete are hidden rather than
 * left to fail with a 403 on click. Impersonate follows its own eligibility
 * rules ({@link canImpersonate}) and is unaffected.
 */
export default function UserDetailPage() {
  const t = useT();
  const { userId } = useParams<{ userId: string }>();
  const router = useRouter();
  const dispatch = useAppDispatch();
  const [loading, setLoading] = useState(true);
  const [forbidden, setForbidden] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [impersonateConfirmOpen, setImpersonateConfirmOpen] = useState(false);
  const [audit, setAudit] = useState<AuditMetaProps | null>(null);
  // Username is immutable after creation, so it lives outside the form state and
  // is rendered read-only.
  const [username, setUsername] = useState("");
  // Avatar state, kept outside the form so the loaded avatar renders in a
  // read-only preview without touching the editable fields. Avatar editing is
  // self-service only (the account page); the admin form just displays the
  // current avatar. `avatarUpdatedAt` marks a custom uploaded image;
  // `avatarConfig` holds the user's generated-avatar palette so the preview
  // matches their avatar elsewhere in the app.
  const [avatarUpdatedAt, setAvatarUpdatedAt] = useState<string | null>(null);
  const [avatarConfig, setAvatarConfig] = useState<AvatarConfig | null>(null);
  // Whether the account is linked to an identity provider (SSO).
  const [ssoLinked, setSsoLinked] = useState(false);
  // Whether the user has registered an authenticator app for two-factor sign-in.
  const [totpEnrolled, setTotpEnrolled] = useState(false);
  // A service account cannot sign in, so it has no password or two-factor sign-in.
  const [serviceAccount, setServiceAccount] = useState(false);
  // Roles live outside the form state: the picker is a controlled multi-select
  // rather than a registered input.
  const [roles, setRoles] = useState<Role[]>([]);
  // Roles inherited from the user's groups. Read-only here: only editing the
  // groups (below, or from the group page) can change them.
  const [groupRoles, setGroupRoles] = useState<Role[]>([]);
  // Tags inherited from the user's groups — a user carries no tags of its
  // own. Read-only here for the same reason as groupRoles.
  const [groupTagIds, setGroupTagIds] = useState<string[]>([]);
  const { byId: tagsById } = useTags();
  // Group membership, edited from this side as well as from the group detail
  // page. `savedGroupIds` remembers what the server has, so an unchanged
  // selection skips the extra request; `groupOptions` hands the picker the
  // names it already fetched, so the chips render without a second round trip.
  const [groupIds, setGroupIds] = useState<string[]>([]);
  const [savedGroupIds, setSavedGroupIds] = useState<string[]>([]);
  const [groupOptions, setGroupOptions] = useState<PickerOption[]>([]);
  // The tenantId as loaded from the server. A tenant is immutable once
  // assigned (the backend rejects any change), so it's the source of truth
  // whenever it's non-null; `tenantId` below only derives a value from the
  // app bar's selection for a still-tenant-less target.
  const [originalTenantId, setOriginalTenantId] = useState<string | null>(null);
  const isSuperAdminViewer = useHasRole(Role.SUPER_ADMIN);
  const isAdmin = useHasRole(Role.ADMIN);
  const isAllTenantsView = useIsAllTenantsView();
  // Admin is exactly what `UserService.update`/`delete` require to act on
  // another user; its self-service exemption covers only `avatarConfig`, which
  // this form never sends.
  const canEdit = useCanWrite(Role.ADMIN);
  const viewer = useAppSelector((s) => s.auth.user);
  const selectedTenantId = useAppSelector((s) => s.auth.selectedTenantId);
  const tenantLocked = originalTenantId !== null;
  const targetIsSuperAdmin = roles.includes(Role.SUPER_ADMIN);
  const tenantId = tenantLocked
    ? originalTenantId
    : isSuperAdminViewer && !targetIsSuperAdmin
      ? selectedTenantId
      : null;
  // Only relevant for a still-tenant-less target being given a non-super-admin
  // role: the backend requires a tenant in that case, so block submission
  // instead of round-tripping to its 422.
  const tenantMissing =
    !tenantLocked && isSuperAdminViewer && !targetIsSuperAdmin && selectedTenantId === null;
  const canImpersonateTarget = canImpersonate(viewer, isSuperAdminViewer, isAdmin, {
    id: userId,
    roles,
    groupRoles,
    tenantId: originalTenantId,
  });
  // A platform-scoped account (a super admin, or the seeded system user) can
  // never be a member of a tenant's group, so the picker is not offered.
  const canJoinGroups = originalTenantId !== null;

  // The address and flag as last loaded, which the verification button and the
  // clearing of the flag on an edited address are judged against.
  const [savedEmail, setSavedEmail] = useState({ address: "", verified: false });

  const save = useAsyncAction({ showDone: false });
  const sendVerification = useAsyncAction({ showDone: false });
  const {
    register,
    handleSubmit,
    reset,
    getValues,
    setValue,
    watch,
    formState: { errors },
  } = useForm({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: {
      firstName: "",
      lastName: "",
      password: "",
      email: "",
      enabled: true,
      emailVerified: false,
      totpEnabled: false,
    },
  });

  // A link goes to the saved address, so none is offered while it is being edited.
  const canSendVerification =
    canEdit &&
    !serviceAccount &&
    originalTenantId !== null &&
    !savedEmail.verified &&
    watch("email") === savedEmail.address;

  useEffect(() => {
    getUser(userId, SUPPRESS_FORBIDDEN_TOAST)
      .then((user) => {
        setUsername(user.username);
        setAvatarUpdatedAt(user.avatarUpdatedAt ?? null);
        setAvatarConfig(user.avatarConfig ?? null);
        setSsoLinked(user.ssoLinked ?? false);
        setTotpEnrolled(user.totpEnrolled ?? false);
        setServiceAccount(user.serviceAccount ?? false);
        setRoles(user.roles ?? []);
        setGroupRoles(user.groupRoles ?? []);
        setGroupTagIds(user.groupTagIds ?? []);
        setOriginalTenantId(user.tenantId ?? null);
        setSavedEmail({ address: user.email, verified: user.emailVerified });
        reset({
          firstName: user.firstName,
          lastName: user.lastName,
          password: "",
          email: user.email,
          enabled: user.enabled,
          emailVerified: user.emailVerified,
          totpEnabled: user.totpEnabled ?? false,
        });
        setAudit({
          createdBy: user.createdBy,
          updatedBy: user.updatedBy,
          createdAt: user.createdAt,
          updatedAt: user.updatedAt,
          tenantId: isAllTenantsView ? (user.tenantId ?? null) : undefined,
        });
      })
      .catch((err: unknown) => {
        if (isForbiddenError(err)) {
          setForbidden(true);
          return;
        }
        // Failure toast is shown globally by api.ts; nothing else to do here.
      })
      .finally(() => setLoading(false));
  }, [userId, reset, isAllTenantsView]);

  // Membership is not carried on the user record, so it is read through the
  // dedicated sub-resource. A failure here is not fatal: the picker renders an
  // empty selection and the rest of the form still works.
  useEffect(() => {
    getUserGroupsForUser(userId)
      .then((groups) => {
        setGroupIds(groups.map((group) => group.id));
        setSavedGroupIds(groups.map((group) => group.id));
        setGroupOptions(groups.map((group) => ({ value: group.id, label: group.name })));
      })
      .catch(() => {
        // Failure toast is shown globally by api.ts; nothing else to do here.
      });
  }, [userId]);

  async function onSubmit(values: FormValues) {
    const body: UserUpdate = {
      firstName: values.firstName,
      lastName: values.lastName,
      email: values.email,
      enabled: values.enabled,
      totpEnabled: values.totpEnabled,
      roles,
      tenantId,
    };
    // The user may have verified the address since this page loaded, so the flag
    // is sent only when the admin changed it or the address it is about.
    if (values.email !== savedEmail.address || values.emailVerified !== savedEmail.verified) {
      body.emailVerified = values.emailVerified;
    }
    if (values.password) {
      body.password = values.password;
    }
    try {
      await save.run(async () => {
        const updated = await updateUser(userId, body);
        // Membership is a separate sub-resource, so it is only written when it
        // actually changed. It goes second because its response carries the
        // freshly resolved `groupRoles`.
        if (!sameIds(groupIds, savedGroupIds)) {
          await setUserGroups(userId, groupIds);
        }
        dispatch(
          showToast({
            message: t(
              updated.verificationEmailQueued
                ? "users.userUpdatedVerificationSent"
                : "users.userUpdated"
            ),
          })
        );
        router.push("/users");
      });
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  async function handleSendVerification() {
    try {
      await sendVerification.run(() => sendVerificationEmail(userId));
      dispatch(showToast({ message: t("users.verificationEmailSent") }));
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  function handleDelete() {
    setConfirmOpen(true);
  }

  async function executeDelete() {
    setConfirmOpen(false);
    try {
      await deleteUser(userId);
      router.push("/users");
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  function handleImpersonate() {
    setImpersonateConfirmOpen(true);
  }

  async function executeImpersonate() {
    setImpersonateConfirmOpen(false);
    try {
      const me = await startImpersonation(userId);
      dispatch(setMe(me));
      persistImpersonatedUserId(me.user.id);
      router.push("/");
    } catch {
      // Failure toast is shown globally by api.ts; nothing else to do here.
    }
  }

  const breadcrumbItems = [
    { label: t("common.home"), href: "/" },
    { label: t("common.users"), href: "/users" },
    // The user itself is the current page; an ellipsis stands in until the
    // username has loaded.
    { label: username || "…" },
  ];

  if (forbidden) {
    return (
      <AdminPageContainer>
        <Breadcrumbs items={breadcrumbItems} />
        <AccessDeniedState fill="full" />
      </AdminPageContainer>
    );
  }

  if (loading) {
    return (
      <AdminPageContainer>
        <Breadcrumbs items={breadcrumbItems} />
        <FormLayout header={<AdminPageHeader icon={UsersIcon} />}>
          <FormSkeleton fields={6} />
        </FormLayout>
      </AdminPageContainer>
    );
  }

  return (
    <AdminPageContainer>
      <Breadcrumbs items={breadcrumbItems} />
      <FormLayout
        header={
          <AdminPageHeader
            title={username}
            icon={UsersIcon}
            secondaryAction={
              canImpersonateTarget && (
                <HeaderIconButton label={t("users.impersonate")} onClick={handleImpersonate}>
                  <UserCog size={18} strokeWidth={1.8} aria-hidden="true" />
                </HeaderIconButton>
              )
            }
          />
        }
        aside={audit && <AuditMeta {...audit} />}
      >
        <form
          onSubmit={handleSubmit(onSubmit)}
          className="flex flex-col gap-5 rounded-2xl glass-panel-strong p-6"
        >
          <div className="flex flex-col gap-1.5">
            <span className="text-label">{t("users.avatar")}</span>
            <div className="flex items-center gap-3">
              <Avatar
                // `originalTenantId`, not the derived `tenantId`: the avatar seed
                // must match the user's stored tenant, so a still-tenant-less
                // target keeps the same face here as in the user list rather than
                // borrowing the app bar's selection.
                user={{
                  id: userId,
                  username,
                  tenantId: originalTenantId,
                  avatarUpdatedAt,
                  avatarConfig,
                }}
                size={96}
              />
              {targetIsSuperAdmin && <Badge>{t("users.superAdmin")}</Badge>}
              {ssoLinked && <Badge>{t("users.ssoLinked")}</Badge>}
              {totpEnrolled && <Badge>{t("users.totp.enrolled")}</Badge>}
              {serviceAccount && <Badge>{t("users.serviceAccount")}</Badge>}
            </div>
          </div>

          <FormField htmlFor="username" label={t("common.username")}>
            <ReadOnlyField>{username || EMPTY_VALUE}</ReadOnlyField>
          </FormField>

          <FormField
            htmlFor="firstName"
            label={t("common.firstName")}
            required
            error={errors.firstName?.message}
          >
            {canEdit ? (
              <Input id="firstName" {...register("firstName")} />
            ) : (
              <ReadOnlyField>{getValues("firstName") || EMPTY_VALUE}</ReadOnlyField>
            )}
          </FormField>

          <FormField
            htmlFor="lastName"
            label={t("common.lastName")}
            required
            error={errors.lastName?.message}
          >
            {canEdit ? (
              <Input id="lastName" {...register("lastName")} />
            ) : (
              <ReadOnlyField>{getValues("lastName") || EMPTY_VALUE}</ReadOnlyField>
            )}
          </FormField>

          <FormField
            htmlFor="email"
            label={t("common.email")}
            required
            error={errors.email?.message}
          >
            {canEdit ? (
              <Input
                id="email"
                data-testid="user-email"
                type="email"
                {...register("email", {
                  onChange: (e: React.ChangeEvent<HTMLInputElement>) =>
                    setValue(
                      "emailVerified",
                      e.target.value === savedEmail.address && savedEmail.verified
                    ),
                })}
              />
            ) : (
              <ReadOnlyField>{getValues("email") || EMPTY_VALUE}</ReadOnlyField>
            )}
          </FormField>

          {canEdit && !serviceAccount && (
            <FormField
              htmlFor="password"
              label={t("common.password")}
              error={errors.password?.message}
            >
              <PasswordInput
                id="password"
                placeholder={t("common.savedLeaveEmptyToKeepIt")}
                {...register("password")}
              />
              {/* Resetting your own password does not make you change it again. */}
              {viewer?.id !== userId && (
                <p className="mt-1 text-xs text-on-surface-variant">
                  {t("users.passwordResetSignsOut")}
                </p>
              )}
            </FormField>
          )}

          <RolesField value={roles} onChange={setRoles} readOnly={!canEdit} />

          <InheritedRolesField roles={groupRoles} />

          <InheritedTagsField tagIds={groupTagIds} byId={tagsById} />

          {canJoinGroups && (
            <GroupPicker
              value={groupIds}
              onChange={setGroupIds}
              readOnly={!canEdit}
              initialOptions={groupOptions}
            />
          )}

          {canEdit ? (
            <>
              <Checkbox label={t("common.enabled")} {...register("enabled")} />
              <div className="flex flex-wrap items-center gap-2">
                <Checkbox label={t("users.emailVerified")} {...register("emailVerified")} />
                {canSendVerification && (
                  <Button
                    data-testid="user-send-verification-email"
                    type="button"
                    variant="secondary"
                    disabled={sendVerification.inFlight}
                    status={sendVerification.status}
                    pendingLabel={t("common.sending")}
                    onClick={handleSendVerification}
                  >
                    {t("users.sendVerificationEmail")}
                  </Button>
                )}
              </div>
              {!serviceAccount && (
                <div>
                  <Checkbox
                    label={t("users.totp.enabled")}
                    data-testid="user-totp-enabled"
                    {...register("totpEnabled")}
                  />
                  <p className="px-3 text-xs text-on-surface-variant">{t("users.totp.hint")}</p>
                </div>
              )}
            </>
          ) : (
            <>
              <FormField htmlFor="enabled" label={t("common.enabled")}>
                <ReadOnlyField>{formatFlag(getValues("enabled") ?? false)}</ReadOnlyField>
              </FormField>
              <FormField htmlFor="emailVerified" label={t("users.emailVerified")}>
                <ReadOnlyField>{formatFlag(getValues("emailVerified") ?? false)}</ReadOnlyField>
              </FormField>
              <FormField htmlFor="totpEnabled" label={t("users.totp.enabled")}>
                <ReadOnlyField>{formatFlag(getValues("totpEnabled") ?? false)}</ReadOnlyField>
              </FormField>
            </>
          )}

          {canEdit && tenantMissing && (
            <p className="text-xs text-error">{t("users.selectATenantInTheHeaderBefore2")}</p>
          )}

          <div className="flex gap-2">
            {canEdit && (
              <Button
                data-testid="user-save"
                type="submit"
                variant="primary"
                disabled={save.inFlight || tenantMissing}
                status={save.status}
                pendingLabel={t("common.saving")}
              >
                {t("common.save")}
              </Button>
            )}
            <Button
              data-testid="user-cancel"
              type="button"
              variant="ghost"
              onClick={() => router.push("/users")}
            >
              {canEdit ? t("common.cancel") : t("common.back")}
            </Button>
            {canEdit && (
              <Button
                data-testid="user-delete"
                type="button"
                variant="danger"
                onClick={handleDelete}
                className="ml-auto"
              >
                {t("common.delete")}
              </Button>
            )}
          </div>
        </form>
        {isAdmin && originalTenantId && (
          <div className="mt-6">
            <PersonalAccessTokensSection userId={userId} canIssue={canEdit} />
          </div>
        )}
      </FormLayout>
      <ConfirmDialog
        open={confirmOpen}
        title={t("users.deleteUser")}
        description={t("users.deleteUsername", { username })}
        onConfirm={executeDelete}
        onCancel={() => setConfirmOpen(false)}
      />
      <ConfirmDialog
        open={impersonateConfirmOpen}
        title={t("users.impersonateUser")}
        description={t("users.actAsUsernameYouCanStopAt", { username })}
        confirmLabel={t("users.impersonate")}
        confirmVariant="primary"
        onConfirm={executeImpersonate}
        onCancel={() => setImpersonateConfirmOpen(false)}
      />
    </AdminPageContainer>
  );
}
