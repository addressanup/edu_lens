import React from 'react';
import { StyleSheet, Text } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { colors } from './theme/colors';

export default function App(): React.JSX.Element {
  return (
    <SafeAreaProvider>
      <SafeAreaView style={styles.page}>
        <Text accessibilityRole="header" style={styles.title}>EduLens for parents</Text>
        <Text style={styles.body}>Use the paired Android phone to set up your glasses and check a live lesson. Afterward, open Last lesson to see the latest topic and a practice idea when one is available.</Text>
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  page: { flex: 1, paddingHorizontal: 24, paddingVertical: 56, backgroundColor: colors.neutral.background, alignItems: 'center' },
  title: { fontSize: 28, fontWeight: '700', color: colors.primary.dark, textAlign: 'center' },
  body: { maxWidth: 360, fontSize: 16, lineHeight: 24, color: colors.neutral.text.secondary, textAlign: 'center', marginVertical: 16 },
});
