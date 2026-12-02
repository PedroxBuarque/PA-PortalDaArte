import React from "react";
import { StyleSheet, TouchableOpacity, View } from "react-native";
import { useTheme } from "./context/ThemeContext";
import { VLibrasText as Text } from "./accessibility/VLibrasText";

/** Estado "nenhum resultado" das telas que filtram pelo texto da barra de pesquisa do Header. */
export default function SearchNoResults({ query, onClear }: { query: string; onClear: () => void }) {
  const { theme } = useTheme();
  return (
    <View style={styles.box} testID="search-no-results" accessibilityLiveRegion="polite">
      <Text style={[styles.title, { color: theme.textPrimary }]}>Nenhum resultado para “{query.trim()}”</Text>
      <Text style={[styles.text, { color: theme.textSecondary }]}>
        Confira a grafia ou pesquise por nome, estilo, instrumento ou serviço.
      </Text>
      <TouchableOpacity
        onPress={onClear}
        activeOpacity={0.85}
        accessibilityRole="button"
        style={[styles.button, { backgroundColor: theme.accent }]}
      >
        <Text style={[styles.buttonText, { color: theme.onAccent || "#FFFFFF" }]}>Limpar pesquisa</Text>
      </TouchableOpacity>
    </View>
  );
}

const styles = StyleSheet.create({
  box: { alignItems: "center", justifyContent: "center", paddingVertical: 48, paddingHorizontal: 24, gap: 8 },
  title: { fontSize: 18, fontWeight: "700", textAlign: "center" },
  text: { fontSize: 14, textAlign: "center", maxWidth: 420, lineHeight: 21 },
  button: { paddingVertical: 10, paddingHorizontal: 22, borderRadius: 24, marginTop: 10 },
  buttonText: { fontWeight: "700", fontSize: 14 },
});
