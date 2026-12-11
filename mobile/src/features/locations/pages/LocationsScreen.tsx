import { useRequestGuard } from '../../../shared/hooks/useRequestGuard';
import { ScreenLoadingSpinner } from '../../../shared/ui/HeaderPresentation';
import ListLoadError from '../../../shared/ui/ListLoadError';
import { useHeaderContentReady } from '../../../shared/ui/HeaderPresentation';
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { View, Animated, RefreshControl, StyleSheet, Text, Pressable, Easing, Alert, AnimatedView } from "../../../shared/theme/native";
import { AnimatedFlatList } from "../../../shared/ui/HeaderScrollView";
import { useNavigation, useFocusEffect } from "@react-navigation/native";
import MaterialCommunityIcons from "../../../shared/theme/Icon";
import { useTranslation } from "react-i18next";
import LinearGradient from "../../../shared/theme/Gradient";

import { useLanguage } from "../../../app/providers/LanguageProvider";
import { useSettings } from "../../../app/providers/SettingsProvider";

import GlassHeader from "../../../shared/ui/GlassHeader";
import FAB from "../../../shared/ui/FAB";
import TopSnackbar from "../../../shared/ui/TopSnackbar";

import {
  HEADER_GRADIENT_TINT,
  HEADER_SOLID_FALLBACK,
} from "../../plants/constants/plants.constants";

import { locStyles as s } from "../styles/locations.styles";
import LocationTile from "../components/LocationTile";
import ConfirmDeleteLocationModal from "../components/modals/ConfirmDeleteLocationModal";
import SortLocationsModal, {
  SortDir,
  SortKey,
} from "../components/modals/SortLocationsModal";
import EditLocationModal from "../components/modals/EditLocationModal";

import type { PlantLocation } from "../types/locations.types";
import type { LocationCategory } from "../../create-plant/types/create-plant.types";

import {
  fetchUserLocations,
  createLocation,
  updateLocation,
  deleteLocation,
  type ApiLocation,
} from "../../../api/services/locations.service";

function norm(v?: string | null) {
  return (v || "").toLowerCase().trim();
}

function mapApiToLocation(api: ApiLocation): PlantLocation {
  const count = (api as any).plantCount ?? (api as any).plant_count ?? 0;

  return {
    id: api.id,
    name: api.name,
    plantCount: typeof count === "number" ? count : 0,
    category: api.category as LocationCategory,
  };
}

// Empty-state gradient (match Home / Plants / TaskHistory)
const TAB_GREEN_DARK = "rgba(5, 31, 24, 0.9)";
const TAB_GREEN_LIGHT = "rgba(16, 80, 63, 0.9)";

export default function LocationsScreen() {
  const requestGuard = useRequestGuard();
  const headerReady = useHeaderContentReady();
  const nav = useNavigation<any>();

  const { t } = useTranslation();
  const { currentLanguage } = useLanguage();
  const { settings } = useSettings();

  // Safe t() (treat key-echo as missing)
  const tr = useCallback(
    (key: string, fallback?: string, values?: Record<string, unknown>) => {
      void currentLanguage;
      const txt = values ? t(key, values) : t(key);
      const isMissing = !txt || txt === key;

      if (!isMissing) return txt;

      let result = fallback ?? key.split(".").pop() ?? key;

      if (values) {
        Object.entries(values).forEach(([k, v]) => {
          result = result.replace(new RegExp(`{{\\s*${k}\\s*}}`, "g"), String(v));
        });
      }

      return result;
    },
    [t, currentLanguage]
  );

  const [locations, setLocations] = useState<PlantLocation[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);

  const [menuOpenId, setMenuOpenId] = useState<string | null>(null);
  const [fabCloseSignal, setFabCloseSignal] = useState(0);

  // Toast / snackbar
  const [toastVisible, setToastVisible] = useState(false);
  const [toastMsg, setToastMsg] = useState("");
  const [toastVariant, setToastVariant] =
    useState<"default" | "success" | "error">("default");

  const showToast = (
    message: string,
    variant: "default" | "success" | "error" = "default"
  ) => {
    setToastMsg(message);
    setToastVariant(variant);
    setToastVisible(true);
  };

  const closeFloatingMenus = useCallback(() => {
    setMenuOpenId(null);
    setFabCloseSignal((value) => value + 1);
  }, []);

  const closeFabMenu = useCallback(() => {
    setFabCloseSignal((value) => value + 1);
  }, []);

  const onToggleMenu = useCallback((id: string) => {
    setFabCloseSignal((value) => value + 1);
    setMenuOpenId((curr) => (curr === id ? null : id));
  }, []);

  // Add/Edit Location modal
  const [editOpen, setEditOpen] = useState(false);
  const [editMode, setEditMode] = useState<"create" | "edit">("edit");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingName, setEditingName] = useState<string>("");
  const [editingCategory, setEditingCategory] =
    useState<LocationCategory>("indoor");

  // Confirm delete modal
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [confirmDeleteName, setConfirmDeleteName] = useState<string>("");
  const [confirmDeleteCount, setConfirmDeleteCount] = useState<number>(0);

  // Sort modal + state
  const [sortOpen, setSortOpen] = useState(false);
  const [sortKey, setSortKey] = useState<SortKey>("name");
  const [sortDir, setSortDir] = useState<SortDir>("asc");

  // Hide FAB when any modal is open
  const showFAB = !editOpen && !confirmDeleteId && !sortOpen;

  const [loadError, setLoadError] = useState(false);

  const load = useCallback(async () => {
    const isCurrent = requestGuard.begin();
    try {
      const data = await fetchUserLocations({ auth: true });
      if (!isCurrent()) return;
      setLoadError(false);
      setLocations(data.map(mapApiToLocation));
    } catch (e: any) {
      if (!isCurrent()) return;
      setLoadError(true);
      showToast(
        e?.message ||
          tr("locations.toast.loadFailed", "Failed to load locations"),
        "error"
      );
      setLocations([]);
    }
  }, [tr, requestGuard]);

  useFocusEffect(
    useCallback(() => {
      let mounted = true;
      requestGuard.activate();

      // reset modal/menu state when screen comes into focus
      setEditOpen(false);
      setEditingId(null);
      setEditingName("");
      setEditingCategory("indoor");
      closeFloatingMenus();
      setConfirmDeleteId(null);
      setConfirmDeleteName("");
      setSortOpen(false);

      (async () => {
        setLoading(true);
        setLocations([]); // avoid stale flash
        try {
          await load();
        } finally {
          if (mounted) setLoading(false);
        }
      })();

      return () => {
        mounted = false;
        requestGuard.invalidate();
      };
    }, [closeFloatingMenus, load, requestGuard])
  );

  const onRefresh = async () => {
    setRefreshing(true);
    closeFloatingMenus();
    try {
      await load();
    } finally {
      setRefreshing(false);
    }
  };

  // ---------- SORTED DERIVED LIST ----------
  const derivedLocations = useMemo(() => {
    const result = [...locations];
    result.sort((a, b) => {
      let cmp = 0;

      if (sortKey === "name") {
        cmp = norm(a.name).localeCompare(norm(b.name));
      } else {
        cmp = a.plantCount - b.plantCount;
      }

      return sortDir === "asc" ? cmp : -cmp;
    });
    return result;
  }, [locations, sortKey, sortDir]);

  // ---------- ENTRANCE ANIMATION ----------
  const animMapRef = useRef<Map<string, Animated.Value>>(new Map());
  const getAnimForId = (id: string) => {
    const m = animMapRef.current;
    if (!m.has(id)) m.set(id, new Animated.Value(0));
    return m.get(id)!;
  };

  const primeAnimations = useCallback((ids: string[]) => {
    ids.forEach((id) => {
      const v = getAnimForId(id);
      v.setValue(0);
    });
  }, []);

  const runStaggerIn = useCallback((ids: string[]) => {
    const sequences = ids.map((id, i) => {
      const v = getAnimForId(id);
      return Animated.timing(v, {
        toValue: 1,
        duration: 280,
        easing: Easing.out(Easing.cubic),
        useNativeDriver: true,
        delay: i * 50,
      });
    });
    Animated.stagger(50, sequences).start();
  }, []);

  useEffect(() => {
    if (loading || !headerReady) return;
    const ids = derivedLocations.map((l) => l.id);
    primeAnimations(ids);
    const frameId = requestAnimationFrame(() => runStaggerIn(ids));
    return () => cancelAnimationFrame(frameId);
  }, [loading, headerReady, derivedLocations, derivedLocations.length, primeAnimations, runStaggerIn]);

  // ---------- EMPTY-STATE ANIMATION ----------
  const emptyAnim = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    if (loading || !headerReady) {
      emptyAnim.setValue(0);
      return;
    }

    if (derivedLocations.length === 0) {
      emptyAnim.setValue(0);
      Animated.timing(emptyAnim, {
        toValue: 1,
        duration: 260,
        easing: Easing.out(Easing.cubic),
        useNativeDriver: true,
      }).start();
    } else {
      emptyAnim.setValue(0);
    }
  }, [loading, headerReady, derivedLocations.length, emptyAnim]);

  const emptyTranslateY = emptyAnim.interpolate({
    inputRange: [0, 1],
    outputRange: [10, 0],
  });
  const emptyScale = emptyAnim.interpolate({
    inputRange: [0, 1],
    outputRange: [0.98, 1],
  });
  const emptyOpacity = emptyAnim;

  const openAddLocation = () => {
    closeFloatingMenus();
    setEditingId(null);
    setEditingName("");
    setEditingCategory("indoor");
    setEditMode("create");
    setEditOpen(true);
  };

  const openEditLocation = (loc: PlantLocation) => {
    closeFloatingMenus();
    setEditingId(loc.id);
    setEditingName(loc.name);
    setEditingCategory(loc.category);
    setEditMode("edit");
    setEditOpen(true);
  };

  const askDeleteLocation = (loc: PlantLocation) => {
    closeFloatingMenus();
    setConfirmDeleteId(loc.id);
    setConfirmDeleteName(loc.name);
    setConfirmDeleteCount(loc.plantCount ?? 0);
  };

  const confirmDelete = async () => {
    if (!confirmDeleteId) return;

    if (confirmDeleteCount > 0) {
      showToast(
        tr(
          "locationsModals.confirmDelete.blockedToast",
          "This location can’t be deleted because it has plants assigned. Remove or move those plants first."
        ),
        "error"
      );
      return;
    }

    try {
      await deleteLocation(confirmDeleteId, { auth: true });
      setLocations((prev) => prev.filter((l) => l.id !== confirmDeleteId));
      showToast(tr("locations.toast.deleted", "Location deleted"), "success");
    } catch (e: any) {
      const msg =
        e?.message ||
        tr("locations.toast.deleteFailed", "Could not delete this location.");
      Alert.alert(tr("locations.alert.deleteFailedTitle", "Delete failed"), msg);
    } finally {
      setConfirmDeleteId(null);
      setConfirmDeleteName("");
      setConfirmDeleteCount(0);
    }
  };

  const handleSaveLocation = async (name: string, category: LocationCategory) => {
    try {
      if (editMode === "create") {
        const created = await createLocation({ name, category }, { auth: true });
        const loc = mapApiToLocation(created);
        setLocations((prev) => [...prev, loc]);
        showToast(tr("locations.toast.added", "Location added"), "success");
      } else if (editMode === "edit" && editingId) {
        const updated = await updateLocation(
          editingId,
          { name, category },
          { auth: true }
        );
        const loc = mapApiToLocation(updated);
        setLocations((prev) =>
          prev.map((l) => (l.id === editingId ? loc : l))
        );
        showToast(tr("locations.toast.updated", "Location updated"), "success");
      }
    } catch (e: any) {
      showToast(
        e?.message || tr("locations.toast.saveFailed", "Could not save location"),
        "error"
      );
    } finally {
      setEditOpen(false);
      setEditingId(null);
      setEditingName("");
      setEditingCategory("indoor");
    }
  };

  const openSortModal = () => {
    closeFloatingMenus();
    setSortOpen(true);
  };

  const resetSort = () => {
    setSortKey("name");
    setSortDir("asc");
    setSortOpen(false);
  };

  // Skeleton/loader
  if (loading) {
    return (
      <View style={{ flex: 1 }}>
        <GlassHeader
          title={tr("locations.headerTitle", "Locations")}
          gradientColors={HEADER_GRADIENT_TINT}
          solidFallback={HEADER_SOLID_FALLBACK}
          rightIconName="qrcode-scan"
          onPressRight={() => nav.navigate("Scanner")}
          showSeparator={false}
        />
        <ScreenLoadingSpinner size={56} color="#FFFFFF" />
      </View>
    );
  }

  return (
    <View style={{ flex: 1 }}>
      <GlassHeader
        title={tr("locations.headerTitle", "Locations")}
        gradientColors={HEADER_GRADIENT_TINT}
        solidFallback={HEADER_SOLID_FALLBACK}
        rightIconName="qrcode-scan"
        onPressRight={() => nav.navigate("Scanner")}
        showSeparator={false}
      />

      {menuOpenId && (
        <Pressable onPress={closeFloatingMenus} style={s.backdrop} />
      )}

      <AnimatedFlatList
        style={{ flex: 1 }}
        data={derivedLocations}
        keyExtractor={(l) => l.id}
        renderItem={({ item }) => {
          const v = getAnimForId(item.id);
          const translateY = v.interpolate({
            inputRange: [0, 1],
            outputRange: [14, 0],
          });
          const scale = v.interpolate({
            inputRange: [0, 1],
            outputRange: [0.98, 1],
          });
          const opacity = v;

          const isOpen = menuOpenId === item.id;

          return (
            <AnimatedView
              style={[
                { opacity, transform: [{ translateY }, { scale }] },
                isOpen && { zIndex: 50, elevation: 50 },
              ]}
            >
              <LocationTile
                location={item}
                isMenuOpen={isOpen}
                onPressBody={closeFabMenu}
                onPressMenu={() => onToggleMenu(item.id)}
                onEdit={() => openEditLocation(item)}
                onShowPlants={() => {
                  closeFloatingMenus();
                  nav.navigate("Plants", { locationFilter: { name: item.name } });
                }}
                onDelete={() => askDeleteLocation(item)}
              />
            </AnimatedView>
          );
        }}
        ListHeaderComponent={() => <View style={{ height: 0 }} />}
        ListFooterComponent={() => <View style={{ height: 200 }} />}
        contentContainerStyle={s.listContent}
        ItemSeparatorComponent={() => <View style={{ height: 12 }} />}
        showsVerticalScrollIndicator={false}
        onScrollBeginDrag={closeFloatingMenus}
        refreshControl={
          <RefreshControl refreshing={refreshing} onRefresh={onRefresh} />
        }
        ListEmptyComponent={() => loadError ? <ListLoadError message={tr("locations.toast.loadFailed", "Failed to load locations")} onRetry={() => void onRefresh()} /> : (
          <AnimatedView
            style={[
              s.emptyWrap,
              {
                opacity: emptyOpacity,
                transform: [{ translateY: emptyTranslateY }, { scale: emptyScale }],
              },
            ]}
          >
            <View style={s.emptyGlass}>
              <LinearGradient
                pointerEvents="none"
                start={{ x: 0, y: 0.5 }}
                end={{ x: 1, y: 0.5 }}
                colors={[TAB_GREEN_LIGHT, TAB_GREEN_DARK]}
                locations={[0, 1]}
                style={StyleSheet.absoluteFill}
              />
              <LinearGradient
                pointerEvents="none"
                start={{ x: 0, y: 0 }}
                end={{ x: 1, y: 1 }}
                colors={[
                  "rgba(255, 255, 255, 0.06)",
                  "rgba(255, 255, 255, 0.02)",
                  "rgba(255, 255, 255, 0.08)",
                ]}
                locations={[0, 0.5, 1]}
                style={StyleSheet.absoluteFill}
              />

              <View pointerEvents="none" style={s.emptyTint} />
              <View pointerEvents="none" style={s.emptyBorder} />

              <View style={s.emptyInner}>
                <MaterialCommunityIcons
                  name="map-marker-outline"
                  size={26}
                  color="#FFFFFF"
                  style={{ marginBottom: 10 }}
                />
                <Text style={s.emptyTitle}>
                  {tr("locations.empty.title", "No locations yet")}
                </Text>
                <View style={s.emptyDescBox}>
                  <Text style={s.emptyText}>
                    {tr(
                      "locations.empty.description",
                      "Locations appear automatically when you assign them to your plants.\n\nEdit a plant and set its location to start grouping plants by rooms or areas."
                    )}
                  </Text>
                </View>
              </View>
            </View>
          </AnimatedView>
        )}
      />

      {showFAB && (
        <View
          onStartShouldSetResponderCapture={() => {
            setMenuOpenId(null);
            return false;
          }}
        >
          <FAB
            bottomOffset={92}
            position={settings.fabPosition}
            closeSignal={fabCloseSignal}
            onInteraction={() => setMenuOpenId(null)}
            actions={[
              {
                key: "add",
                icon: "plus",
                label: tr("locations.fab.add", "Add location"),
                onPress: openAddLocation,
              },
              {
                key: "sort",
                icon: "sort",
                label: tr("locations.fab.sort", "Sort"),
                onPress: openSortModal,
              },
            ]}
          />
        </View>
      )}

      <EditLocationModal
        visible={editOpen}
        mode={editMode}
        initialName={editingName}
        initialCategory={editingCategory}
        onCancel={() => {
          setEditOpen(false);
          setEditingId(null);
          setEditingName("");
          setEditingCategory("indoor");
        }}
        onSave={handleSaveLocation}
      />

      <ConfirmDeleteLocationModal
        visible={!!confirmDeleteId}
        name={confirmDeleteName}
        plantCount={confirmDeleteCount}
        onCancel={() => {
          setConfirmDeleteId(null);
          setConfirmDeleteName("");
          setConfirmDeleteCount(0);
        }}
        onConfirm={confirmDelete}
      />

      <SortLocationsModal
        visible={sortOpen}
        sortKey={sortKey}
        sortDir={sortDir}
        onCancel={() => setSortOpen(false)}
        onApply={(key, dir) => {
          setSortKey(key);
          setSortDir(dir);
          setSortOpen(false);
        }}
        onReset={resetSort}
      />

      <TopSnackbar
        visible={toastVisible}
        message={toastMsg}
        variant={toastVariant}
        onDismiss={() => setToastVisible(false)}
      />
    </View>
  );
}
