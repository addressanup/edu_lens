import React, { useState } from 'react';
import { Linking, PermissionsAndroid, Text } from 'react-native';
import { glasses } from './glasses';
import { Button, styles, type Actions } from './ui';

export function PhoneStandLaunch({ busy, perform, primary }: Actions & { primary: boolean }) {
  const [permission, setPermission] = useState<'retry' | 'settings' | null>(null);
  const start = () => perform(async () => {
    const decision = await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.CAMERA);
    if (decision !== PermissionsAndroid.RESULTS.GRANTED) {
      setPermission(decision === PermissionsAndroid.RESULTS.NEVER_ASK_AGAIN ? 'settings' : 'retry');
      return;
    }
    setPermission(null);
    await glasses!.startPhoneStand();
  });
  return <>
    <Button quiet={!primary} label="Start phone-stand lesson" disabled={busy} action={() => void start()} />
    {permission && <Text accessibilityLiveRegion="assertive" style={styles.error}>
      {permission === 'settings'
        ? 'Allow camera access in Android app settings, then return here and start the lesson again.'
        : 'Camera access was declined. Tap Start phone-stand lesson again to allow it. You can type without a microphone.'}
    </Text>}
    {permission === 'settings' && <Button quiet label="Open app settings" disabled={busy}
      action={() => void perform(() => Linking.openSettings())} />}
  </>;
}
