import React, { useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { styles } from './ui';

export function LessonNotice({ recordOpen, phoneOnly }: { recordOpen: boolean; phoneOnly: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const cameraNotice = phoneOnly
    ? 'Place the phone on a stand with its rear camera facing a made-up worksheet. This phone streams worksheet video to your local EduLens server.'
    : 'Aim the camera at a made-up worksheet. Both lesson modes stream video to your local EduLens server.';
  return <View style={styles.nameField}>
    <Text style={styles.body}>{'For adult rehearsal only. Have another adult observe. Keep people and personal details out of view. ' + cameraNotice +
      ' Guided questions and selected page images go to OpenAI when the model is enabled. EduLens checks independent practice locally.'}</Text>
    <Pressable accessibilityRole="button" accessibilityState={{ expanded }} style={styles.noticeToggle}
      onPress={() => setExpanded(previous => !previous)}>
      <Text style={styles.deleteText}>{expanded ? 'Hide lesson controls and privacy' : 'Lesson controls and privacy'}</Text>
    </Pressable>
    {expanded && <>
      <Text accessibilityRole="header" style={styles.label}>Stopping a lesson</Text>
      <Text style={styles.body}>{phoneOnly
        ? 'Tap End lesson or leave the lesson screen. Check that the phone camera has stopped.'
        : 'On the phone, tap End lesson or leave the lesson screen. With glasses, say “end lesson”. Tap Disable hands-free mode before handing over the phone. Check that the camera has stopped.'}</Text>
      <Text accessibilityRole="header" style={styles.label}>What gets saved</Text>
      <Text style={styles.body}>{recordOpen
        ? 'This phone saves reports and syncs them to your local EduLens server. Keep the learner key private. Pending changes stay on this phone until sync succeeds. Close the record before sharing the phone. Reopen it with the same key to sync remaining changes.'
        : 'With no learner record open, the last guest lesson stays visible on this phone. Starting another guest lesson can replace it.'}</Text>
      <Text style={styles.body}>Reports include lesson times, activity counts and practice results. They leave out images, recordings and question transcripts. Export creates a separate file. Deleting the report leaves that file in place. Remove the export from the folder you chose. Ask the person running the server about copies in backups.</Text>
      <Text accessibilityRole="header" style={styles.label}>If something looks wrong</Text>
      <Text style={styles.body}>Check the lesson time, device and duration. In an open record, choose Mark result for review on the affected practice report. Stop the lesson if capture continues or private content appears. Ask the supervising adult for help.</Text>
    </>}
  </View>;
}
