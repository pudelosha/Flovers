import AppModalFrame from './AppModalFrame';
import React, { useCallback, useMemo, useState } from 'react';
import { View, Text, Pressable, StyleSheet, Platform } from "../theme/native";
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../app/providers/LanguageProvider';

// single source of truth for supported language codes
import { LANGS } from '../../i18n/locales';

type LangOption = { code: string; label: string; flag: string };

type Props = {
  options?: LangOption[];
  bottomOffset?: number;
  rightOffset?: number;
  position?: 'left' | 'right';
};

// Labels/flags (EN/PL are translated; others just appear as selectable options)
const LANG_META: Record<string, { label: string; flag: string }> = {
  en: { label: 'English', flag: '🇬🇧' },
  pl: { label: 'Polski', flag: '🇵🇱' },
  de: { label: 'Deutsch', flag: '🇩🇪' },
  it: { label: 'Italiano', flag: '🇮🇹' },
  fr: { label: 'Français', flag: '🇫🇷' },
  es: { label: 'Español', flag: '🇪🇸' },
  pt: { label: 'Português', flag: '🇵🇹' },
  ar: { label: 'العربية', flag: '🇸🇦' },
  hi: { label: 'हिन्दी', flag: '🇮🇳' },
  zh: { label: '中文', flag: '🇨🇳' },
  ja: { label: '日本語', flag: '🇯🇵' },
  id: { label: 'Bahasa Indonesia', flag: '🇮🇩' },
  ru: { label: 'Русский', flag: '🇷🇺' },
  tr: { label: 'Türkçe', flag: '🇹🇷' },
  ko: { label: '한국어', flag: '🇰🇷' },
};

// Default options are derived from LANGS (no duplication)
const DEFAULT_OPTIONS: LangOption[] = (LANGS as readonly string[]).map(code => {
  const meta = LANG_META[code] ?? { label: code, flag: '🌐' };
  return { code, label: meta.label, flag: meta.flag };
});

export default function LanguageFAB({
  options,
  bottomOffset = 20,
  rightOffset = 20,
  position = 'right',
}: Props) {
  const insets = useSafeAreaInsets();

  // single source of truth for language
  const { currentLanguage, changeLanguage } = useLanguage();

  // i18n (same translation approach as your modals)
  const { t } = useTranslation();
  const tr = useCallback(
    (key: string, fallback?: string, values?: Record<string, unknown>) => {
      void currentLanguage;
      const txt = values ? t(key, values) : t(key);
      if (typeof txt === 'string' && txt && txt !== key) return txt;
      return fallback ?? key.split('.').pop() ?? key;
    },
    [t, currentLanguage],
  );

  const [open, setOpen] = useState(false);

  const LANGS_LOCAL = options?.length ? options : DEFAULT_OPTIONS;

  const current = useMemo(() => {
    const found =
      LANGS_LOCAL.find(l => l.code === currentLanguage) ??
      LANGS_LOCAL.find(l => l.code === currentLanguage?.split('-')?.[0]);
    return (
      found ?? {
        code: currentLanguage || 'en',
        label: currentLanguage || 'en',
        flag: '🌐',
      }
    );
  }, [LANGS_LOCAL, currentLanguage]);

  const horizontalStyle = position === 'left' ? { left: rightOffset } : { right: rightOffset };

  const bottom = Math.max(insets.bottom, 10) + bottomOffset;

  const onPickLanguage = async (lang: string) => {
    try {
      const ok = await changeLanguage(lang);
      if (ok) {
        setOpen(false);
      }
    } catch (e) {
      // keep UI responsive; also helps reveal errors in logs
      console.warn('LanguageFAB: changeLanguage failed', e);
      setOpen(false);
    }
  };

  if (!open) {
    return (
      <View
        pointerEvents="box-none"
        style={[
          StyleSheet.absoluteFill,
          {
            zIndex: 2000,
            elevation: 2000,
          },
        ]}
      >
        <View
          pointerEvents="box-none"
          style={[
            s.wrap,
            horizontalStyle,
            {
              bottom,
              alignItems: 'center',
            },
          ]}
        >
          <Pressable
            onPress={() => setOpen(true)}
            android_ripple={{ color: 'rgba(255,255,255,0.2)', borderless: true }}
            style={s.mainFab}
            accessibilityRole="button"
            testID="language-fab"
            accessibilityLabel={tr('languages.modal.title', 'Language')}
          >
            <Text style={s.flagText}>{current.flag}</Text>
          </Pressable>
        </View>
      </View>
    );
  }

  return (
    <AppModalFrame
      visible
      reserveBottomBar={false}
      title={tr('languages.modal.title', 'Language')}
      onClose={() => setOpen(false)}
      closeLabel={tr('languages.modal.cancel', 'Cancel')}
    >
      <Text style={s.confirmText}>
        {tr('languages.modal.subtitle', 'Select your preferred language')}
      </Text>

      {/* The shared modal scrolls the complete list and its trailing cancel action. */}
      <View testID="language-options" style={s.langScrollWrap}>
        <View style={s.langList}>
          {LANGS_LOCAL.map(opt => {
            const selected =
              opt.code === current.code ||
              opt.code === currentLanguage ||
              opt.code === currentLanguage?.split('-')?.[0];

            return (
              <Pressable
                key={opt.code}
                testID={`language-option-${opt.code}`}
                onPress={() => onPickLanguage(opt.code)}
                style={[s.langRow, selected && s.langRowSelected]}
                android_ripple={{ color: 'rgba(255,255,255,0.12)' }}
                accessibilityRole="button"
              >
                <Text style={s.langFlag}>{opt.flag}</Text>
                <Text style={s.langLabel}>
                  {opt.label} <Text style={s.langCode}>({opt.code})</Text>
                </Text>
                {selected && <Text style={s.langSelectedMark}>✓</Text>}
              </Pressable>
            );
          })}
        </View>
      </View>

      <View style={s.promptButtonsRow}>
        <Pressable
          testID="language-cancel"
          accessibilityRole="button"
          style={s.promptBtn}
          onPress={() => setOpen(false)}
          android_ripple={{ color: 'rgba(255,255,255,0.12)' }}
        >
          <Text style={s.promptBtnText}>{tr('languages.modal.cancel', 'Cancel')}</Text>
        </Pressable>
      </View>
    </AppModalFrame>
  );
}

const s = StyleSheet.create({
  wrap: {
    position: 'absolute',
  },
  mainFab: {
    width: 56,
    height: 56,
    borderRadius: 28,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#0B7285',
    borderWidth: 0,
    borderColor: 'rgba(255,255,255,0.25)',
    ...Platform.select({
      ios: {
        shadowColor: '#000',
        shadowOpacity: 0.25,
        shadowRadius: 10,
        shadowOffset: {
          width: 0,
          height: 6,
        },
      },
      android: {
        elevation: 10,
      },
    }),
  },
  flagText: {
    fontSize: 24,
    lineHeight: 28,
  },
  promptBackdrop: {
    ...StyleSheet.absoluteFillObject,
    backgroundColor: 'rgba(0,0,0,0.6)',
    zIndex: 20,
  },
  promptWrap: {
    ...StyleSheet.absoluteFillObject,
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 21,
    paddingHorizontal: 24,
  },
  promptGlass: {
    ...StyleSheet.absoluteFillObject,
    borderRadius: 28,
    overflow: 'hidden',
  },
  promptInner: {
    width: '100%',
    maxWidth: 520,
    borderRadius: 28,
    overflow: 'hidden',
    position: 'relative',
    backgroundColor: 'transparent',
  },
  promptTitle: {
    color: '#FFFFFF',
    fontWeight: '800',
    fontSize: 18,
    marginBottom: 10,
    paddingHorizontal: 16,
    paddingTop: 16,
  },
  confirmText: {
    color: 'rgba(255,255,255,0.95)',
    paddingHorizontal: 16,
    marginBottom: 12,
    fontWeight: '600',
  },
  langScrollWrap: {
    paddingHorizontal: 16,
    paddingBottom: 6,
  },
  langList: {
    gap: 10,
    paddingBottom: 6,
  },
  langRow: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingVertical: 12,
    paddingHorizontal: 14,
    borderRadius: 16,
    backgroundColor: 'rgba(255,255,255,0.12)',
    borderWidth: 0,
    borderColor: 'rgba(255,255,255,0.16)',
  },
  langRowSelected: {
    backgroundColor: 'rgba(11,114,133,0.30)',
    borderColor: 'rgba(11,114,133,0.75)',
  },
  langFlag: {
    fontSize: 18,
    marginRight: 10,
  },
  langLabel: {
    flex: 1,
    minWidth: 0,
    color: '#FFFFFF',
    fontWeight: '800',
    fontSize: 13,
  },
  langCode: {
    color: 'rgba(255,255,255,0.85)',
    fontWeight: '700',
  },
  langSelectedMark: {
    marginLeft: 'auto',
    color: '#FFFFFF',
    fontWeight: '900',
    fontSize: 14,
  },
  promptButtonsRow: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
    gap: 10,
    paddingHorizontal: 16,
    paddingBottom: 16,
    paddingTop: 10,
  },
  promptBtn: {
    paddingHorizontal: 16,
    paddingVertical: 12,
    borderRadius: 16,
    backgroundColor: 'rgba(255,255,255,0.12)',
  },
  promptBtnText: {
    color: '#FFFFFF',
    fontWeight: '800',
  },
});
