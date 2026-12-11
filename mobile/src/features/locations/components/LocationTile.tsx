import FloatingTileMenu from '../../../shared/ui/FloatingTileMenu';
import React, { useCallback } from 'react';
import { useAppTheme } from '../../../shared/theme/ThemeContext';
import {
  View,
  Text,
  Pressable,
  StyleSheet,
} from '../../../shared/theme/native';
import LinearGradient from '../../../shared/theme/Gradient';
import MaterialCommunityIcons from '../../../shared/theme/Icon';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../../app/providers/LanguageProvider';

import { locStyles as s } from '../styles/locations.styles';
import type { PlantLocation } from '../types/locations.types';

type Props = {
  location: PlantLocation;
  isMenuOpen: boolean;
  onPressBody: () => void;
  onPressMenu: () => void;
  onEdit: () => void;
  onShowPlants: () => void;
  onDelete: () => void;
};

// EXACT SAME green tones as AuthCard / Plants / Reminders / Home
const TAB_GREEN_DARK = 'rgba(5, 31, 24, 0.9)';
const TAB_GREEN_LIGHT = 'rgba(16, 80, 63, 0.9)';

export default function LocationTile({
  location,
  isMenuOpen,
  onPressBody,
  onPressMenu,
  onEdit,
  onShowPlants,
  onDelete,
}: Props) {
  const { t } = useTranslation();
  const { isLight } = useAppTheme();
  const { currentLanguage } = useLanguage();

  const tr = useCallback(
    (key: string, fallback?: string, values?: Record<string, unknown>) => {
      void currentLanguage;
      const txt = values ? t(key, values) : t(key);
      const isMissing = !txt || txt === key;

      if (!isMissing) return txt;

      let result = fallback ?? key.split('.').pop() ?? key;

      if (values) {
        Object.entries(values).forEach(([k, v]) => {
          result = result.replace(
            new RegExp(`{{\\s*${k}\\s*}}`, 'g'),
            String(v),
          );
        });
      }

      return result;
    },
    [t, currentLanguage],
  );

  const plantLabel =
    currentLanguage === 'pl'
      ? tr('locations.plantCount.label', 'Liczba roślin: {{count}}', {
          count: location.plantCount,
        })
      : tr('locations.plantCount.label', 'Plant count: {{count}}', {
          count: location.plantCount,
        });

  return (
    <View style={[s.cardWrap, isMenuOpen && s.cardWrapRaised]}>
      {/* Glass background (BlurView -> gradients like Plants) */}
      <View style={s.cardGlass}>
        {/* Base green gradient: light -> dark (AuthCard match) */}
        <LinearGradient
          pointerEvents="none"
          start={{ x: 0, y: 0.5 }}
          end={{ x: 1, y: 0.5 }}
          colors={[TAB_GREEN_LIGHT, TAB_GREEN_DARK]}
          locations={[0, 1]}
          style={[StyleSheet.absoluteFill, { borderRadius: 28 }]}
        />

        {/* Fog highlight (AuthCard/Plants match) */}
        <LinearGradient
          pointerEvents="none"
          start={{ x: 0, y: 0 }}
          end={{ x: 1, y: 1 }}
          colors={[
            'rgba(255, 255, 255, 0.06)',
            'rgba(255, 255, 255, 0.02)',
            'rgba(255, 255, 255, 0.08)',
          ]}
          locations={[0, 0.5, 1]}
          style={StyleSheet.absoluteFill}
        />

        {/* Unified tint + border (keeps your existing look but avoids inner shade) */}
        <View pointerEvents="none" style={s.cardTint} />
        <View pointerEvents="none" style={s.cardBorder} />
      </View>

      <Pressable
        testID={`location-tile-${location.id}`}
        style={s.cardRow}
        onPress={() => {
          onPressBody();
          onPressMenu();
        }}
        android_ripple={{ color: 'rgba(255,255,255,0.08)' }}
      >
        <View style={[s.iconCircle, isLight && { backgroundColor: '#C5E8DD' }]}>
          <MaterialCommunityIcons
            name="map-marker-outline"
            size={20}
            color="#FFFFFF"
          />
        </View>

        <View style={{ flex: 1, paddingRight: 8 }}>
          <Text style={s.locationName} numberOfLines={1}>
            {location.name}
          </Text>
          <Text style={s.plantCount} numberOfLines={1}>
            {plantLabel}
          </Text>
        </View>
      </Pressable>

      {isMenuOpen && (
        <FloatingTileMenu style={s.menuSheet}>
          <Pressable
            style={s.menuItem}
            onPress={onEdit}
            android_ripple={{ color: 'rgba(255,255,255,0.16)' }}
          >
            <MaterialCommunityIcons
              name="pencil-outline"
              size={16}
              color="#FFFFFF"
              style={{ marginRight: 6 }}
            />
            <Text style={s.menuItemText}>
              {tr('locations.menu.edit', 'Edit location')}
            </Text>
          </Pressable>

          <Pressable
            style={s.menuItem}
            onPress={onShowPlants}
            android_ripple={{ color: 'rgba(255,255,255,0.16)' }}
          >
            <MaterialCommunityIcons
              name="flower-outline"
              size={16}
              color="#FFFFFF"
              style={{ marginRight: 6 }}
            />
            <Text style={s.menuItemText}>
              {tr('locations.menu.showPlants', 'Show plants')}
            </Text>
          </Pressable>

          <Pressable
            style={s.menuItem}
            onPress={onDelete}
            android_ripple={{ color: 'rgba(255,107,107,0.18)' }}
          >
            <MaterialCommunityIcons
              name="delete-outline"
              size={16}
              color="#FF6B6B"
              style={{ marginRight: 6 }}
            />
            <Text style={[s.menuItemText, s.menuItemDangerText]}>
              {tr('locations.menu.delete', 'Delete location')}
            </Text>
          </Pressable>
        </FloatingTileMenu>
      )}
    </View>
  );
}
