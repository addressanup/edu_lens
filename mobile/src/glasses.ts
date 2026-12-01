import { NativeModule, requireOptionalNativeModule } from 'expo';

export type Counts = { questions: number; answers: number; cues: number };
export type Check = { question: string; result: 'asked' | 'matched' | 'revisit'; reasoningStatus?: 'valid' | 'misconception' | 'guessed_or_unclear' | null; elapsedDays?: number | null };
export type Report = Counts & { source: 'glasses' | 'phone_stand'; started: number; seconds: number; practice?: { topic: string; activity: string } | null;
  pending?: boolean; flagged?: boolean; guided?: boolean; check?: Check | null; attempts?: Check[] };
export type Profile = { revision: number; stage: string; language: string; goal: string; support: string };
export type Status = Counts & {
  registered: boolean; registering: boolean; available: boolean; deviceName: string; display: boolean;
  camera: boolean; mic: boolean; outputs: { id: string; name: string }[];
  output: string; visuals: boolean; tutorName: string; phase: 'off' | 'connecting' | 'armed' | 'starting' | 'live';
  report: Report | null; selectedReport: Report | null; hasEarlier: boolean; historyDates: number[]; recordOpen: boolean; recordConnected: boolean; pendingChanges: number; profile: Profile | null; issue: string;
};

declare class GlassesModule extends NativeModule<{
  onChange: () => void;
  onRegistrationError: (event: { message: string }) => void;
}> {
  getStatus(browseHistory: boolean, selectedDate: number | null): Promise<Status>;
  deleteReport(started: number): Promise<void>;
  openRecord(key: string): Promise<void>;
  closeRecord(): Promise<void>;
  syncRecord(): Promise<void>;
  setLearnerProfile(stage: string, goal: string, support: string, revision: number): Promise<void>;
  flagReport(started: number): Promise<void>;
  exportReport(started: number): Promise<void>;
  register(): Promise<void>;
  allow(name: 'camera' | 'mic'): Promise<boolean>;
  setTutorName(input: string): Promise<string | null>;
  configure(output: string, visuals: boolean): Promise<void>;
  startPhoneStand(): Promise<void>;
  setEnabled(enabled: boolean): Promise<void>;
}

export const glasses = requireOptionalNativeModule<GlassesModule>('EduLensGlasses');
