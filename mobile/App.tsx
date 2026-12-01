import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, AppState, Linking, PermissionsAndroid, Platform, Pressable, ScrollView, StyleSheet, Switch, Text, TextInput, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';
import { glasses, type Counts, type Status, type Profile } from './src/glasses';

const initial: Status = { registered: false, registering: false, available: false, deviceName: '', display: false,
  camera: false, mic: false, outputs: [], output: '', visuals: true, tutorName: 'EduLens', phase: 'off',
  questions: 0, answers: 0, cues: 0, report: null, selectedReport: null, hasEarlier: false, historyDates: [], recordOpen: false, recordConnected: false, pendingChanges: 0, profile: null, issue: '' };
const phases = { off: 'Hands-free mode off', connecting: 'Connecting to glasses', armed: 'Ready for your question',
  starting: 'Opening the lesson', live: 'Lesson live' };

function Button({ label, action, quiet = false, disabled = false }: {
  label: string; action: () => void; quiet?: boolean; disabled?: boolean;
}) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={action}
    style={({ pressed }) => [styles.button, quiet && styles.secondary, (pressed || disabled) && styles.dim]}>
    <Text style={styles.buttonText}>{label}</Text>
  </Pressable>;
}

function Totals({ value }: { value: Counts }) {
  return <Text style={styles.body}>{value.questions} spoken {value.questions === 1 ? 'turn' : 'turns'} · {value.answers} tutor {value.answers === 1 ? 'reply' : 'replies'} heard · {value.cues} visual {value.cues === 1 ? 'cue' : 'cues'}</Text>;
}

function Choice({ title, choices, value, change }: { title: string; choices: string[]; value: string; change: (v: string) => void }) {
  return <View style={styles.nameField}><Text style={styles.label}>{title}</Text>
    <View style={styles.choices}>{choices.map(option => <Pressable key={option} accessibilityRole="radio"
      accessibilityState={{ checked: value === option }} onPress={() => change(option)}
      style={[styles.choice, value === option && styles.chosen]}><Text style={styles.buttonText}>{option}</Text></Pressable>)}</View>
  </View>;
}

const startingProfile: Profile = { revision: 0, stage: 'High school', language: 'English', goal: 'Understand the example', support: 'Spoken and visual' };

function Companion() {
  const [state, setState] = useState(initial);
  const [recordPanel, setRecordPanel] = useState(false);
  const [key, setKey] = useState('');
  const [draftProfile, setDraftProfile] = useState<Profile | null>(null);
  const [selectedReport, setSelectedReport] = useState<number | null>(null);
  const [browseHistory, setBrowseHistory] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [draftName, setDraftName] = useState<string | null>(null);
  const [invalidName, setInvalidName] = useState<string | null>(null);
  const mounted = useRef(true);
  const revision = useRef(0);
  const locking = useRef(false);
  const askedAboutNotifications = useRef(false);
  const refresh = useCallback(async () => {
    if (!glasses) return;
    const v = ++revision.current;
    const result = await glasses.getStatus(browseHistory, selectedReport);
    if (mounted.current && revision.current === v) setState(result);
  }, [browseHistory, selectedReport]);
  useEffect(() => {
    mounted.current = true;
    const update = () => { void refresh().catch(() => { if (mounted.current) setError('Check the connection in Meta AI.'); }); };
    update();
    const change = glasses?.addListener('onChange', update);
    const fail = glasses?.addListener('onRegistrationError', ({ message }) => { if (mounted.current) setError(message); });
    const app = AppState.addEventListener('change', s => { if (s === 'active') update(); });
    return () => { mounted.current = false; change?.remove(); fail?.remove(); app.remove(); };
  }, [refresh]);

  async function perform(work: () => Promise<unknown>) {
    if (locking.current) return;
    locking.current = true;
    setBusy(true); setError('');
    try { await work(); await refresh(); }
    catch (e) { if (mounted.current) setError(e instanceof Error ? e.message : 'Check your glasses and try again.'); }
    finally { locking.current = false; if (mounted.current) setBusy(false); }
  }

  const active = state.phase !== 'off';
  const tutorName = draftName ?? state.tutorName;
  const exampleName = tutorName.trim().replace(/\s+/g, ' ') || state.tutorName;
  const nameInvalid = !tutorName.trim() || invalidName === tutorName;
  const audioReady = state.outputs.some(output => output.id === state.output);
  const ready = state.available && state.camera && state.mic && audioReady;
  const report = state.selectedReport?.started === selectedReport ? state.selectedReport : state.report;
  const attempts = report?.attempts ?? (report?.check ? [report.check] : []);
  const profile = draftProfile ?? state.profile ?? startingProfile;
  const staleProfile = draftProfile != null && draftProfile.revision !== (state.profile?.revision ?? 0);
  const editProfile = (field: 'stage' | 'goal' | 'support', value: string) => setDraftProfile({ ...profile, [field]: value });
  async function saveTutorName(value: string) {
    const saved = await glasses!.setTutorName(value);
    if (mounted.current) {
      if (saved === null) setInvalidName(value);
      else setDraftName(current => current === value ? saved : current);
    }
    return saved !== null;
  }
  const connect = () => perform(async () => {
    if (Number(Platform.Version) >= 31) {
      const granted = await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.BLUETOOTH_CONNECT);
      if (granted !== PermissionsAndroid.RESULTS.GRANTED) throw new Error('Allow Nearby devices in Android settings to pair the glasses.');
    }
    await glasses?.register();
  });
  return <SafeAreaView style={styles.page}><StatusBar style="light" />
    <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={styles.content}>
      <Text accessibilityRole="header" style={styles.title}>EduLens Companion</Text>
      {!glasses ? <Text style={styles.body}>Open the Android companion build on the paired phone to set up the glasses, check a live lesson and review an activity to try together.</Text> : <>
        <Text accessibilityRole="header" style={styles.heading}>{active ? 'Live monitor' : 'Glasses setup'}</Text>
        {active ? <>
          <Text accessibilityLiveRegion="polite" style={styles.status}>{phases[state.phase]}</Text>
          {state.phase === 'live' && <Totals value={state} />}
          {state.phase === 'armed' && <Text style={styles.body}>Try “{state.tutorName}, why is one half the same as two quarters?” Say “End lesson” to finish.</Text>}
          <Button quiet label="Disable hands-free mode" disabled={busy} action={() => void perform(() => glasses!.setEnabled(false))} />
        </> : !state.registered ? <>
          <Text style={styles.body}>Practise fractions, ratios and equations for ages 13 and up. For this hardware rehearsal, an adult wears the glasses and tries a made-up exercise alone.</Text>
          <Text style={styles.body}>Pair your glasses in Meta AI, then connect them here.</Text>
          <Button label={state.registering ? 'Connecting…' : 'Connect with Meta AI'} disabled={busy || state.registering} action={() => void connect()} />
        </> : !state.available ? <>
          <Text style={styles.body}>Open the arms and put on the paired glasses to continue setup.</Text>
          <Button label="Check connection" disabled={busy} action={() => void perform(refresh)} />
        </> : !state.camera || !state.mic ? <>
          <Text style={styles.body}>The glasses microphone listens for your question. The camera streams the worksheet to the lesson server while the lesson is open.</Text>
          <Button label={!state.camera ? 'Allow glasses camera' : 'Allow glasses microphone'} disabled={busy} action={() => void perform(async () => {
            if (!(await glasses!.allow(!state.camera ? 'camera' : 'mic'))) throw new Error('Permission was declined in Meta AI.');
          })} />
        </> : <>
          <View style={styles.nameField}>
            <Text style={styles.label}>Tutor call name</Text>
            <TextInput accessibilityLabel="Tutor call name" style={styles.nameInput} value={tutorName}
              editable={!busy} autoCapitalize="words" autoCorrect={false} importantForAutofill="no"
              maxLength={40} returnKeyType="done" selectTextOnFocus
              onChangeText={value => { setDraftName(value); setInvalidName(null); }}
              onEndEditing={({ nativeEvent: { text } }) => {
                if (text !== state.tutorName) void saveTutorName(text).catch(() => {
                  if (mounted.current) setError('Could not save the tutor name. Try again.');
                });
              }} />
            {nameInvalid && <Text accessibilityLiveRegion="polite" style={styles.error}>Enter a name you can say, such as Nova or Coach Maya.</Text>}
          </View>
          <Text style={styles.label}>Glasses speakers</Text>
          <Text style={styles.body}>Choose the Bluetooth output for {state.deviceName || 'your connected glasses'}.</Text>
          {state.outputs.map(output => <Button key={output.id} quiet disabled={busy || state.output === output.id}
            label={(state.output === output.id ? 'Selected · ' : '') + output.name}
            action={() => void perform(() => glasses!.configure(output.id, state.visuals))} />)}
          {!state.outputs.length && <Button quiet label="Open Bluetooth settings" action={() => void perform(() => Linking.sendIntent('android.settings.BLUETOOTH_SETTINGS'))} />}
          {state.display && <View style={styles.row}><Text style={styles.label}>In-lens teaching cues</Text>
            <Switch accessibilityLabel="In-lens teaching cues" value={state.visuals} disabled={busy}
              onValueChange={value => void perform(() => glasses!.configure(audioReady ? state.output : '', value))} /></View>}
          <Text style={styles.body}>Try “{exampleName}, why is one half the same as two quarters?” Use your own voice and a made-up page. During a lesson, video streams to EduLens. Guided questions and selected page views go to OpenAI. EduLens checks your practice answer.</Text>
          <Button label="Enable hands-free mode" disabled={busy || !ready || nameInvalid} action={() => void perform(async () => {
            if (!(await saveTutorName(tutorName))) return;
            if (Number(Platform.Version) >= 33 && !askedAboutNotifications.current) {
              askedAboutNotifications.current = true;
              await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS);
            }
            await glasses!.setEnabled(true);
          })} />
        </>}
        {!active && <Button quiet label="Start phone-stand lesson" disabled={busy} action={() => void perform(async () => {
          const camera = await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.CAMERA);
          if (camera !== PermissionsAndroid.RESULTS.GRANTED) throw new Error('Allow the phone camera to show the worksheet.');
          await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.RECORD_AUDIO);
          await glasses!.startPhoneStand();
        })} />}
        {!!(error || state.issue) && <Text accessibilityLiveRegion="polite" style={styles.error}>{error || state.issue}</Text>}
        {report && <View style={styles.report}><Text accessibilityRole="header" style={styles.heading}>{report.started === state.report?.started ? 'Last lesson' : 'Earlier lesson'}</Text>
          <Text style={styles.body}>Home practice · {report.source === 'phone_stand' ? 'Phone stand' : 'Glasses'} · {state.recordOpen ? (report.pending ? 'Waiting to save to learner record' : 'Saved to learner record') : 'Saved on this phone'}</Text>
          {report.practice && <>
            <Text style={styles.label}>Latest topic · {report.practice.topic}</Text>
            {report.guided && <Text style={styles.body}>With help · Heard a guided explanation.</Text>}
            {report.flagged && <Text style={styles.body}>Family correction · This result needs review.</Text>}
            {!report.flagged && attempts.map((attempt, index) => <View key={index} style={styles.nameField}>
              <Text style={styles.label}>Without tutor hints · {attempt.question}</Text>
              <Text style={styles.body}>{{ asked: 'Question offered. No answer recorded.', matched: 'The spoken answer matched.', revisit: 'The spoken answer needs another try.' }[attempt.result]}{attempt.reasoningStatus && ' ' + { valid: 'Explained a matching method.', misconception: 'Method needs another look.', guessed_or_unclear: 'Reasoning was unclear or guessed.' }[attempt.reasoningStatus]}{attempt.elapsedDays != null && ` Retention check after ${attempt.elapsedDays} days.`}</Text>
            </View>)}
            <View style={styles.nameField}><Text style={styles.label}>Next practice</Text>
              <Text style={styles.body}>{report.practice.activity}</Text></View>
          </>}
          <Text style={styles.body}>{new Date(report.started).toLocaleString()} · {report.seconds < 1 ? 'under 1s' : `${report.seconds >= 60 ? Math.floor(report.seconds / 60) + 'm ' : ''}${report.seconds % 60}s`}</Text>
          <Totals value={report} />
          {state.recordOpen && report.check && !report.flagged && <Button quiet label="Mark result for review" disabled={busy}
            action={() => void perform(() => glasses!.flagReport(report.started))} />}
          <Button quiet label="Export this report" disabled={busy} action={() => void perform(() => glasses!.exportReport(report.started))} />
          <Pressable accessibilityRole="button" disabled={busy} style={styles.delete}
            onPress={() => Alert.alert('Delete this lesson report?', state.recordOpen ? 'The report is removed here. The deletion reaches the learner record on the next successful sync.' : 'This removes the saved report from this phone.', [
              { text: 'Keep report', style: 'cancel' },
              { text: 'Delete', style: 'destructive', onPress: () => void perform(() => glasses!.deleteReport(report.started)) },
            ])}><Text style={styles.deleteText}>Delete report</Text></Pressable>
        </View>}
        {state.hasEarlier && <View style={styles.nameField}>
          <Button quiet label={browseHistory ? 'Close lesson history' : 'Browse lesson history'} action={() => setBrowseHistory(!browseHistory)} />
          {browseHistory && state.historyDates.map(date => <Button key={date} quiet label={new Date(date).toLocaleString()} disabled={date === report?.started}
            action={() => { setSelectedReport(date); setBrowseHistory(false); }} />)}
        </View>}
        {!active && <View style={styles.nameField}>
          <Button quiet label={recordPanel ? 'Close record settings' : 'Learner record'} action={() => setRecordPanel(!recordPanel)} />
          {recordPanel && <>
            <Text style={styles.body}>{state.recordOpen
              ? (state.pendingChanges ? `${state.pendingChanges} pending. Only confirmed saves can be restored on another phone.` : 'Confirmed lessons can be restored on another phone with this learner key.')
              : 'Use a separate learner key for each student. Without a key, this phone keeps only the last lesson.'}</Text>
            {!state.recordConnected && <>
              <TextInput accessibilityLabel="Learner key" placeholder="Learner key" placeholderTextColor="#9AA9BF" style={styles.nameInput}
                value={key} secureTextEntry autoCapitalize="none" autoCorrect={false} importantForAutofill="no" maxLength={128} onChangeText={setKey} />
              <Button label="Open and restore record" disabled={busy || !key.trim()} action={() => void perform(async () => {
                await glasses!.openRecord(key); setKey(''); setDraftProfile(null); setSelectedReport(null); setBrowseHistory(false);
              })} />
            </>}
            {state.recordConnected && <>
              <Button quiet label="Sync learner record" disabled={busy} action={() => void perform(() => glasses!.syncRecord())} />
              {draftProfile || !state.profile ? <>
                <Choice title="School level" choices={['Middle school', 'High school']} value={profile.stage} change={v => editProfile('stage', v)} />
                <Choice title="Practice goal" choices={['Understand the example', 'Practise on my own', 'Review later']} value={profile.goal} change={v => editProfile('goal', v)} />
                <Choice title="Preferred support" choices={['Spoken and visual', 'Spoken only', 'Slower speech']} value={profile.support} change={v => editProfile('support', v)} />
                <Text style={styles.body}>Learning language · English for this rehearsal</Text>
                {staleProfile && <>
                  <Text style={styles.body}>These preferences changed on another device. Load the current settings to edit them.</Text>
                  <Button quiet label="Load current preferences" disabled={busy} action={() => { setDraftProfile(state.profile); setError(''); }} />
                </>}
                <Button label="Save preferences" disabled={busy || staleProfile} action={() => void perform(async () => {
                  await glasses!.setLearnerProfile(profile.stage, profile.goal, profile.support, profile.revision); setDraftProfile(null);
                })} />
              </> : <><Text style={styles.body}>{profile.stage} · {profile.language} · {profile.goal} · {profile.support}</Text>
                <Button quiet label="Edit learner preferences" action={() => setDraftProfile(profile)} /></>}
            </>}
            {state.recordOpen && <Button quiet label="Close learner record" disabled={busy} action={() => void perform(async () => {
              await glasses!.closeRecord(); setKey(''); setDraftProfile(null); setSelectedReport(null); setBrowseHistory(false);
            })} />}
          </>}
        </View>}
      </>}
    </ScrollView>
  </SafeAreaView>;
}

export default function App() { return <SafeAreaProvider><Companion /></SafeAreaProvider>; }

const styles = StyleSheet.create({
  page: { flex: 1, backgroundColor: '#0B1120' },
  content: { padding: 24, gap: 15, maxWidth: 600, width: '100%', alignSelf: 'center' },
  title: { color: '#F1F5F9', fontWeight: '700', fontSize: 31, lineHeight: 39, marginBottom: 8 },
  heading: { color: '#EDF2FF', fontWeight: '600', fontSize: 21 }, label: { color: '#EDF2FF', fontWeight: '600', fontSize: 16 },
  nameField: { gap: 6 }, choices: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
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
