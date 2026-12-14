import React, { useLayoutEffect, useRef } from 'react';
import { Alert, FlatList, Modal, Pressable, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { glasses, type Check, type Report, type DisplayedReport, type Status } from './glasses';
import { Button, styles, Totals, type Actions } from './ui';

function details({ started, source, seconds }: { started: number; source?: string; seconds?: number }) {
  return [new Date(started).toLocaleString(), source && (source === 'phone_stand' ? 'Phone stand' : 'Glasses'),
    seconds != null && (seconds < 1 ? 'under 1s' : `${seconds >= 60 ? Math.floor(seconds / 60) + 'm ' : ''}${seconds % 60}s`)]
    .filter(Boolean).join(' · ');
}

// Android alerts may outlive the report component that opened them.
function useCurrentReport() {
  const current = useRef(true);
  useLayoutEffect(() => {
    current.current = true;
    return () => { current.current = false; };
  }, []);
  return current;
}

export function LessonHistory({ items, phase, retry, current, select, close }: {
  phase: 'loading' | 'failed' | 'ready'; retry: () => void;
  items: Status['history']; current: string | undefined; select: (id: string) => void; close: () => void;
}) {
  return <Modal onRequestClose={close}>
    <SafeAreaView style={styles.page}>
      <View style={styles.content}>
        <Text accessibilityRole="header" style={styles.heading}>Lesson history</Text>
        <Button quiet label="Close lesson history" action={close} />
        {phase === 'loading' && <Text accessibilityLiveRegion="polite" style={styles.body}>Loading history…</Text>}
        {phase === 'failed' && <>
          <Text accessibilityLiveRegion="assertive" style={styles.error}>Couldn’t load lesson history.</Text>
          <Button quiet label="Retry history" action={retry} />
        </>}
      </View>
      <FlatList data={items} extraData={current} contentContainerStyle={styles.content} keyExtractor={item => item.id}
        renderItem={({ item, index }) => <Button quiet disabled={current === item.id}
          label={`Lesson ${items.length - index} · ${details(item)}${current === item.id ? ' · Selected' : ''}`}
          action={() => select(item.id)} />} />
    </SafeAreaView>
  </Modal>;
}

function IndependentCheck({ attempt }: { attempt: Check }) {
  const { result, reasoningStatus, comparison, elapsedDays } = attempt;
  const followUp = [
    elapsedDays != null && `Follow-up after ${elapsedDays} ${elapsedDays === 1 ? 'day' : 'days'}.`,
    comparison === 'similar' && 'Similar to the earlier question.',
    comparison === 'different' && 'Different setting or form from the earlier question.',
  ].filter(Boolean).join(' ');
  const method = reasoningStatus ? {
    valid: 'Explained a matching method.',
    misconception: 'Method needs another look.',
    guessed_or_unclear: 'The tutor could not verify the method.',
  }[reasoningStatus] : attempt.responded ? 'A response was recorded. The method was not graded.' : 'No method recorded.';
  return <View style={styles.nameField}>
    <Text style={styles.label}>Without tutor hints · {attempt.question}</Text>
    {followUp !== '' && <Text style={styles.body}>{followUp}</Text>}
    <Text style={styles.body}>{result === 'asked' ? 'Question offered. No answer recorded.'
      : (result === 'matched' ? 'The answer matched. ' : 'The answer needs another try. ') + method}</Text>
  </View>;
}

export function LessonReport({ report, session, latest, recordOpen, busy, perform }: Actions & {
  report: DisplayedReport; session: string; latest: boolean; recordOpen: boolean;
}) {
  const current = useCurrentReport();
  const attempts = report.attempts?.length ? report.attempts : report.check ? [report.check] : [];
  return <View style={styles.report}><Text accessibilityRole="header" style={styles.heading}>{latest ? 'Last lesson' : 'Earlier lesson'}</Text>
    <Text style={styles.body}>Home practice · {recordOpen ? (report.pending ? 'Waiting to save to learner record' : 'Saved to learner record') : 'Saved on this phone'}</Text>
    {report.practice && <Text style={styles.label}>Latest topic · {report.practice.topic}</Text>}
    {report.guided && <Text style={styles.body}>With help · Guided reply received.</Text>}
    {report.flagged ? <Text style={styles.body}>Family correction · This result needs review.</Text>
      : attempts.map((attempt, index) => <IndependentCheck key={index} attempt={attempt} />)}
    {report.practice && !report.flagged && <View style={styles.nameField}><Text style={styles.label}>Try at home</Text>
      <Text style={styles.body}>{report.practice.activity}</Text></View>}
    <Text style={styles.body}>{details(report)}</Text>
    <Totals value={report} />
    {recordOpen && attempts.length > 0 && !report.flagged && <Button quiet label="Mark result for review" hint={details(report)} disabled={busy}
      action={() => void perform(() => glasses!.flagReport(report.lessonId, session, report.displayVersion))} />}
    <Button quiet label="Export this report" hint={details(report)} disabled={busy} action={() => void perform(() => glasses!.exportReport(report.lessonId, session, report.displayVersion))} />
    <Pressable accessibilityRole="button" accessibilityLabel={`Delete report · ${details(report)}`} disabled={busy} style={styles.delete}
      onPress={() => Alert.alert('Delete this lesson report?', details(report) + '\n' + (!recordOpen ? 'This removes the saved report from this phone.'
        : report.lessonId.startsWith('legacy-') ? 'The phone removes its copy. If the original cannot be verified, sync may restore the saved report for review.'
        : 'The report is removed here. The deletion reaches the learner record on the next successful sync.'), [
        { text: 'Keep report', style: 'cancel' },
        { text: 'Delete', style: 'destructive', onPress: () => { if (current.current) void perform(() => glasses!.deleteReport(report.lessonId, session, report.displayVersion)); } },
      ])}><Text style={styles.deleteText}>Delete report</Text></Pressable>
  </View>;
}

export function ReportRecovery({ report, session, busy, perform }: Actions & { report: Report; session: string }) {
  const current = useCurrentReport();
  const resolve = (keep: boolean) => {
    if (current.current) void perform(() => glasses!.resolveReport(report.lessonId, keep, session));
  };
  return <View style={styles.report}>
    <Text accessibilityRole="header" style={styles.heading}>Review a lesson saved on this phone</Text>
    <Text style={styles.body}>{details(report)}</Text>
    {report.practice && <Text style={styles.label}>{report.practice.topic}</Text>}
    <Totals value={report} />
    {report.flagged && <Text style={styles.body}>This result was marked for review.</Text>}
    <Text style={styles.body}>We couldn’t tell whether this is a separate lesson or a copy of one that was deleted.
      It stays on this phone and won’t affect practice while you decide. Keeping it creates a separate report in the learner record.</Text>
    <Button label="Keep as a separate lesson" hint={details(report)} disabled={busy} action={() => resolve(true)} />
    <Button quiet label="Discard this phone copy" hint={details(report)} disabled={busy} action={() => Alert.alert('Discard this phone copy?',
      details(report) + '\nThis permanently removes only the copy awaiting review on this phone.', [
        { text: 'Decide later', style: 'cancel' },
        { text: 'Discard', style: 'destructive', onPress: () => resolve(false) },
      ])} />
  </View>;
}
