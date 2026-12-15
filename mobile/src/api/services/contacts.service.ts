import { ApiError, request } from "../client";
import type { ContactsErrorCode, ContactsSnapshot, UserReportReason } from "../../features/sharing/types/contacts.types";
import type { ContactInvitation, SharingContact } from "../../features/sharing/types/sharing.types";

export class ContactsServiceError extends Error {
  constructor(public reason: ContactsErrorCode, public snapshot?: ContactsSnapshot) {
    super(reason);
    this.name = "ContactsServiceError";
  }
}

const errorCodes: ContactsErrorCode[] = ["invalid", "notFound", "self", "alreadyContact", "alreadyPending", "alreadyRegistered", "throttled", "unavailable", "invitationUnavailable"];

export function contactsErrorCode(error: unknown): ContactsErrorCode {
  if (error instanceof ContactsServiceError) return error.reason;
  if (error instanceof ApiError) {
    if (error.status === 429) return "throttled";
    if (errorCodes.includes(error.body?.code)) return error.body.code;
  }
  return "unavailable";
}

function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new ContactsServiceError("unavailable");
  return value as Record<string, unknown>;
}

function person(value: unknown): SharingContact {
  const item = record(value);
  if (typeof item.id !== "string" || !item.id || typeof item.name !== "string" ||
      typeof item.email !== "string" || typeof item.flovers_id !== "string" ||
      !/^FL-[A-F0-9]{32}$/i.test(item.flovers_id)) throw new ContactsServiceError("unavailable");
  return { id: item.id, name: item.name, email: item.email, floversId: item.flovers_id };
}

export function parseContactsSnapshot(response: unknown): ContactsSnapshot {
  const envelope = record(response);
  if (envelope.status !== "success") throw new ContactsServiceError("unavailable");
  const data = record(envelope.data);
  if (!Array.isArray(data.contacts) || !Array.isArray(data.invitations)) throw new ContactsServiceError("unavailable");
  const contacts = data.contacts.map(person);
  if (data.blocked_contacts !== undefined && !Array.isArray(data.blocked_contacts)) throw new ContactsServiceError("unavailable");
  const blockedContacts = Array.isArray(data.blocked_contacts) ? data.blocked_contacts.map(person) : [];
  const invitations: ContactInvitation[] = data.invitations.map((raw) => {
    const item = record(raw);
    if (typeof item.id !== "string" || !item.id || (item.direction !== "incoming" && item.direction !== "outgoing")) {
      throw new ContactsServiceError("unavailable");
    }
    return { id: item.id, contact: person(item.contact), direction: item.direction };
  });
  const counts = record(data.counts);
  const incoming = invitations.filter((invitation) => invitation.direction === "incoming").length;
  const outgoing = invitations.length - incoming;
  if (counts.contacts !== contacts.length || counts.incoming !== incoming || counts.outgoing !== outgoing) {
    throw new ContactsServiceError("unavailable");
  }
  if (data.email_invitations !== undefined) {
    if (!Array.isArray(data.email_invitations)) throw new ContactsServiceError("unavailable");
    for (const raw of data.email_invitations) {
      const item = record(raw);
      if (typeof item.id !== "string" || !item.id || typeof item.email !== "string" || !item.email.includes("@") || !isContactIdentifier(item.email)) {
        throw new ContactsServiceError("unavailable");
      }
      invitations.push({ id: `email:${item.id}`, direction: "outgoing", awaitingRegistration: true,
        contact: { id: `email:${item.id}`, name: item.email, email: "", floversId: "" } });
    }
  }
  return {
    currentUser: person(data.current_user), contacts, invitations, blockedContacts,
    counts: { contacts: contacts.length, incoming, outgoing: invitations.length - incoming },
  };
}

async function contactsRequest(path: string, method: "GET" | "POST" | "PATCH" | "DELETE", body?: unknown, timeoutMs?: number) {
  try {
    return parseContactsSnapshot(await request<unknown>(path, method, body, timeoutMs ? { auth: true, timeoutMs } : { auth: true }));
  } catch (error) {
    if (error instanceof ApiError && error.body?.code === "invitationUnavailable" && error.body?.data) {
      throw new ContactsServiceError("invitationUnavailable", parseContactsSnapshot({ status: "success", data: error.body.data }));
    }
    throw new ContactsServiceError(contactsErrorCode(error));
  }
}

export function isContactIdentifier(value: string) {
  const identifier = value.trim();
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(identifier) || /^FL[A-F0-9]{32}$/i.test(identifier.replace(/-/g, ""));
}

export const fetchContacts = () => contactsRequest("/contacts/", "GET");
export const sendContactInvitation = (identifier: string) => contactsRequest("/contacts/invitations/", "POST", { identifier: identifier.trim() });
export const acceptContactInvitation = (id: string) => contactsRequest(`/contacts/invitations/${encodeURIComponent(id)}/accept/`, "POST", {});
export const dismissContactInvitation = (id: string) => id.startsWith("email:")
  ? contactsRequest(`/contacts/email-invitations/${encodeURIComponent(id.slice(6))}/`, "DELETE")
  : contactsRequest(`/contacts/invitations/${encodeURIComponent(id)}/`, "DELETE");
export const sendEmailInvitation = (email: string, language: string) => contactsRequest("/contacts/email-invitations/", "POST", { email: email.trim(), language }, 60000);
export const renameContact = (id: string, name: string) => contactsRequest(`/contacts/${encodeURIComponent(id)}/`, "PATCH", { name: name.trim() });
export const deleteContact = (id: string) => contactsRequest(`/contacts/${encodeURIComponent(id)}/`, "DELETE");
export const blockContact = (id: string) => contactsRequest(`/contacts/${encodeURIComponent(id)}/block/`, "POST", {});
export const unblockContact = (id: string) => contactsRequest(`/contacts/${encodeURIComponent(id)}/block/`, "DELETE");

export function newUserReportRequestId(): string {
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, character => {
    const value = Math.floor(Math.random() * 16);
    return (character === "x" ? value : (value & 3) | 8).toString(16);
  });
}

export async function reportContact(id: string, reason: UserReportReason, description: string, requestId: string): Promise<void> {
  try {
    const envelope = record(await request<unknown>(`/contacts/${encodeURIComponent(id)}/reports/`, "POST",
      { reason, description: description.trim(), request_id: requestId }, { auth: true }));
    const data = record(envelope.data);
    if (envelope.status !== "success" || data.status !== "received" || typeof data.id !== "string") {
      throw new ContactsServiceError("unavailable");
    }
  } catch (error) {
    throw new ContactsServiceError(contactsErrorCode(error));
  }
}
