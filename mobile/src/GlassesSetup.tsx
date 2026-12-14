import React, { useEffect, useRef, useState } from 'react';
import { Linking, PermissionsAndroid, Platform, Switch, Text, TextInput, View } from 'react-native';
import { glasses, type Status } from './glasses';
import { Button, styles, Totals, type Actions } from './ui';

const phases = { off: 'Hands-free mode off', connecting: 'Connecting to glasses', armed: 'Ready for your question',
  starting: 'Opening the lesson', live: 'Lesson live', paused: 'Lesson paused · Camera off. Say “End lesson” to finish.' };

type Props = Actions & { state: Status; retry: () => void; onError: (message: string) => void };

export function GlassesSetup({ state, busy, perform, retry, onError }: Props) {
  const [draftName, setDraftName] = useState<string | null>(null);
  const [invalidName, setInvalidName] = useState<string | null>(null);
  const askedAboutNotifications = useRef(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    const fail = glasses?.addListener('onRegistrationError', ({ message }) => onError(message));
    return () => { mounted.current = false; fail?.remove(); };
  }, [onError]);

  const active = state.phase !== 'off';
  const tutorName = draftName ?? state.tutorName;
  const exampleName = tutorName.trim().replace(/\s+/g, ' ') || state.tutorName;
  const nameInvalid = !tutorName.trim() || invalidName === tutorName;
  const audioReady = state.outputs.some(output => output.id === state.output);
  const ready = state.available && state.camera && state.mic && audioReady;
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
  return active ? <>
    <Text accessibilityLiveRegion="polite" style={styles.status}>{phases[state.phase]}</Text>
    {state.phase === 'live' && <Totals value={state} />}
    {state.phase === 'armed' && <Text style={styles.body}>Try “{state.tutorName}, why is one half the same as two quarters?” Standby ends after five minutes of inactivity.</Text>}
    <Button quiet label="Disable hands-free mode" disabled={busy} action={() => void perform(() => glasses!.setEnabled(false))} />
  </> : !state.registered ? <>
    <Text style={styles.body}>Pair your glasses in Meta AI, then connect them here.</Text>
    <Button label={state.registering ? 'Connecting…' : 'Connect with Meta AI'} disabled={busy || state.registering} action={() => void connect()} />
  </> : !state.available ? <>
    <Text style={styles.body}>Open the arms and put on the paired glasses to continue setup.</Text>
    <Button label="Check connection" disabled={busy} action={retry} />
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
            if (mounted.current) onError('Could not save the tutor name. Try again.');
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
    <Text style={styles.body}>Try “{exampleName}, why is one half the same as two quarters?” Use your own voice and a made-up page.</Text>
    <Button label="Enable hands-free mode" disabled={busy || !ready || nameInvalid} action={() => void perform(async () => {
      if (!(await saveTutorName(tutorName))) return;
      if (Number(Platform.Version) >= 33 && !askedAboutNotifications.current) {
        askedAboutNotifications.current = true;
        await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS);
      }
      await glasses!.setEnabled(true);
    })} />
  </>;
}
