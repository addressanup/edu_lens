import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';
import { glasses, type Status } from './glasses';

type Query = { browse: boolean; id: string | null };
const latest: Query = { browse: false, id: null };
type Snapshot = Query & {
  state: Status | null;
  phase: 'loading' | 'failed' | 'ready';
  lastControls: { phoneOnly: boolean; handsFreeActive: boolean } | null;
};
const initialView: Snapshot = { ...latest, state: null, phase: 'loading', lastControls: null };

// Each native callback reads the current selection, even if an older action triggered it.
export function useCompanionStatus() {
  const request = useRef(0);
  const query = useRef(latest);
  const session = useRef('');
  const changingLearner = useRef(false);
  const [view, setView] = useState<Snapshot>(initialView);

  const refresh = useCallback(async () => {
    if (!glasses || changingLearner.current) return;
    const ticket = ++request.current;
    const { browse, id } = query.current;
    try {
      const state = await glasses.getStatus(browse, id);
      if (ticket !== request.current) return;
      if (typeof state?.phoneOnly !== 'boolean') throw new Error('Unknown companion build mode.');
      if (session.current !== state.recordSession) query.current = latest;
      session.current = state.recordSession;
      const lastControls = { phoneOnly: state.phoneOnly, handsFreeActive: !state.phoneOnly && state.phase !== 'off' };
      setView({ ...query.current, state, phase: 'ready', lastControls });
    } catch {
      // A retry can return another learner. Keep only the build mode and stop control
      // available until an entire fresh status has been accepted.
      if (ticket === request.current) setView(previous => ({ ...previous, state: null, phase: 'failed' }));
    }
  }, []);

  useEffect(() => {
    const update = () => { void refresh(); };
    update();
    const change = glasses?.addListener('onChange', update);
    const app = AppState.addEventListener('change', s => { if (s === 'active') update(); });
    return () => { ++request.current; change?.remove(); app.remove(); };
  }, [refresh]);

  function navigate(next: Query) {
    query.current = next;
    setView(previous => ({ ...previous, ...next, phase: 'loading' }));
    void refresh();
  }

  async function changeLearner(change: () => Promise<void>) {
    // Hide the prior record as soon as handoff starts. A native event can arrive
    // before open/close finishes, while getStatus would still return the old learner.
    changingLearner.current = true;
    ++request.current;
    query.current = latest;
    session.current = '';
    setView(initialView);
    try { await change(); }
    finally {
      // The caller refreshes in its finally block on both success and failure.
      changingLearner.current = false;
    }
  }

  const { state, id, phase, browse } = view;
  const report = !state || phase !== 'ready' || browse ? null
    : id === null || state.report?.lessonId === id ? state.report
    : state.selectedReport?.lessonId === id ? state.selectedReport : null;
  return {
    state, lastControls: view.lastControls, report, phase, browse, id, refresh, changeLearner,
    select: (id: string | null) => navigate({ browse: false, id }),
    showHistory: () => navigate({ browse: true, id }),
    retry: () => navigate(query.current),
  };
}
