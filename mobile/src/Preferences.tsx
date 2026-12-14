import React, { useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { glasses, type Profile } from './glasses';
import { Button, styles, type Actions } from './ui';

function Choice({ title, choices, value, change, busy }: { busy: boolean; title: string; choices: string[]; value: string; change: (v: string) => void }) {
  return <View style={styles.nameField}><Text style={styles.label}>{title}</Text>
    <View style={styles.choices}>{choices.map(option => <Pressable key={option} accessibilityRole="radio"
      disabled={busy} accessibilityState={{ checked: value === option, disabled: busy }} onPress={() => change(option)}
      style={[styles.choice, value === option && styles.chosen]}><Text style={styles.buttonText}>{option}</Text></Pressable>)}</View>
  </View>;
}

const startingProfile: Profile = { revision: 0, stage: 'High school', language: 'English', goal: 'Understand the example', support: 'Spoken and visual' };

export function Preferences({ current, session, busy, perform, clearError }: Actions & {
  current: Profile | null; session: string; clearError: () => void;
}) {
  const [draftProfile, setDraftProfile] = useState<Profile | null>(null);
  const profile = draftProfile ?? current ?? startingProfile;
  const staleProfile = draftProfile != null && (draftProfile.revision !== (current?.revision ?? 0)
    || (draftProfile.versionToken ?? null) !== (current?.versionToken ?? null));
  const eligible = ['Middle school', 'High school'].includes(profile.stage);
  const editProfile = (field: 'stage' | 'goal' | 'support', value: string) => setDraftProfile({ ...profile, [field]: value });
  return draftProfile || !current ? <>
    {!eligible && <Text style={styles.body}>For ages 13 and up, choose your current school level to save changes.</Text>}
    <Choice busy={busy} title="School level" choices={['Middle school', 'High school']} value={profile.stage} change={v => editProfile('stage', v)} />
    <Choice busy={busy} title="Practice goal" choices={['Understand the example', 'Practise on my own', 'Review later']} value={profile.goal} change={v => editProfile('goal', v)} />
    <Choice busy={busy} title="Preferred support" choices={['Spoken and visual', 'Spoken only', 'Slower speech']} value={profile.support} change={v => editProfile('support', v)} />
    <Text style={styles.body}>Learning language · English for this rehearsal</Text>
    {staleProfile && <>
      <Text style={styles.body}>These preferences changed on another device. Load the current settings to edit them.</Text>
      <Button quiet label="Load current preferences" disabled={busy} action={() => { setDraftProfile(current); clearError(); }} />
    </>}
    <Button label="Save preferences" disabled={busy || staleProfile || !eligible} action={() => void perform(async () => {
      await glasses!.setLearnerProfile(profile.stage, profile.goal, profile.support, profile.revision, profile.versionToken ?? null, session); setDraftProfile(null);
    })} />
  </> : <><Text style={styles.body}>{profile.stage} · {profile.language} · {profile.goal} · {profile.support}</Text>
    <Button quiet label="Edit learner preferences" action={() => setDraftProfile(profile)} /></>;
}
