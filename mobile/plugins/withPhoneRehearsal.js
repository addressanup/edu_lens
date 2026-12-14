const { withGradleProperties } = require('expo/config-plugins');

module.exports = config => withGradleProperties(config, mod => {
  mod.modResults = mod.modResults.filter(item => item.key !== 'edulensPhoneOnly');
  mod.modResults.push({ type: 'property', key: 'edulensPhoneOnly', value: 'true' });
  return mod;
});
