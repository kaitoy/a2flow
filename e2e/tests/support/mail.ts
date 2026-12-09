import { readdir, readFile } from "node:fs/promises";
import { join } from "node:path";
import { expect } from "e2e";

/** Where e2e/start.sh's SMTP sink saves each message it receives. */
const MAIL_DIR = join(import.meta.dirname, "..", "..", ".e2e", "mail");

/** A message the SMTP sink received. */
export interface Mail {
  /** The raw message: headers, a blank line, then the body. */
  raw: string;
  /** The body with quoted-printable soft line breaks and escapes undone. */
  body: string;
}

/**
 * Waits for a message to `to` and returns the newest one.
 *
 * @param to - The recipient's address.
 * @param timeout - How long to wait, in ms.
 */
export async function waitForMail(to: string, timeout = 30_000): Promise<Mail> {
  let found: Mail | undefined;
  await expect
    .poll(
      async () => {
        const names = await readdir(MAIL_DIR).catch(() => []);
        const ordered = names.sort((a, b) => Number.parseInt(b) - Number.parseInt(a));
        for (const name of ordered) {
          const raw = await readFile(join(MAIL_DIR, name), "utf8");
          if (new RegExp(`^To:.*${escapeRegExp(to)}`, "mi").test(raw)) {
            found = { raw, body: decode(raw.slice(raw.search(/\r?\n\r?\n/))) };
            return true;
          }
        }
        return false;
      },
      { timeout, interval: 500 }
    )
    .toBe(true);
  return found as Mail;
}

/** Undoes quoted-printable encoding; plain text passes through unchanged. */
function decode(text: string): string {
  return text
    .replace(/=\r?\n/g, "")
    .replace(/=([0-9A-F]{2})/g, (_, hex: string) => String.fromCharCode(Number.parseInt(hex, 16)));
}

/**
 * Returns the first link in a message that starts with `prefix`.
 *
 * @param mail - The message.
 * @param prefix - The link's start, such as `http://127.0.0.1:3099/signup/verify`.
 */
export function linkIn(mail: Mail, prefix: string): string {
  const match = mail.body.match(new RegExp(`${escapeRegExp(prefix)}[^\\s"'<>]*`));
  if (!match) throw new Error(`No link starting with ${prefix} in:\n${mail.body}`);
  return match[0];
}

/** Escapes `text` for use as a literal inside a regular expression. */
function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&");
}
