import { NativeModule, requireOptionalNativeModule } from 'expo';

export type Counts = { questions: number; answers: number; displayed?: number | null; heard?: number | null; cues: number };
export type Check = {
  question: string;
  result: 'asked' | 'matched' | 'revisit';
  responded?: boolean | null;
  reasoningStatus?: 'valid' | 'misconception' | 'guessed_or_unclear' | null;
  elapsedDays?: number | null;
  comparison?: 'similar' | 'different' | null;
};
export type Report = Counts & { lessonId: string; source: 'glasses' | 'phone_stand'; started: number; seconds: number; practice?: { topic: string; activity: string } | null;
  pending?: boolean; flagged?: boolean; guided?: boolean; check?: Check | null; attempts?: Check[] };
export type DisplayedReport = Report & { displayVersion: string };
export type Profile = { versionToken?: string | null; revision: number; stage: string; language: string; goal: string; support: string };
export type Status = Counts & {
  phoneOnly: boolean;
  registered: boolean; registering: boolean; available: boolean; deviceName: string; display: boolean;
  camera: boolean; mic: boolean; outputs: { id: string; name: string }[];
  output: string; visuals: boolean; tutorName: string; phase: 'off' | 'connecting' | 'armed' | 'starting' | 'live' | 'paused';
  recordSession: string; unresolved: Report[];
  report: DisplayedReport | null; selectedReport: DisplayedReport | null; hasEarlier: boolean; history: { id: string; started: number; source?: Report['source']; seconds?: number }[]; recordOpen: boolean; recordConnected: boolean; pendingChanges: number; profile: Profile | null; issue: string;
};

declare class GlassesModule extends NativeModule<{
  onChange: () => void;
  onRegistrationError: (event: { message: string }) => void;
}> {
  getStatus(browseHistory: boolean, selectedId: string | null): Promise<Status>;
  deleteReport(lessonId: string, session: string, version: string): Promise<void>;
  resolveReport(lessonId: string, keepSeparate: boolean, session: string): Promise<void>;
  openRecord(key: string): Promise<void>;
  closeRecord(): Promise<void>;
  syncRecord(): Promise<void>;
  setLearnerProfile(stage: string, goal: string, support: string, revision: number, versionToken: string | null, session: string): Promise<void>;
  flagReport(lessonId: string, session: string, version: string): Promise<void>;
  exportReport(lessonId: string, session: string, version: string): Promise<void>;
  register(): Promise<void>;
  allow(name: 'camera' | 'mic'): Promise<boolean>;
  setTutorName(input: string): Promise<string | null>;
  configure(output: string, visuals: boolean): Promise<void>;
  startPhoneStand(): Promise<void>;
  setEnabled(enabled: boolean): Promise<void>;
}

export const glasses = requireOptionalNativeModule<GlassesModule>('EduLensGlasses');
