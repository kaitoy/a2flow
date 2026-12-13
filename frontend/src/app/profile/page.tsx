/** @module ProfilePage — The signed-in user's own profile: identity hero, read-only attributes, language, password, personal access tokens, and the avatar editor. */
"use client";

import { useEffect, useState } from "react";
import { PersonalAccessTokensSection } from "@/components/admin/personal-access-tokens-section";
import { AvatarDialog } from "@/components/profile/AvatarDialog";
import { LanguagePreference } from "@/components/profile/LanguagePreference";
import { PasswordCard } from "@/components/profile/PasswordCard";
import { ProfileDetails } from "@/components/profile/ProfileDetails";
import { ProfileHero } from "@/components/profile/profile-hero";
import { TwoFactorCard } from "@/components/profile/TwoFactorCard";
import { Spinner } from "@/components/ui/spinner";
import { getUserGroupsForUser, type UserGroup } from "@/lib/api";
import { useAppSelector } from "@/store/hooks";

/**
 * Profile page for the signed-in user: an identity hero naming them, their
 * account and access attributes as two read-only cards, and their preferences.
 *
 * Five things are editable: the language in {@link LanguagePreference}, the
 * password in {@link PasswordCard}, two-factor sign-in in
 * {@link TwoFactorCard}, the user's own personal access tokens in
 * {@link PersonalAccessTokensSection} (issuing one only while the tenant
 * allows it), and the avatar by clicking the hero's avatar, which opens
 * {@link AvatarDialog}.
 *
 * The surrounding `ProfileLayout` gates rendering on authentication, so the
 * user is normally present; a spinner covers the brief window before the auth
 * slice is populated.
 */
export default function ProfilePage() {
  const user = useAppSelector((s) => s.auth.user);
  const patsAllowed = useAppSelector((s) => s.auth.userPatsAllowedByTenant ?? false);
  // Membership is not carried on the user record, so it is read through the
  // dedicated sub-resource, same as the admin user detail page. `null` means
  // still loading; a failure falls back to an empty list rather than blocking
  // the rest of the page.
  const [groups, setGroups] = useState<UserGroup[] | null>(null);
  const [avatarOpen, setAvatarOpen] = useState(false);

  useEffect(() => {
    if (!user) return;
    getUserGroupsForUser(user.id)
      .then(setGroups)
      .catch(() => setGroups([]));
  }, [user]);

  if (!user) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner size="lg" />
      </div>
    );
  }

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-6 p-4 sm:p-8">
      <ProfileHero user={user} onEditAvatar={() => setAvatarOpen(true)} />
      <ProfileDetails user={user} groups={groups} />
      <LanguagePreference user={user} />
      <PasswordCard user={user} />
      <TwoFactorCard user={user} />
      {/* A platform-scoped account (a super admin) belongs to no tenant, so it can own no token. */}
      {user.tenantId && <PersonalAccessTokensSection userId={user.id} canIssue={patsAllowed} />}
      <AvatarDialog open={avatarOpen} onClose={() => setAvatarOpen(false)} user={user} />
    </div>
  );
}
