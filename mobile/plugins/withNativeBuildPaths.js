const { withProjectBuildGradle } = require('expo/config-plugins');

const include = "apply from: '../plugins/nativeBuildPaths.gradle'";
const rootPlugin = /^\s*apply\s+plugin\s*:\s*['"](?:expo-root-project|com\.facebook\.react\.rootproject)['"]/;

module.exports = function withNativeBuildPaths(config) {
  return withProjectBuildGradle(config, mod => {
    const gradle = mod.modResults;
    const lines = gradle.contents.split(/\r?\n/).filter(line => line.trim() !== include);
    const index = lines.findIndex(line => rootPlugin.test(line));
    if (gradle.language !== 'groovy' || index < 0) {
      throw new Error('Cannot configure native source paths in the generated Android root build.gradle.');
    }
    // React Native evaluates :app while applying its root plugin. Register the mapping before that.
    lines.splice(index, 0, include);
    gradle.contents = lines.join('\n');
    return mod;
  });
};
