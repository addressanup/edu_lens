const { AndroidConfig, withAndroidManifest, withStringsXml } = require('expo/config-plugins');

module.exports = function withMetaGlasses(config) {
  const values = {
    edulens_meta_app_id: process.env.MWDAT_APPLICATION_ID || '0',
    edulens_meta_client_token: process.env.MWDAT_CLIENT_TOKEN || '0',
  };
  const release = process.env.EDULENS_GLASSES_RELEASE || '0';
  if (!['0', '1'].includes(release)) throw new Error('Use 0 or 1 for EDULENS_GLASSES_RELEASE.');
  if (release === '1' && Object.values(values).some(value => !value.trim() || /^0+$/.test(value) || value !== value.trim())) {
    throw new Error('Glasses release prebuild requires MWDAT_APPLICATION_ID and MWDAT_CLIENT_TOKEN.');
  }
  config = withStringsXml(config, (mod) => {
    AndroidConfig.Strings.setStringItem(
      Object.entries(values).map(([name, value]) => ({ $: { name, translatable: 'false' }, _: value })),
      mod.modResults,
    );
    return mod;
  });
  return withAndroidManifest(config, (mod) => {
    const app = AndroidConfig.Manifest.getMainApplicationOrThrow(mod.modResults);
    AndroidConfig.Manifest.addMetaDataItemToMainApplication(app, 'com.meta.wearable.mwdat.APPLICATION_ID', '@string/edulens_meta_app_id');
    AndroidConfig.Manifest.addMetaDataItemToMainApplication(app, 'com.meta.wearable.mwdat.CLIENT_TOKEN', '@string/edulens_meta_client_token');
    return mod;
  });
};
