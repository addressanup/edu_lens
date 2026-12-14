import React from 'react';
import { AccessibilityInfo, Alert, Linking, PermissionsAndroid } from 'react-native';
import { act, fireEvent, render, screen } from '@testing-library/react-native';
import App from '../App';
import { glasses } from '../src/glasses';

// Any case can be the first render when run alone. A cold Linux worker may
// spend over 10s loading React Native. The tests still control every reply.
jest.setTimeout(30_000);

jest.mock('expo-status-bar', () => ({ StatusBar: () => null }));
jest.mock('react-native-safe-area-context', () => ({ SafeAreaProvider: 'View', SafeAreaView: 'View' }));
jest.mock('../src/glasses', () => ({
  glasses: {
    setEnabled: jest.fn(), setTutorName: jest.fn(), startPhoneStand: jest.fn(), getStatus: jest.fn(), addListener: jest.fn(), deleteReport: jest.fn(), exportReport: jest.fn(),
    flagReport: jest.fn(), resolveReport: jest.fn(), setLearnerProfile: jest.fn(), openRecord: jest.fn(), closeRecord: jest.fn(),
  },
}));

const lesson = (id, seconds) => ({
  lessonId: id, displayVersion: id + seconds, started: 1700000000000, seconds, source: 'phone_stand',
  practice: { topic: 'Topic ' + id, activity: 'Try another example' },
  check: { result: 'matched', question: 'One half' }, questions: 1, answers: 1, cues: 0,
});
const reports = [lesson('A', 9), lesson('B', 13), lesson('C', 17)];
let state, changed;

function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
}

function result(browse, id) {
  return { ...state, selectedReport: reports.find(r => r.lessonId === id && id !== state.report?.lessonId) ?? null,
    history: browse ? reports.map(({ lessonId, started, seconds, source }) => ({ id: lessonId, started, seconds, source })) : [] };
}

beforeEach(() => {
  state = { phoneOnly: false, phase: 'off', tutorName: 'EduLens', outputs: [], recordOpen: true, recordConnected: true,
    recordSession: 'first', hasEarlier: true, report: reports[0], unresolved: [], profile: null };
  glasses.addListener.mockImplementation((event, update) => {
    if (event === 'onChange') changed = update;
    return { remove: jest.fn() };
  });
  glasses.getStatus.mockImplementation(async (browse, id) => result(browse, id));
  jest.spyOn(Alert, 'alert').mockImplementation(() => {});
});
afterEach(() => jest.restoreAllMocks());

async function openApp() {
  render(<App />); await act(async () => {});
}
async function press(text) {
  await act(async () => { fireEvent.press(screen.getByText(text)); });
}
async function browse() {
  await press('Browse lesson history');
}

test('a mixed lesson separates guided work, the follow-up question and actual evidence', async () => {
  state.report = { ...reports[0], guided: true, attempts: [
    { question: '5/6 = ?/18', result: 'asked', comparison: 'similar', elapsedDays: 7 },
    { question: '3x = 21', result: 'matched', reasoningStatus: 'valid', comparison: 'different' },
  ] };
  await openApp();
  expect(screen.getByText('With help · Guided reply received.')).toBeTruthy();
  expect(screen.getByText('Follow-up after 7 days. Similar to the earlier question.')).toBeTruthy();
  expect(screen.getByText('Question offered. No answer recorded.')).toBeTruthy();
  expect(screen.getByText('Different setting or form from the earlier question.')).toBeTruthy();
  expect(screen.getByText('The answer matched. Explained a matching method.')).toBeTruthy();
});

test('a home activity for the last topic does not predict the next lesson', async () => {
  state.report = { ...reports[0], practice: { topic: 'Linear equations', activity: 'Check your solution.' },
    attempts: [
      { question: '3/4 = ?/8', result: 'matched', reasoningStatus: 'guessed_or_unclear' },
      { question: '3x + 2 = 17', result: 'matched', reasoningStatus: 'valid' },
    ] };
  await openApp();
  expect(screen.getByText('Latest topic · Linear equations')).toBeTruthy();
  expect(screen.getByText('Try at home')).toBeTruthy();
  expect(screen.getByText('Check your solution.')).toBeTruthy();
  expect(screen.queryByText('Next practice')).toBeNull();
});

test('a restored attempt can be corrected even without a separate final check', async () => {
  state.report = { ...reports[0], check: null,
    attempts: [{ question: '3x = 21', result: 'matched', responded: true }] };
  await openApp();
  expect(screen.getByText('The answer matched. A response was recorded. The method was not graded.')).toBeTruthy();
  expect(screen.queryByText(/Explained a matching method|No method recorded/)).toBeNull();
  await press('Mark result for review');
  expect(glasses.flagReport).toHaveBeenCalledWith('A', 'first', 'A9');
});

test('empty attempts fall back to an existing summary and a recorded grade takes priority', async () => {
  state.report = { ...reports[0], attempts: [],
    check: { ...reports[0].check, responded: true, reasoningStatus: 'misconception' } };
  await openApp();
  expect(screen.getByText('The answer matched. Method needs another look.')).toBeTruthy();
  expect(screen.queryByText(/not graded/)).toBeNull();
  expect(screen.getByText('Mark result for review')).toBeTruthy();
});

test('a lesson with only guidance offers no correction to an absent score', async () => {
  state.report = { ...reports[0], guided: true, attempts: [], check: null };
  await openApp();
  expect(screen.getByText('With help · Guided reply received.')).toBeTruthy();
  expect(screen.queryByText('Mark result for review')).toBeNull();
  expect(screen.queryByText(/Without tutor hints/)).toBeNull();
});

test('a matched answer stays visible when the tutor cannot verify the calculation', async () => {
  state.report = { ...reports[0], attempts: [
    { question: '3/4 = ?/8', result: 'matched', reasoningStatus: 'guessed_or_unclear' },
  ] };
  await openApp();
  expect(screen.getByText('The answer matched. The tutor could not verify the method.')).toBeTruthy();
  expect(screen.queryByText(/guessed|method needs another look/i)).toBeNull();
});

test('an older check without a topic shows the evidence without inventing a comparison or method', async () => {
  state.report = { ...reports[0], practice: null, check: { ...reports[0].check, elapsedDays: 4 } };
  await openApp();
  expect(screen.getByText('Without tutor hints · One half')).toBeTruthy();
  expect(screen.getByText('Follow-up after 4 days.')).toBeTruthy();
  expect(screen.getByText('The answer matched. No method recorded.')).toBeTruthy();
  expect(screen.queryByText(/similar|different setting|retention|transfer/i)).toBeNull();
});

test('a family correction hides the disputed check and its next activity', async () => {
  state.report = { ...reports[0], flagged: true, check: { ...reports[0].check, comparison: 'different' } };
  await openApp();
  expect(screen.getByText('Family correction · This result needs review.')).toBeTruthy();
  expect(screen.queryByText(/One half|Different setting|Try another example/)).toBeNull();
  expect(screen.queryByText('Mark result for review')).toBeNull();
});

test('a late startup reply cannot restore an earlier learner after the first status change', async () => {
  const startup = deferred();
  const earlier = result(false, null);
  glasses.getStatus.mockReturnValueOnce(startup.promise);
  await openApp();
  expect(screen.getByText('Loading companion…')).toBeTruthy();
  expect(screen.queryByText('Export this report')).toBeNull();

  state = { ...state, recordSession: 'second', report: reports[1] };
  await act(async () => changed());
  expect(screen.getByText('Latest topic · Topic B')).toBeTruthy();
  await act(async () => startup.resolve(earlier));
  expect(screen.queryByText('Latest topic · Topic A')).toBeNull();
  await press('Export this report');
  expect(glasses.exportReport).toHaveBeenCalledWith('B', 'second', 'B13');
});

test('a delayed lookup removes all actions on the previous lesson immediately', async () => {
  await openApp();
  await browse();
  const request = deferred();
  glasses.getStatus.mockReturnValueOnce(request.promise);
  await press(/^Lesson 2 ·/);
  expect(screen.queryByText('Export this report')).toBeNull();
  expect(screen.queryByText('Mark result for review')).toBeNull();
  expect(screen.queryByText('Delete report')).toBeNull();
  expect(screen.getByText('Loading lesson…').props.accessibilityLiveRegion).toBe('polite');
  await act(async () => request.resolve(result(false, 'B')));
  await press('Export this report');
  expect(glasses.exportReport).toHaveBeenCalledWith('B', 'first', 'B13');
});

test('selecting C while B is loading wins even when B resolves last', async () => {
  await openApp();
  await browse();
  const slow = deferred();
  glasses.getStatus.mockReturnValueOnce(slow.promise);
  await press(/^Lesson 2 ·/);
  await browse();
  await press(/^Lesson 1 ·/);
  await act(async () => slow.resolve(result(false, 'B')));
  expect(screen.getByText('Latest topic · Topic C')).toBeTruthy();
  await press('Export this report');
  expect(glasses.exportReport).toHaveBeenCalledWith('C', 'first', 'C17');
});

test('a missing report and a failed lookup never fall back to the newest lesson', async () => {
  await openApp();
  await browse();
  glasses.getStatus.mockRejectedValueOnce(new Error('lost connection'));
  await press(/^Lesson 2 ·/);
  expect(screen.getByText(/Couldn’t load the lesson/).props.accessibilityLiveRegion).toBe('assertive');
  expect(screen.queryByText('Delete report')).toBeNull();
  glasses.getStatus.mockResolvedValueOnce(result(false, null));
  await press('Retry lesson');
  expect(screen.getByText(/no longer available/)).toBeTruthy();
  expect(screen.queryByText('Export this report')).toBeNull();
  await press('Show latest lesson');
  expect(screen.getByText('Latest topic · Topic A')).toBeTruthy();
});

test('same-time lessons have distinct labels and all three actions target the selected ID', async () => {
  await openApp();
  await browse();
  expect(screen.getByText(/^Lesson 2 · .*Phone stand · 13s/)).toBeTruthy();
  await press(/^Lesson 2 ·/);
  await press('Export this report');
  await press('Mark result for review');
  expect(screen.getByLabelText(/^Delete report · .*Phone stand · 13s/)).toBeTruthy();
  await press('Delete report');
  const [, message, choices] = Alert.alert.mock.calls[0];
  expect(message).toContain('13s');
  expect(choices[0].style).toBe('cancel');
  expect(glasses.deleteReport).not.toHaveBeenCalled();
  await act(async () => choices[1].onPress());
  for (const call of [glasses.flagReport, glasses.exportReport, glasses.deleteReport]) {
    expect(call).toHaveBeenCalledTimes(1);
    expect(call).toHaveBeenCalledWith('B', 'first', 'B13');
  }
});

test('changing learners invalidates a pending confirmation even for the same lesson ID', async () => {
  await openApp();
  await press('Delete report');
  const remove = Alert.alert.mock.calls[0][2][1].onPress;
  state = { ...state, recordSession: 'second', report: { ...reports[0], displayVersion: 'next' } };
  await act(async () => changed());
  await act(async () => remove());
  expect(glasses.deleteReport).not.toHaveBeenCalled();
  await press('Export this report');
  expect(glasses.exportReport).toHaveBeenCalledWith('A', 'second', 'next');
});

test('a result in flight cannot display the previous learner after switching records', async () => {
  await openApp();
  await browse();
  const slow = deferred(), old = result(false, 'B');
  glasses.getStatus.mockReturnValueOnce(slow.promise);
  await press(/^Lesson 2 ·/);
  state = { ...state, recordSession: 'second', report: lesson('D', 22) };
  await act(async () => changed());
  await act(async () => slow.resolve(old));
  expect(screen.getByText('Latest topic · Topic D')).toBeTruthy();
  await press('Export this report');
  expect(glasses.exportReport).toHaveBeenCalledWith('D', 'second', 'D22');
});

test('a stale form remains blocked until the latest preferences are loaded', async () => {
  const profile = { revision: 1, versionToken: 'v1', stage: 'Middle school', language: 'English',
    goal: 'Understand the example', support: 'Spoken and visual' };
  state.profile = profile;
  await openApp();
  await press('Learner record');
  await press('Edit learner preferences');
  await press('Review later');
  state.profile = { ...profile, revision: 2, versionToken: 'v2', support: 'Spoken only' };
  await act(async () => changed());
  await press('Save preferences');
  expect(glasses.setLearnerProfile).not.toHaveBeenCalled();
  await press('Load current preferences');
  await press('Save preferences');
  expect(glasses.setLearnerProfile).toHaveBeenCalledWith('Middle school', 'Understand the example', 'Spoken only', 2, 'v2', 'first');
});

test('a failed upload shows pending local edits without claiming a confirmed save', async () => {
  await openApp();
  await press('Learner record');
  glasses.setLearnerProfile.mockImplementationOnce(async () => {
    state.pendingChanges = 1;
    throw new Error('Offline. Changes kept on this phone.');
  });
  await press('Save preferences');
  expect(screen.getByText(/^1 pending/)).toBeTruthy();
  expect(screen.getByText(/^Offline/)).toBeTruthy();
});

test('an unresolved copy stays distinct and discarding needs explicit confirmation', async () => {
  state.unresolved = [lesson('held', 22)];
  await openApp();
  await press('Discard this phone copy');
  expect(glasses.resolveReport).not.toHaveBeenCalled();
  await act(async () => Alert.alert.mock.calls[0][2][1].onPress());
  expect(glasses.resolveReport).toHaveBeenCalledWith('held', false, 'first');
  expect(glasses.deleteReport).not.toHaveBeenCalled();
});

test('keeping a separate copy targets only the held lesson in its original session', async () => {
  state.unresolved = [lesson('held', 22)];
  await openApp();
  await press('Keep as a separate lesson');
  expect(glasses.resolveReport).toHaveBeenCalledWith('held', true, 'first');
});

test('setup explains data use before either launch action, and missing totals stay unknown', async () => {
  await openApp();
  const texts = screen.getAllByText(/both lesson modes|connect with meta ai|start phone-stand lesson/i);
  expect(texts[0].props.children).toContain('Guided questions and selected page images go to OpenAI');
  expect(texts[0].props.children).toMatch(/^For adult rehearsal only\. Have another adult observe\./);
  expect(texts[0].props.children).toContain('made-up worksheet');
  expect(texts[0].props.children).toContain('independent practice locally');
  expect(texts).toHaveLength(3);
  expect(screen.queryByText(/played in full/)).toBeNull();
  state.report = { ...reports[0], displayed: 1, heard: 0 };
  await act(async () => changed());
  expect(screen.getByText(/1 shown · 0 played in full/)).toBeTruthy();
});

test('lesson privacy distinguishes a synced record from a guest report and never launches a lesson', async () => {
  await openApp();
  const label = 'Lesson controls and privacy';
  expect(screen.getByRole('button', { name: label, expanded: false })).toBeTruthy();
  await press(label);
  expect(screen.getByText(/tap End lesson/)).toBeTruthy();
  expect(screen.getByText(/Close the record before sharing/)).toBeTruthy();
  expect(screen.getByText(/This phone saves reports and syncs them to your local EduLens server/)).toBeTruthy();
  expect(screen.getByText(/Deleting the report leaves that file in place/)).toBeTruthy();
  expect(screen.getByText(/Remove the export from the folder you chose/)).toBeTruthy();
  expect(screen.getByText(/Ask the supervising adult/)).toBeTruthy();
  state = { ...state, recordOpen: false, recordConnected: false, recordSession: 'guest' };
  await act(async () => changed());
  expect(screen.getByText(/last guest lesson/)).toBeTruthy();
  expect(screen.queryByText(/Close the record before sharing/)).toBeNull();
  await press('Hide lesson controls and privacy');
  expect(screen.queryByText(/tap End lesson/)).toBeNull();
  expect(glasses.startPhoneStand).not.toHaveBeenCalled();
});

test('startup waits for a valid build mode and offers a retry when status fails', async () => {
  const request = deferred();
  glasses.getStatus.mockReturnValueOnce(request.promise);
  render(<App />);
  expect(screen.getByText('Loading companion…')).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
  expect(glasses.addListener).not.toHaveBeenCalledWith('onRegistrationError', expect.anything());

  await act(async () => request.resolve({ ...state, phoneOnly: undefined }));
  expect(screen.getByText('Couldn’t load the companion.')).toBeTruthy();
  glasses.getStatus.mockRejectedValueOnce(new Error('Status unavailable'));
  await press('Retry companion');
  expect(screen.getAllByRole('button')).toHaveLength(1);
  expect(screen.queryByText(/glasses/i)).toBeNull();

  state.phoneOnly = true;
  await press('Retry companion');
  expect(screen.getByText('Phone-stand rehearsal')).toBeTruthy();
  expect(glasses.addListener).not.toHaveBeenCalledWith('onRegistrationError', expect.anything());
});

test('phone-only rehearsal shows the phone disclosures and requests only camera to start', async () => {
  state.phoneOnly = true;
  const permission = jest.spyOn(PermissionsAndroid, 'request').mockResolvedValue('granted');
  await openApp();
  const notices = screen.getAllByText(/For adult rehearsal only|Start phone-stand lesson/);
  expect(notices).toHaveLength(2);
  expect(notices[0].props.children).toContain('rear camera facing a made-up worksheet');
  expect(notices[0].props.children).toContain('Have another adult observe');
  expect(notices[0].props.children).toContain('to your local EduLens server');
  expect(notices[0].props.children).toContain('Guided questions and selected page images go to OpenAI');
  await press('Lesson controls and privacy');
  expect(screen.getByText(/Check that the phone camera has stopped/)).toBeTruthy();
  expect(screen.getByText(/Ask the supervising adult for help/)).toBeTruthy();
  expect(screen.getByText(/Close the record before sharing/)).toBeTruthy();
  expect(screen.queryAllByText(/glasses|meta ai|both lesson modes|hands-free/i)).toHaveLength(0);
  expect(permission).not.toHaveBeenCalled();
  await press('Start phone-stand lesson');
  expect(permission.mock.calls).toEqual([[PermissionsAndroid.PERMISSIONS.CAMERA]]);
  expect(glasses.startPhoneStand).toHaveBeenCalledTimes(1);
  expect(glasses.addListener).not.toHaveBeenCalledWith('onRegistrationError', expect.anything());
});

test('phone-only scope ignores saved wearable settings and keeps record recovery and history available', async () => {
  state = { ...state, phoneOnly: true, registered: true, available: true, camera: true, mic: true,
    display: true, outputs: [{ id: 'paired', name: 'Saved speakers' }], output: 'paired',
    issue: 'An older report could not be read. Keep this phone’s data for recovery.' };
  await openApp();
  expect(screen.queryByText(/Tutor call name|Glasses speakers|Saved speakers|Enable hands-free|In-lens/i)).toBeNull();
  expect(screen.getByText(/Keep this phone’s data for recovery/)).toBeTruthy();
  state.phase = 'armed';
  await act(async () => changed());
  expect(screen.queryByText(/Live monitor|Disable hands-free|Ready for your question/i)).toBeNull();
  expect(screen.getByRole('button', { name: 'Start phone-stand lesson' })).toBeEnabled();
  await press('Learner record');
  expect(screen.getByText('Sync learner record')).toBeTruthy();
  await browse();
  await press(/^Lesson 2 ·/);
  await press('Export this report');
  expect(glasses.exportReport).toHaveBeenCalledWith('B', 'first', 'B13');
});

test('status failures keep wearable setup out of view and preserve the phone-only retry path', async () => {
  state.phoneOnly = true;
  await openApp();
  glasses.getStatus.mockRejectedValueOnce(new Error('Status unavailable'));
  await act(async () => changed());
  expect(screen.getByText('Phone-stand rehearsal')).toBeTruthy();
  expect(screen.getByText(/Couldn’t load the lesson/)).toBeTruthy();
  expect(screen.queryByText(/glasses|meta ai|hands-free/i)).toBeNull();
  await press('Retry lesson');
  expect(screen.getByText('Latest topic · Topic A')).toBeTruthy();
  expect(glasses.addListener).not.toHaveBeenCalledWith('onRegistrationError', expect.anything());
});

test('the dual-mode build still offers paired setup, lesson launch and hands-free monitoring', async () => {
  state = { ...state, registered: true, available: true, camera: true, mic: true, display: true,
    outputs: [{ id: 'paired', name: 'Saved speakers' }], output: 'paired' };
  glasses.setTutorName.mockResolvedValueOnce(state.tutorName);
  jest.spyOn(PermissionsAndroid, 'request').mockResolvedValue('granted');
  await openApp();
  expect(screen.getByText('Glasses setup')).toBeTruthy();
  expect(screen.getByLabelText('Tutor call name')).toBeTruthy();
  expect(screen.getByText('Selected · Saved speakers')).toBeTruthy();
  expect(screen.getByText('Start phone-stand lesson')).toBeTruthy();
  expect(glasses.addListener).toHaveBeenCalledWith('onRegistrationError', expect.any(Function));
  await press('Enable hands-free mode');
  expect(glasses.setEnabled).toHaveBeenCalledWith(true);
  state.phase = 'armed';
  await act(async () => changed());
  expect(screen.getByText('Live monitor')).toBeTruthy();
  expect(screen.queryByText('Start phone-stand lesson')).toBeNull();
  await press('Disable hands-free mode');
  expect(glasses.setEnabled).toHaveBeenCalledWith(false);
});

test('restoring changed content with the same ID invalidates an open delete confirmation', async () => {
  state.report = lesson('legacy-42', 30);
  await openApp();
  await press('Delete report');
  const remove = Alert.alert.mock.calls[0][2][1].onPress;
  state.report = lesson('legacy-42', 91);
  await act(async () => changed());
  await act(async () => remove());
  expect(glasses.deleteReport).not.toHaveBeenCalled();
  await press('Export this report');
  expect(glasses.exportReport).toHaveBeenCalledWith('legacy-42', 'first', 'legacy-4291');
});

test('preference options stay locked until the submitted edit finishes', async () => {
  const save = deferred();
  glasses.setLearnerProfile.mockReturnValueOnce(save.promise);
  await openApp();
  await press('Learner record');
  await press('Save preferences');
  expect(screen.getByRole('radio', { name: 'Slower speech' })).toBeDisabled();
  await act(async () => save.resolve());
  expect(screen.getByRole('radio', { name: 'Slower speech' })).toBeEnabled();
});

test('camera denial is recoverable and a typed lesson never requests a microphone', async () => {
  const permission = jest.spyOn(PermissionsAndroid, 'request')
    .mockResolvedValueOnce('denied').mockResolvedValueOnce('granted');
  await openApp();
  await press('Start phone-stand lesson');
  expect(screen.getByText(/Camera access was declined/).props.accessibilityLiveRegion).toBe('assertive');
  expect(glasses.startPhoneStand).not.toHaveBeenCalled();
  await press('Start phone-stand lesson');
  expect(permission.mock.calls).toEqual([[PermissionsAndroid.PERMISSIONS.CAMERA], [PermissionsAndroid.PERMISSIONS.CAMERA]]);
  expect(screen.queryByText(/Camera access was declined/)).toBeNull();
  expect(glasses.startPhoneStand).toHaveBeenCalledTimes(1);
});

test('blocked camera opens settings only after a deliberate tap', async () => {
  jest.spyOn(PermissionsAndroid, 'request').mockResolvedValue('never_ask_again');
  const settings = jest.spyOn(Linking, 'openSettings').mockResolvedValue();
  await openApp();
  await press('Start phone-stand lesson');
  expect(settings).not.toHaveBeenCalled();
  await press('Open app settings');
  expect(settings).toHaveBeenCalledTimes(1);
  expect(glasses.startPhoneStand).not.toHaveBeenCalled();
});

test('closing the history dialog returns accessibility focus to the opening button', async () => {
  const focus = jest.spyOn(AccessibilityInfo, 'sendAccessibilityEvent').mockImplementation(() => {});
  await openApp();
  await browse();
  await press('Close lesson history');
  await act(async () => { await new Promise(resolve => requestAnimationFrame(resolve)); });
  expect(focus).toHaveBeenCalledTimes(1);
  const [target, event] = focus.mock.calls[0];
  expect(event).toBe('focus');
  expect(target.props.accessibilityRole).toBe('button');
  expect(target.props.accessibilityLabel).toBe('Browse lesson history');
});

test('hiding settings forgets the typed key and a different learner gets a fresh key field', async () => {
  state.recordConnected = false;
  await openApp();
  await press('Learner record');
  const field = () => screen.getByLabelText('Learner key');
  fireEvent.changeText(field(), 'fictional-first-key');
  await press('Close record settings');
  await press('Learner record');
  expect(field().props.value).toBe('');
  fireEvent.changeText(field(), 'fictional-second-key');
  state = { ...state, recordSession: 'second' };
  await act(async () => changed());
  expect(field().props.value).toBe('');
  expect(screen.getByRole('button', { name: 'Open and restore record' })).toBeDisabled();
  expect(glasses.openRecord).not.toHaveBeenCalled();
});

test('a failed open clears the submitted key and restores the actual record after refreshing', async () => {
  state.recordConnected = false;
  const opening = deferred();
  glasses.openRecord.mockImplementationOnce(async () => {
    await opening.promise;
    throw new Error('Cannot reach the record server.');
  });
  await openApp();
  await press('Learner record');
  fireEvent.changeText(screen.getByLabelText('Learner key'), 'fictional-rehearsal-key');
  await press('Open and restore record');
  expect(glasses.openRecord).toHaveBeenCalledWith('fictional-rehearsal-key');
  expect(screen.queryByText('Export this report')).toBeNull();
  expect(screen.queryByLabelText('Learner key')).toBeNull();
  await act(async () => opening.resolve());
  expect(screen.getByText('Cannot reach the record server.')).toBeTruthy();
  expect(screen.getByLabelText('Learner key').props.value).toBe('');
  expect(screen.getByRole('button', { name: 'Open and restore record' })).toBeDisabled();
  expect(screen.getByText('Latest topic · Topic A')).toBeTruthy();
});

test('a slow close hides the first learner even if an old status arrives during or after the handoff', async () => {
  const closing = deferred(), stale = deferred();
  const previous = result(false, null);
  await openApp();
  await press('Learner record');
  const close = glasses.closeRecord.mockImplementationOnce(async () => {
    await closing.promise;
    state = { ...state, recordSession: 'guest', recordOpen: false, recordConnected: false, report: null, hasEarlier: false };
  });
  glasses.getStatus.mockReturnValueOnce(stale.promise);
  await act(async () => changed());
  await press('Close learner record');
  expect(close).toHaveBeenCalledTimes(1);
  const readsBeforeNotification = glasses.getStatus.mock.calls.length;
  await act(async () => changed());
  expect(glasses.getStatus).toHaveBeenCalledTimes(readsBeforeNotification);
  expect(screen.queryByText('Latest topic · Topic A')).toBeNull();
  expect(screen.queryByText('Export this report')).toBeNull();
  expect(screen.queryByText('Save preferences')).toBeNull();
  await act(async () => closing.resolve());
  await act(async () => stale.resolve(previous));
  expect(screen.getByLabelText('Learner key').props.value).toBe('');
  expect(screen.queryByText('Delete report')).toBeNull();
  expect(screen.queryByText('Close learner record')).toBeNull();
});

test.each([false, true])('a failed read and pending retry hide the first learner and both launch paths (phoneOnly=%s)', async phoneOnly => {
  const pending = deferred();
  state.phoneOnly = phoneOnly;
  await openApp();
  await press('Learner record');
  await press('Slower speech');
  glasses.getStatus.mockRejectedValueOnce(new Error('Status unavailable'));
  await act(async () => changed());
  const hidden = () => {
    for (const label of ['Learner record', 'Close record settings', 'Sync learner record', 'Save preferences',
      'Browse lesson history', 'Export this report', 'Start phone-stand lesson', 'Connect with Meta AI', 'Enable hands-free mode']) {
      expect(screen.queryByText(label)).toBeNull();
    }
    expect(screen.queryByLabelText('Learner key')).toBeNull();
    expect(screen.queryByText('Latest topic · Topic A')).toBeNull();
  };
  hidden();
  glasses.getStatus.mockReturnValueOnce(pending.promise);
  await press('Retry lesson');
  expect(screen.getByText('Loading lesson…')).toBeTruthy();
  hidden();
  state = { ...state, recordSession: 'second', report: reports[1] };
  await act(async () => pending.resolve(result(false, null)));
  expect(screen.getByText('Latest topic · Topic B')).toBeTruthy();
  expect(screen.queryByText('Latest topic · Topic A')).toBeNull();
  expect(screen.getByText('Sync learner record')).toBeTruthy();
  expect(screen.getByRole('radio', { name: 'Slower speech' }).props.accessibilityState.checked).toBe(false);
  expect(screen.getByRole('button', { name: 'Start phone-stand lesson' })).toBeEnabled();
});

test('a failed status refresh still offers the stop control for an active glasses lesson', async () => {
  const pending = deferred();
  state.phase = 'live';
  await openApp();
  glasses.getStatus.mockRejectedValueOnce(new Error('Status unavailable'));
  await act(async () => changed());
  expect(screen.getByText(/Couldn’t load the lesson/)).toBeTruthy();
  expect(screen.queryByText('Start phone-stand lesson')).toBeNull();
  expect(screen.getByRole('button', { name: 'Disable hands-free mode' })).toBeEnabled();
  glasses.getStatus.mockReturnValueOnce(pending.promise);
  await press('Retry lesson');
  expect(screen.getByText('Loading lesson…')).toBeTruthy();
  await press('Disable hands-free mode');
  expect(glasses.setEnabled).toHaveBeenCalledWith(false);
  await act(async () => pending.resolve(result(false, null)));
});

test('a typed key stays absent throughout retry and the next disconnected learner receives an empty field', async () => {
  await openApp();
  await press('Learner record');
  state = { ...state, recordConnected: false };
  await act(async () => changed());
  fireEvent.changeText(screen.getByLabelText('Learner key'), 'fictional-private-key');
  glasses.getStatus.mockRejectedValueOnce(new Error('Status unavailable'));
  await act(async () => changed());
  expect(screen.queryByLabelText('Learner key')).toBeNull();
  const pending = deferred();
  glasses.getStatus.mockReturnValueOnce(pending.promise);
  await press('Retry lesson');
  expect(screen.queryByLabelText('Learner key')).toBeNull();
  state = { ...state, report: reports[1], recordSession: 'second' };
  await act(async () => pending.resolve(result(false, null)));
  expect(screen.getByLabelText('Learner key').props.value).toBe('');
  expect(screen.getByRole('button', { name: 'Open and restore record' })).toBeDisabled();
  expect(screen.getByText('Latest topic · Topic B')).toBeTruthy();
});
