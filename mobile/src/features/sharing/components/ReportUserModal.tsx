import React, { useEffect, useRef, useState } from "react";
import { Pressable, Text, TextInput, View } from "../../../shared/theme/native";
import { useTranslation } from "react-i18next";
import { newUserReportRequestId } from "../../../api/services/contacts.service";
import type { SharingContact } from "../types/sharing.types";
import { CONTACT_ERROR_MESSAGES, USER_REPORT_REASONS, type UserReportReason } from "../types/contacts.types";
import { useContacts } from "../state/ContactsProvider";
import ContactModalFrame from "./ContactModalFrame";
import Dropdown from "../../profile/components/Dropdown";
import { prompts as pr } from "../../profile/styles/profile.styles";
import { sharingStyles as s } from "./SharingUI";

export default function ReportUserModal({ contact, onClose }: { contact: SharingContact | null; onClose: () => void }) {
  const { t } = useTranslation();
  const { reportUser, pending } = useContacts();
  const [reason, setReason] = useState<UserReportReason | null>(null);
  const [description, setDescription] = useState("");
  const [reasonOpen, setReasonOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestId = useRef("");
  const revision = useRef(0);
  const contactId = contact?.id;
  useEffect(() => {
    revision.current += 1;
    setReason(null); setDescription(""); setReasonOpen(false); setError(null);
    requestId.current = contactId ? newUserReportRequestId() : "";
  }, [contactId]);
  const changed = () => { requestId.current = newUserReportRequestId(); setError(null); };
  const submit = async () => {
    if (!contact || pending) return;
    if (!reason || description.trim().length < 10) { setError(t("sharing.safety.reportInvalid")); return; }
    const request = revision.current;
    const result = await reportUser(contact.id, reason, description.trim(), requestId.current);
    if (request !== revision.current) return;
    if (result.ok) onClose();
    else if (result.reason !== "busy" && result.reason !== "staleSession") {
      setError(t(`sharing.errors.${result.reason}`, { defaultValue: CONTACT_ERROR_MESSAGES[result.reason] }));
    }
  };
  return <ContactModalFrame visible={!!contact} title={t("sharing.safety.report")} centerContent onClose={onClose}>
    {!!contact && <>
      <Text style={[s.text, { marginHorizontal: 16, marginBottom: 16 }]}>{contact.name}</Text>
      <Text style={[s.text, { marginHorizontal: 16, marginBottom: 8 }]}>{t("sharing.safety.reason")}</Text>
      <View style={{ marginHorizontal: 16 }}><Dropdown open={reasonOpen} valueText={reason ? t(`sharing.safety.reasons.${reason}`) : t("sharing.safety.chooseReason")}
        onToggle={() => { if (!pending) setReasonOpen(value => !value); }}
        items={USER_REPORT_REASONS.map(value => ({ key: value, text: t(`sharing.safety.reasons.${value}`), selected: value === reason,
          disabled: !!pending, onPress: () => { setReason(value); setReasonOpen(false); changed(); } }))} /></View>
      <Text style={[s.text, { marginHorizontal: 16, marginTop: 16, marginBottom: 8 }]}>{t("sharing.safety.description")}</Text>
      <TextInput style={[pr.input, { minHeight: 140, textAlignVertical: "top" }]}
        accessibilityLabel={t("sharing.safety.description")} placeholder={t("sharing.safety.placeholder")}
        value={description} onChangeText={value => { setDescription(value); changed(); }}
        multiline maxLength={2000} editable={!pending} />
      <Text style={[s.hint, { marginHorizontal: 16, marginTop: 8 }]}>{t("sharing.safety.reportHint")}</Text>
      {!!error && <Text style={[s.error, { marginHorizontal: 16, marginTop: 12 }]} accessibilityRole="alert">{error}</Text>}
      <View style={[pr.promptButtonsRow, { marginTop: 16, flexWrap: "wrap" }]}>
        <Pressable accessibilityRole="button" disabled={!!pending} style={pr.promptBtn} onPress={onClose}>
          <Text style={pr.promptBtnText}>{t("sharing.common.cancel")}</Text>
        </Pressable>
        <Pressable accessibilityRole="button" disabled={!!pending} onPress={submit}
          style={[pr.promptBtn, pr.promptPrimary, !!pending && { opacity: 0.5 }]}>
          <Text style={[pr.promptBtnText, pr.promptPrimaryText]}>{t("sharing.safety.sendReport")}</Text>
        </Pressable>
      </View>
    </>}
  </ContactModalFrame>;
}
