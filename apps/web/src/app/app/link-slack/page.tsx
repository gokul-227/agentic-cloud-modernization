"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Button, Card, ErrorNotice, Loading, PageHeader } from "@/components/ui";
import { api, session } from "@/lib/api";
import { useMe } from "@/lib/hooks";
import { linkTokenOrg, type SlackUserLink } from "@/lib/slack";

// Sign-in is enforced by the /app layout; the token comes from the bot's direct message.
function LinkSlack() {
  const token = useSearchParams().get("token") ?? "";
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<SlackUserLink | null>(null);
  const org = linkTokenOrg(token);
  const membership = me?.memberships.find((m) => m.organization.id === org);

  if (!token || !org) {
    return <p className="text-sm text-red-700 dark:text-red-300">This link is incomplete. Ask the Slack bot for a new one (say <code>link</code>).</p>;
  }
  if (me && !membership) {
    return (
      <p className="text-sm text-red-700 dark:text-red-300">
        This link is for an organization you are not a member of. Sign in with the account that belongs to it, or ask an admin to invite you.
      </p>
    );
  }
  if (done) {
    return (
      <div className="space-y-2 text-sm">
        <p className="rounded-md bg-emerald-50 p-3 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200">
          Linked Slack user <code>{done.slack_user_id}</code>{done.workspace ? ` in ${done.workspace}` : ""}. Go back to Slack and try your command again.
        </p>
        <Link className="text-brand-600 hover:underline" href="/app/integrations/">Manage your Slack link</Link>
      </div>
    );
  }
  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      if (session.org() !== org) {
        session.setOrg(org);
        qc.clear();
      }
      setDone(await api<SlackUserLink>("/api/v1/integrations/slack/link", { body: { token } }));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-4 text-sm">
      <p>
        Link your Slack account to <strong>{me?.display_name}</strong> in <strong>{membership?.organization.name}</strong>?
        The bot will then act with your permissions in this organization.
      </p>
      <ErrorNotice error={error} />
      <Button onClick={confirm} loading={busy}>Link Slack account</Button>
    </div>
  );
}

export default function LinkSlackPage() {
  return (
    <>
      <PageHeader title="Link your Slack account" />
      <Card>
        <Suspense fallback={<Loading />}>
          <LinkSlack />
        </Suspense>
      </Card>
    </>
  );
}
