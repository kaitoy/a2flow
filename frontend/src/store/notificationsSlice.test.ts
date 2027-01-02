import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import type { Notification } from "@/lib/api";
import reducer, {
  markAllReadLocal,
  markReadLocal,
  notificationsError,
  notificationsLoading,
  removeLocal,
  setNotifications,
} from "./notificationsSlice";

/** Build a Notification fixture. */
function makeNotification(id: string, read: boolean): Notification {
  return {
    id,
    tenantId: "tenant-1",
    userId: "user-1",
    type: "approval_request",
    title: "Plan ready for approval",
    body: null,
    workflowExecutionId: "execution-1",
    read,
    createdAt: "2026-01-01T00:00:00Z",
    updatedAt: "2026-01-01T00:00:00Z",
    createdBy: "",
    updatedBy: "",
  };
}

/** A fetched page of read and unread notifications. */
const page = fc
  .array(fc.boolean(), { maxLength: 6 })
  .map((flags) => flags.map((read, i) => makeNotification(`n${i}`, read)));

/** The id of a notification that may or may not be on the page. */
const someId = fc.nat(7).map((i) => `n${i}`);

/** Anything the slice reacts to. */
const action = fc.oneof(
  page.map(setNotifications),
  someId.map(markReadLocal),
  someId.map(removeLocal),
  fc.constantFrom(markAllReadLocal(), notificationsLoading(), notificationsError())
);

/** The state right after a page was fetched. */
const fetched = page.map((items) => reducer(undefined, setNotifications(items)));

describe("notificationsSlice", () => {
  it("keeps the unread count equal to the unread items, whatever happens", () =>
    fc.assert(
      fc.property(fc.array(action), (actions) => {
        let state = reducer(undefined, { type: "@@INIT" });
        for (const next of actions) {
          state = reducer(state, next);
          expect(state.unreadCount).toBe(state.items.filter((n) => !n.read).length);
        }
      })
    ));

  it("holds exactly the fetched page and is idle again", () =>
    fc.assert(
      fc.property(page, (items) => {
        const loading = reducer(undefined, notificationsLoading());
        expect(reducer(loading, setNotifications(items))).toMatchObject({ items, status: "idle" });
      })
    ));

  it("marks read or removes only the notification named", () =>
    fc.assert(
      fc.property(fetched, someId, (state, id) => {
        expect(reducer(state, markReadLocal(id)).items).toEqual(
          state.items.map((n) => (n.id === id ? { ...n, read: true } : n))
        );
        expect(reducer(state, removeLocal(id)).items).toEqual(
          state.items.filter((n) => n.id !== id)
        );
      })
    ));

  it("marks every notification read", () =>
    fc.assert(
      fc.property(fetched, (state) => {
        expect(reducer(state, markAllReadLocal()).items).toEqual(
          state.items.map((n) => ({ ...n, read: true }))
        );
      })
    ));

  it("tracks loading and error status without dropping items", () =>
    fc.assert(
      fc.property(fetched, (state) => {
        expect(reducer(state, notificationsLoading())).toEqual({ ...state, status: "loading" });
        expect(reducer(state, notificationsError())).toEqual({ ...state, status: "error" });
      })
    ));
});
