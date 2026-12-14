import React, { useEffect, useRef, useState } from 'react';
import { AccessibilityInfo, Pressable, ScrollView, Text, TextInput, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';
import { glasses } from './src/glasses';
import { Button, styles } from './src/ui';
import { GlassesSetup } from './src/GlassesSetup';
import { PhoneStandLaunch } from './src/PhoneStandLaunch';
import { LessonNotice } from './src/LessonNotice';
import { Preferences } from './src/Preferences';
import { useCompanionStatus } from './src/useCompanionStatus';
import { LessonHistory, LessonReport, ReportRecovery } from './src/Reports';

function LearnerKeyEntry({ busy, open }: { busy: boolean; open: (value: string) => void }) {
  // The draft belongs to this visible field and this learner session.
  const [key, setKey] = useState('');
  return <>
    <TextInput accessibilityLabel="Learner key" placeholder="Learner key" placeholderTextColor="#9AA9BF" style={styles.nameInput}
      value={key} editable={!busy} secureTextEntry autoCapitalize="none" autoCorrect={false} importantForAutofill="no" maxLength={128} onChangeText={setKey} />
    <Button label="Open and restore record" disabled={busy || !key.trim()} action={() => open(key)} />
  </>;
}

function Companion() {
  const [recordPanel, setRecordPanel] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const mounted = useRef(true);
  const { state, lastControls, report, phase, id, browse, select, showHistory, retry, refresh, changeLearner } = useCompanionStatus();
  const historyButton = useRef<React.ComponentRef<typeof Pressable>>(null);
  const historySession = useRef<string | null>(null);
  useEffect(() => {
    if (browse || phase === 'loading' || historySession.current === null) return;
    const frame = requestAnimationFrame(() => {
      if (historySession.current === state?.recordSession && historyButton.current) {
        AccessibilityInfo.sendAccessibilityEvent(historyButton.current, 'focus');
      }
      historySession.current = null;
    });
    return () => cancelAnimationFrame(frame);
  }, [browse, phase, state?.recordSession]);

  const locking = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  async function perform(work: () => Promise<unknown>) {
    if (locking.current) return;
    locking.current = true;
    setBusy(true); setError('');
    try { await work(); }
    catch (e) { if (mounted.current) setError(e instanceof Error ? e.message : 'Try again in the companion.'); }
    finally {
      // A failed upload can still change the pending count or reveal a newer profile.
      if (mounted.current) await refresh();
      locking.current = false;
      if (mounted.current) setBusy(false);
    }
  }

  const active = state?.phoneOnly === false && state.phase !== 'off';
  return <SafeAreaView style={styles.page}><StatusBar style="light" />
    <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={styles.content}>
      <Text accessibilityRole="header" style={styles.title}>EduLens Companion</Text>
      {!glasses && <Text style={styles.body}>Open the Android companion build on your phone to start a lesson or review a report.</Text>}
      {glasses && !state && <>
        {lastControls?.phoneOnly && <Text accessibilityRole="header" style={styles.heading}>Phone-stand rehearsal</Text>}
        {lastControls?.handsFreeActive && <Button quiet label="Disable hands-free mode" disabled={busy}
          action={() => void perform(() => glasses!.setEnabled(false))} />}
        {!browse && (phase === 'failed' ? <>
          <Text accessibilityLiveRegion="assertive" style={styles.error}>{lastControls
            ? 'Couldn’t load the lesson. Check the connection and try again.' : 'Couldn’t load the companion.'}</Text>
          <Button quiet label={lastControls ? 'Retry lesson' : 'Retry companion'} action={retry} />
        </> : <Text accessibilityLiveRegion="polite" style={styles.body}>{lastControls ? 'Loading lesson…' : 'Loading companion…'}</Text>)}
      </>}
      {state && <>
        <Text accessibilityRole="header" style={styles.heading}>{state.phoneOnly ? 'Phone-stand rehearsal' : active ? 'Live monitor' : 'Glasses setup'}</Text>
        {!active && <LessonNotice recordOpen={state.recordOpen} phoneOnly={state.phoneOnly} />}
        {!state.phoneOnly && <GlassesSetup state={state} busy={busy} perform={perform} retry={retry} onError={setError} />}
        {!active && <PhoneStandLaunch primary={state.phoneOnly} busy={busy} perform={perform} />}
        {!!error && <Text accessibilityLiveRegion="polite" style={styles.error}>{error}</Text>}
        {!!state.issue && state.issue !== error && <Text accessibilityLiveRegion="polite" style={styles.error}>{state.issue}</Text>}
        {!browse && phase === 'loading' && <Text accessibilityLiveRegion="polite" style={styles.body}>Loading lesson…</Text>}
        {!browse && phase === 'ready' && id !== null && !report &&
          <Text accessibilityLiveRegion="polite" style={styles.body}>This lesson is no longer available.</Text>}
        {report && <LessonReport key={report.displayVersion} session={state.recordSession} report={report} latest={report.lessonId === state.report?.lessonId}
          recordOpen={state.recordOpen} busy={busy} perform={perform} />}
        {id !== null && !browse && <Button quiet label="Show latest lesson" disabled={busy} action={() => select(null)} />}
        {state.hasEarlier && <Button quiet label="Browse lesson history" buttonRef={historyButton} disabled={busy}
          action={() => { historySession.current = state.recordSession; showHistory(); }} />}
        {phase === 'ready' && !browse && state.unresolved.map(copy =>
          <ReportRecovery key={state.recordSession + copy.lessonId} report={copy} session={state.recordSession}
            busy={busy} perform={perform} />)}
        {!active && <View style={styles.nameField}>
          <Button quiet label={recordPanel ? 'Close record settings' : 'Learner record'} action={() => setRecordPanel(!recordPanel)} />
          {recordPanel && <>
            <Text style={styles.body}>{state.recordOpen
              ? (state.pendingChanges ? `${state.pendingChanges} pending. Only confirmed saves can be restored on another phone.` : 'Confirmed lessons can be restored on another phone with this learner key.')
              : 'Use a separate learner key for each student. Without a key, this phone keeps only the last lesson.'}</Text>
            {!state.recordConnected && <LearnerKeyEntry key={state.recordSession} busy={busy}
              open={value => void perform(() => changeLearner(() => glasses!.openRecord(value)))} />}
            {state.recordConnected && <>
              <Button quiet label="Sync learner record" disabled={busy} action={() => void perform(() => glasses!.syncRecord())} />
              <Preferences key={state.recordSession} session={state.recordSession} current={state.profile} busy={busy} perform={perform} clearError={() => setError('')} />
            </>}
            {state.recordOpen && <>
              <Text style={styles.body}>Before sharing this phone, close the learner record. This hides its reports and keeps pending changes for the next time you open it with the same key.</Text>
              <Button quiet label="Close learner record" disabled={busy} action={() => void perform(() => changeLearner(() => glasses!.closeRecord()))} />
            </>}
          </>}
        </View>}
      </>}
    </ScrollView>
    {browse && <LessonHistory items={state && phase === 'ready' ? state.history : []} phase={phase} retry={retry}
      current={id ?? state?.report?.lessonId} select={select} close={() => select(id)} />}
  </SafeAreaView>;
}

export default function App() { return <SafeAreaProvider><Companion /></SafeAreaProvider>; }
