import React, { useEffect, useRef, useState } from "react";
import { Pressable, Text, View } from "../../../shared/theme/native";
import { useTranslation } from "react-i18next";
import type { SharingContact } from "../types/sharing.types";
import { CONTACT_ERROR_MESSAGES } from "../types/contacts.types";
import { useContacts } from "../state/ContactsProvider";
import ContactModalFrame from "./ContactModalFrame";
import { prompts as pr } from "../../profile/styles/profile.styles";
import { sharingStyles as s } from "./SharingUI";

export default function BlockContactModal({ contact, onClose }: { contact: SharingContact | null; onClose: () => void }) {
  const { t } = useTranslation();
  const { blockUser, pending } = useContacts();
  const [error, setError] = useState<string | null>(null);
  const revision = useRef(0);
  useEffect(() => { revision.current += 1; setError(null); }, [contact?.id]);
  const block = async () => {
    if (!contact || pending) return;
    const request = revision.current;
    const result = await blockUser(contact.id);
    if (request !== revision.current) return;
    if (result.ok) onClose();
    else if (result.reason !== "busy" && result.reason !== "staleSession") {
      setError(t(`sharing.errors.${result.reason}`, { defaultValue: CONTACT_ERROR_MESSAGES[result.reason] }));
    }
  };
  return <ContactModalFrame visible={!!contact} title={t("sharing.safety.blockTitle")} centerContent onClose={onClose}>
    {!!contact && <>
      <Text style={[s.text, { marginHorizontal: 16, marginBottom: 16 }]}>{t("sharing.safety.blockBody", { name: contact.name })}</Text>
      {!!error && <Text style={[s.error, { marginHorizontal: 16 }]} accessibilityRole="alert">{error}</Text>}
      <View style={[pr.promptButtonsRow, { marginTop: 16, flexWrap: "wrap" }]}>
        <Pressable accessibilityRole="button" style={pr.promptBtn} disabled={!!pending} onPress={onClose}>
          <Text style={pr.promptBtnText}>{t("sharing.common.cancel")}</Text>
        </Pressable>
        <Pressable accessibilityRole="button" style={[pr.promptBtn, pr.promptDanger, !!pending && { opacity: 0.5 }]}
          disabled={!!pending} onPress={block}>
          <Text style={[pr.promptBtnText, pr.promptDangerText]}>{t("sharing.safety.block")}</Text>
        </Pressable>
      </View>
    </>}
  </ContactModalFrame>;
}
