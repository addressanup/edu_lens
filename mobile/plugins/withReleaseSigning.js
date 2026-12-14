const { withAppBuildGradle } = require('expo/config-plugins');

// Gradle reads the credentials at build time. Prebuild writes only the environment variable names.
const begin = '// Begin generated EduLens distribution signing';
const end = '// End generated EduLens distribution signing';
const gradle = `${begin}
def edulensDistribution = providers.gradleProperty('edulensDistribution').getOrElse('false')
def edulensPhoneOnly = providers.gradleProperty('edulensPhoneOnly').getOrElse('false')
def expectedPackage = edulensPhoneOnly == 'true' ? 'ai.edulens.student.phone' : 'ai.edulens.student'
if (!(edulensPhoneOnly in ['true', 'false']) || android.defaultConfig.applicationId != expectedPackage) {
    throw new GradleException('EduLens build scope and application ID disagree. Prebuild in a fresh checkout.')
}
// Expo can retain deep links, resources and manifest entries across prebuilds.
def appManifest = file('src/main/AndroidManifest.xml').getText('UTF-8')
if (edulensPhoneOnly == 'true') {
    if (appManifest.contains('com.meta.wearable') || appManifest.contains('android:scheme="edulens"') ||
        !appManifest.contains('android:scheme="edulens-phone"') ||
        file('src/main/res/values/strings.xml').getText('UTF-8').contains('edulens_meta_')) {
        throw new GradleException('The phone rehearsal needs a fresh prebuild without glasses settings.')
    }
} else if (appManifest.contains('android:scheme="edulens-phone"')) {
    throw new GradleException('The companion needs a fresh prebuild without phone rehearsal settings.')
}
if (!(edulensDistribution in ['true', 'false'])) {
    throw new GradleException('Use true or false for edulensDistribution.')
}
if (edulensDistribution == 'true') {
    if (edulensPhoneOnly == 'true') {
        throw new GradleException('The phone rehearsal is local only. Distribution signing is disabled.')
    }
    def requiredSigningValue = { String name ->
        def value = providers.environmentVariable(name).orNull
        if (value == null || value.isEmpty()) {
            throw new GradleException('Distribution signing requires ' + name + '.')
        }
        return value
    }
    // Check the prebuild output too. A normal prebuild uses placeholders for emulators.
    def meta = new groovy.xml.XmlSlurper().parse(file('src/main/res/values/strings.xml'))
    [edulens_meta_app_id: 'MWDAT_APPLICATION_ID', edulens_meta_client_token: 'MWDAT_CLIENT_TOKEN'].each { resource, variable ->
        def expected = requiredSigningValue(variable)
        def actual = meta.string.find { it.@name.text() == resource }.text()
        if (!expected.trim() || expected != expected.trim() || expected ==~ /0+/ || actual != expected) {
            throw new GradleException('Run the glasses release prebuild with the expected ' + variable + '.')
        }
    }
    def keyFile = new File(requiredSigningValue('EDULENS_RELEASE_KEYSTORE'))
    if (!keyFile.isAbsolute() || !keyFile.isFile()) {
        throw new GradleException('EDULENS_RELEASE_KEYSTORE must be an absolute path to the signing keystore.')
    }
    def signer = android.signingConfigs.create('edulensDistribution')
    signer.storeFile = keyFile
    signer.storePassword = requiredSigningValue('EDULENS_RELEASE_STORE_PASSWORD')
    signer.keyAlias = requiredSigningValue('EDULENS_RELEASE_KEY_ALIAS')
    signer.keyPassword = requiredSigningValue('EDULENS_RELEASE_KEY_PASSWORD')
    android.buildTypes.getByName('release').signingConfig = signer
}
${end}`;

module.exports = function withReleaseSigning(config) {
  return withAppBuildGradle(config, (mod) => {
    if (mod.modResults.language !== 'groovy') {
      throw new Error('EduLens distribution signing requires a Groovy app/build.gradle.');
    }
    const source = mod.modResults.contents;
    const start = source.indexOf(begin);
    const stop = source.indexOf(end);
    if (start === -1 && stop === -1) {
      mod.modResults.contents = source.trimEnd() + '\n\n' + gradle + '\n';
    } else if (start >= 0 && stop > start) {
      mod.modResults.contents = source.slice(0, start) + gradle + source.slice(stop + end.length);
    } else {
      throw new Error('The generated EduLens signing block is incomplete. Regenerate the native project.');
    }
    return mod;
  });
};
