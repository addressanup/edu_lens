import React from 'react';
import { Pressable, StyleSheet, Text } from 'react-native';
import type { Counts } from './glasses';

export type Actions = { busy: boolean; perform: (task: () => Promise<unknown>) => Promise<void> };

export function Button({ label, action, quiet = false, disabled = false, buttonRef, hint }: {
  buttonRef?: React.Ref<React.ComponentRef<typeof Pressable>>; hint?: string;
  label: string; action: () => void; quiet?: boolean; disabled?: boolean;
}) {
  return <Pressable ref={buttonRef} accessibilityLabel={label} accessibilityHint={hint}
    accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={action}
    style={({ pressed }) => [styles.button, quiet && styles.secondary, (pressed || disabled) && styles.dim]}>
    <Text style={styles.buttonText}>{label}</Text>
  </Pressable>;
}

export function Totals({ value }: { value: Counts }) {
  const { questions, answers, displayed, heard, cues } = value;
  const counts = [
    `${questions} learner ${questions === 1 ? 'turn' : 'turns'}`,
    `${answers} tutor ${answers === 1 ? 'reply' : 'replies'}`,
    displayed != null && displayed > 0 && `${displayed} shown`,
    heard != null && `${heard} played in full`,
    `${cues} visual ${cues === 1 ? 'cue' : 'cues'}`,
  ];
  return <Text style={styles.body}>{counts.filter(Boolean).join(' · ')}</Text>;
}

export const styles = StyleSheet.create({
  page: { flex: 1, backgroundColor: '#0B1120' },
  content: { padding: 24, gap: 15, maxWidth: 600, width: '100%', alignSelf: 'center' },
  title: { color: '#F1F5F9', fontWeight: '700', fontSize: 31, lineHeight: 39, marginBottom: 8 },
  heading: { color: '#EDF2FF', fontWeight: '600', fontSize: 21 }, label: { color: '#EDF2FF', fontWeight: '600', fontSize: 16 },
  nameField: { gap: 6 }, choices: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  noticeToggle: { minHeight: 48, alignSelf: 'flex-start', justifyContent: 'center' },
  choice: { minHeight: 48, justifyContent: 'center', paddingHorizontal: 12, borderRadius: 8, backgroundColor: '#25324E' },
  chosen: { backgroundColor: '#4942BC' },
  nameInput: { color: '#F1F5F9', backgroundColor: '#151E31', borderColor: '#53627B', borderWidth: 1,
    borderRadius: 8, minHeight: 48, paddingHorizontal: 12, fontSize: 17 },
  body: { color: '#B8C5D8', fontSize: 16, lineHeight: 24 }, status: { color: '#D9E2F4', fontSize: 17, lineHeight: 24 },
  button: { alignSelf: 'flex-start', backgroundColor: '#4F46E5', borderRadius: 10, minHeight: 48, justifyContent: 'center', paddingHorizontal: 16, paddingVertical: 12 },
  buttonText: { color: '#FFF', fontWeight: '600', fontSize: 16 }, secondary: { backgroundColor: '#25324E' }, dim: { opacity: 0.6 },
  report: { borderTopWidth: 1, borderColor: '#35435A', marginTop: 8, paddingTop: 22, gap: 10 },
  delete: { alignSelf: 'flex-start', minHeight: 48, justifyContent: 'center' }, deleteText: { color: '#C2CEFF', fontSize: 16, textDecorationLine: 'underline' },
  row: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 }, error: { color: '#FFB6B6', fontSize: 15, lineHeight: 22 },
});
