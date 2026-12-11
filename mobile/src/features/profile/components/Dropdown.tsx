import React from "react";
import { View, Text, Pressable, StyleSheet } from "../../../shared/theme/native";
import { useAppTheme } from "../../../shared/theme/ThemeContext";
import MaterialCommunityIcons from "../../../shared/theme/Icon";
import { controls } from "../../profile/styles/profile.styles";

export type DropdownItem = { key: string; text: string; selected: boolean; disabled?: boolean; count?: number; onPress: () => void };

export default function Dropdown({
  open, valueText, onToggle, items,
}: { open: boolean; valueText: string; onToggle: () => void; items: DropdownItem[] }) {
  const { isLight } = useAppTheme();
  return (
    <View style={controls.dropdown}>
      <Pressable
        style={controls.dropdownHeader}
        onPress={onToggle}
        android_ripple={{ color: "rgba(255,255,255,0.12)" }}
      >
        <Text style={controls.dropdownValue}>{valueText}</Text>
        <MaterialCommunityIcons name={open ? "chevron-up" : "chevron-down"} size={20} color="#FFFFFF" />
      </Pressable>
      {open && (
        <View style={controls.dropdownList}>
          {items.map((it) => (
            <Pressable key={it.key} accessibilityRole="button" accessibilityLabel={it.text}
              accessibilityValue={it.count === undefined ? undefined : { text: String(it.count) }} accessibilityState={{disabled:!!it.disabled}} disabled={it.disabled}
              style={[controls.dropdownItem,it.disabled && {opacity:0.45}]} onPress={it.onPress}>
              {it.count !== undefined && (
                <View style={[styles.countBadge, isLight && styles.countBadgeLight]}>
                  <Text style={styles.countText} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.6}>
                    {it.count}
                  </Text>
                </View>
              )}
              <Text style={[controls.dropdownItemText, it.count !== undefined && styles.countedLabel]}>{it.text}</Text>
              {it.selected && <MaterialCommunityIcons name="check" size={18} color="#FFFFFF" />}
            </Pressable>
          ))}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  countBadge: {
    width: 30, height: 30, borderRadius: 15, marginRight: 10,
    alignItems: 'center', justifyContent: 'center', flexShrink: 0,
    backgroundColor: 'rgba(255,255,255,0.18)',
  },
  countBadgeLight: { backgroundColor: '#C8DDE1' },
  countText: { color: '#FFFFFF', fontSize: 13, fontWeight: '700', paddingHorizontal: 3 },
  countedLabel: { flex: 1, flexShrink: 1 },
});
