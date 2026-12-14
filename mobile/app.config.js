// Only the isolated rehearsal changes the identity in app.json.
module.exports = ({ config }) => {
  const phone = process.env.EDULENS_PHONE_ONLY ?? '0';
  if (!['0', '1'].includes(phone)) throw new Error('Use 0 or 1 for EDULENS_PHONE_ONLY.');
  if (phone === '0') return config;
  if ((process.env.EDULENS_GLASSES_RELEASE ?? '0') !== '0') {
    throw new Error('Phone rehearsal cannot be used for a glasses release.');
  }
  return {
    ...config,
    name: 'EduLens Phone Rehearsal',
    scheme: 'edulens-phone',
    android: {
      ...config.android,
      package: config.android.package + '.phone',
      permissions: config.android.permissions.filter(name => name !== 'POST_NOTIFICATIONS'),
      blockedPermissions: [
        ...config.android.blockedPermissions,
        ...['POST_NOTIFICATIONS', 'BLUETOOTH', 'BLUETOOTH_ADMIN', 'BLUETOOTH_CONNECT',
          'BLUETOOTH_SCAN', 'BLUETOOTH_ADVERTISE', 'FOREGROUND_SERVICE',
          'FOREGROUND_SERVICE_CONNECTED_DEVICE'].map(name => 'android.permission.' + name),
      ],
    },
    plugins: config.plugins.map(plugin =>
      plugin === './plugins/withMetaGlasses' ? './plugins/withPhoneRehearsal' : plugin),
  };
};
