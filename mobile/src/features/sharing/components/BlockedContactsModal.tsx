import React, { useEffect, useRef, useState } from "react";
import { Pressable, Text, View } from "../../../shared/theme/native";
import { useTranslation } from "react-i18next";
import { useContacts } from "../state/ContactsProvider";
import { CONTACT_ERROR_MESSAGES, type ContactsMutationResult } from "../types/contacts.types";
import type { SharingContact } from "../types/sharing.types";
import ContactModalFrame from "./ContactModalFrame";
import { prompts as pr } from "../../profile/styles/profile.styles";
import { sharingStyles as s } from "./SharingUI";

export default function BlockedContactsModal({ visible, onClose, onReport }: {
  visible: boolean; onClose: () => void; onReport: (contact: SharingContact) => void;
}) {
  const { t } = useTranslation();
  const { snapshot, unblockUser, inviteContact, pending } = useContacts();
  const [error, setError] = useState<string | null>(null);
  const revision = useRef(0);
  useEffect(() => { revision.current += 1; setError(null); }, [visible]);
  const perform = async (operation: () => Promise<ContactsMutationResult>) => {
    if (pending) return;
    const request = revision.current;
    setError(null);
    const result = await operation();
    if (request !== revision.current || result.ok || result.reason === "busy" || result.reason === "staleSession") return;
    setError(t(`sharing.errors.${result.reason}`, { defaultValue: CONTACT_ERROR_MESSAGES[result.reason] }));
  };
  const blocked = snapshot?.blockedContacts ?? [];
  return <ContactModalFrame visible={visible} title={t("sharing.safety.blockedTitle")} centerContent onClose={onClose}>
    <Text style={[s.hint, { marginHorizontal: 16, marginBottom: 16 }]}>{t("sharing.safety.blockedHint")}</Text>
    {!blocked.length && <Text style={[s.text, { marginHorizontal: 16 }]}>{t("sharing.safety.blockedEmpty")}</Text>}
    {blocked.map(contact => <View key={contact.id} style={{ marginHorizontal: 16, paddingVertical: 12, gap: 8 }}>
      <Text style={s.text}>{contact.name}</Text>
      <View style={[pr.promptButtonsRow, { paddingHorizontal: 0, flexWrap: "wrap" }]}>
        <Pressable accessibilityRole="button" style={pr.promptBtn} disabled={!!pending} onPress={() => onReport(contact)}>
          <Text style={pr.promptBtnText}>{t("sharing.safety.report")}</Text>
        </Pressable>
        <Pressable accessibilityRole="button" style={pr.promptBtn} disabled={!!pending} onPress={() => { void perform(() => unblockUser(contact.id)); }}>
          <Text style={pr.promptBtnText}>{t("sharing.safety.unblock")}</Text>
        </Pressable>
        <Pressable accessibilityRole="button" style={[pr.promptBtn, pr.promptPrimary]} disabled={!!pending}
          onPress={() => { void perform(() => inviteContact(contact.floversId)); }}>
          <Text style={[pr.promptBtnText, pr.promptPrimaryText]}>{t("sharing.invite.action")}</Text>
        </Pressable>
      </View>
    </View>)}
    {!!error && <Text style={[s.error, { marginHorizontal: 16, marginTop: 12 }]} accessibilityRole="alert">{error}</Text>}
    <View style={[pr.promptButtonsRow, { marginTop: 16 }]}>
      <Pressable accessibilityRole="button" style={pr.promptBtn} disabled={!!pending} onPress={onClose}>
        <Text style={pr.promptBtnText}>{t("sharing.common.close")}</Text>
      </Pressable>
    </View>
  </ContactModalFrame>;
}
