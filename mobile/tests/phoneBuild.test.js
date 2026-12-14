const configure = require('../app.config');
const { expo } = require('../app.json');
const withNativeBuildPaths = require('../plugins/withNativeBuildPaths');

jest.mock('expo/config-plugins', () => ({
  withProjectBuildGradle: (config, apply) => apply(config),
}));

const original = process.env;

beforeEach(() => {
  process.env = { ...original };
  delete process.env.EDULENS_PHONE_ONLY;
  delete process.env.EDULENS_GLASSES_RELEASE;
});

afterEach(() => {
  process.env = original;
});

test('default and distribution prebuilds retain the companion identity and integration', () => {
  expect(configure({ config: expo })).toEqual(expo);
  process.env.EDULENS_PHONE_ONLY = '0';
  process.env.EDULENS_GLASSES_RELEASE = '1';
  const config = configure({ config: expo });
  expect(config.android.package).toBe('ai.edulens.student');
  expect(config.plugins).toContain('./plugins/withNativeBuildPaths');
  expect(config.plugins).toContain('./plugins/withMetaGlasses');
  expect(config.scheme).toBe('edulens');
});

test('phone prebuild is isolated even if the shell holds Meta settings', () => {
  process.env.EDULENS_PHONE_ONLY = '1';
  process.env.MWDAT_CLIENT_TOKEN = 'synthetic-client-token';
  const config = configure({ config: expo });
  expect(config.android.package).toBe('ai.edulens.student.phone');
  expect(config.android.allowBackup).toBe(false);
  expect(config.scheme).toBe('edulens-phone');
  expect(config.plugins).toContain('./plugins/withPhoneRehearsal');
  expect(config.plugins).toContain('./plugins/withNativeBuildPaths');
  expect(config.plugins).toContain('./plugins/withReleaseSigning');
  expect(config.plugins).not.toContain('./plugins/withMetaGlasses');
  expect(config.android.permissions.sort()).toEqual(['CAMERA', 'INTERNET', 'RECORD_AUDIO']);
  expect(JSON.stringify(config)).not.toContain(process.env.MWDAT_CLIENT_TOKEN);
  expect(expo.android.permissions).toContain('POST_NOTIFICATIONS');
});

test('conflicting and malformed build flags fail before prebuild', () => {
  process.env.EDULENS_PHONE_ONLY = 'yes';
  expect(() => configure({ config: expo })).toThrow('EDULENS_PHONE_ONLY');
  process.env.EDULENS_PHONE_ONLY = '1';
  process.env.EDULENS_GLASSES_RELEASE = '1';
  expect(() => configure({ config: expo })).toThrow('glasses release');
});

function nativeGradle(contents, language = 'groovy') {
  return withNativeBuildPaths({ modResults: { language, contents } }).modResults.contents;
}

test('registers native path mapping before React Native evaluates the app, including repeated prebuilds', () => {
  const include = "apply from: '../plugins/nativeBuildPaths.gradle'";
  const expoRoot = 'apply plugin: "expo-root-project"';
  const reactRoot = "apply plugin: 'com.facebook.react.rootproject'";
  const original = ['buildscript {}', expoRoot, reactRoot].join('\n');
  const expected = ['buildscript {}', include, expoRoot, reactRoot].join('\n');
  expect(nativeGradle(original)).toBe(expected);
  expect(nativeGradle(expected)).toBe(expected);
  expect(nativeGradle(expected + '\n' + include)).toBe(expected);
  expect(nativeGradle(reactRoot)).toBe(include + '\n' + reactRoot);
});

test('an unknown Android template cannot silently skip the path mapping', () => {
  expect(() => nativeGradle('buildscript {}')).toThrow('native source paths');
  expect(() => nativeGradle('apply plugin: "expo-root-project"', 'kt')).toThrow('native source paths');
});
